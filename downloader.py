"""yt-dlp download runner (in-process) with progress callbacks and cancellation."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import yt_dlp
from yt_dlp.utils import DownloadCancelled, DownloadError

BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
APP_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)

QUALITY_PRESETS: dict[str, tuple[str, dict[str, Any]]] = {
    "best": (
        "Лучшее качество (MP4)",
        {
            "format": (
                "bv*[vcodec^=avc]+ba[acodec^=mp4a]/"
                "bv*[vcodec^=avc]+ba/"
                "bv*[ext=mp4]+ba[ext=m4a]/"
                "b[ext=mp4]/bv*+ba/b"
            ),
            "merge_output_format": "mp4",
        },
    ),
    "1080p": (
        "До 1080p (MP4)",
        {
            "format": (
                "bv*[height<=1080][vcodec^=avc]+ba[acodec^=mp4a]/"
                "bv*[height<=1080][vcodec^=avc]+ba/"
                "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/"
                "bv*[height<=1080]+ba/b[height<=1080]/b"
            ),
            "merge_output_format": "mp4",
        },
    ),
    "720p": (
        "До 720p (MP4)",
        {
            "format": (
                "bv*[height<=720][vcodec^=avc]+ba[acodec^=mp4a]/"
                "bv*[height<=720][vcodec^=avc]+ba/"
                "bv*[height<=720][ext=mp4]+ba[ext=m4a]/"
                "bv*[height<=720]+ba/b[height<=720]/b"
            ),
            "merge_output_format": "mp4",
        },
    ),
    "audio": (
        "Только аудио (MP3)",
        {
            "format": "bestaudio/best",
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "0",
                }
            ],
        },
    ),
}

BROWSER_OPTIONS: dict[str, str] = {
    "none": "Не использовать",
    "file": "Файл cookies.txt...",
    "firefox": "Mozilla Firefox",
    "chrome": "Google Chrome",
    "edge": "Microsoft Edge",
    "brave": "Brave",
    "opera": "Opera",
}

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


@dataclass
class DownloadResult:
    url: str
    success: bool
    saved_path: str | None = None
    error_message: str | None = None
    cancelled: bool = False
    fatal_cookie_error: bool = False


def find_yt_dlp() -> str | None:
    """Return yt-dlp version string if the Python package is available."""
    return getattr(yt_dlp.version, "__version__", "installed")


def find_ffmpeg() -> str | None:
    """Return path to ffmpeg executable if available locally or on PATH."""
    local_candidates = (
        APP_DIR / "ffmpeg.exe",
        APP_DIR / "bin" / "ffmpeg.exe",
        BUNDLE_DIR / "ffmpeg.exe",
        BUNDLE_DIR / "bin" / "ffmpeg.exe",
    )
    for candidate in local_candidates:
        if candidate.is_file():
            return str(candidate)

    found = shutil.which("ffmpeg")
    if found:
        return found

    winget_root = Path.home() / "AppData" / "Local" / "Microsoft" / "WinGet" / "Packages"
    if winget_root.is_dir():
        for exe in winget_root.rglob("ffmpeg.exe"):
            return str(exe)
    return None


def find_ffprobe() -> str | None:
    """Return path to ffprobe executable next to ffmpeg or on PATH."""
    ffmpeg = find_ffmpeg()
    if ffmpeg:
        sibling = Path(ffmpeg).with_name("ffprobe.exe" if sys.platform == "win32" else "ffprobe")
        if sibling.is_file():
            return str(sibling)
    return shutil.which("ffprobe")


def _subprocess_flags() -> int:
    return subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def probe_codecs(video_path: Path) -> tuple[str | None, str | None]:
    """Return (video_codec, audio_codec) for the given media file via ffprobe."""
    ffprobe = find_ffprobe()
    if not ffprobe or not video_path.is_file():
        return None, None

    def _query(select_stream: str) -> str | None:
        res = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-select_streams",
                select_stream,
                "-show_entries",
                "stream=codec_name",
                "-of",
                "default=nw=1:nk=1",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=_subprocess_flags(),
        )
        if res.returncode != 0:
            return None
        val = res.stdout.strip().splitlines()
        return val[0].strip().lower() if val else None

    return _query("v:0"), _query("a:0")


def ensure_premiere_compatible(video_path: Path) -> tuple[bool, str]:
    """Transcode VP9/AV1 or non-AAC MP4 streams to Premiere-friendly H.264 + AAC.

    Returns (converted, info_message).
    """
    if not video_path.is_file():
        return False, "Файл не найден"

    vcodec, acodec = probe_codecs(video_path)
    if vcodec is None:
        return False, "Пропуск проверки кодека (ffprobe недоступен)"

    need_v = vcodec not in ("h264", "avc1")
    need_a = acodec is not None and acodec not in ("aac", "mp3", "alac")

    if not need_v and not need_a:
        return False, f"Кодек {vcodec} уже совместим"

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return False, f"Видео в кодеке {vcodec}, но ffmpeg не найден для конвертации"

    tmp_path = video_path.with_name(f"{video_path.stem}.premiere_tmp.mp4")
    if tmp_path.exists():
        tmp_path.unlink(missing_ok=True)

    cmd: list[str] = [
        ffmpeg,
        "-y",
        "-i",
        str(video_path),
        "-map",
        "0:v:0",
        "-map",
        "0:a?",
    ]
    if need_v:
        cmd.extend(["-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p"])
    else:
        cmd.extend(["-c:v", "copy"])

    if acodec is not None:
        if need_a:
            cmd.extend(["-c:a", "aac", "-b:a", "192k"])
        else:
            cmd.extend(["-c:a", "copy"])

    cmd.extend(["-movflags", "+faststart", str(tmp_path)])

    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=_subprocess_flags(),
    )
    if res.returncode != 0 or not tmp_path.is_file() or tmp_path.stat().st_size == 0:
        tmp_path.unlink(missing_ok=True)
        err_tail = (res.stderr or "").strip().splitlines()[-1:] or ["ошибка ffmpeg"]
        raise RuntimeError(f"Ошибка конвертации в H.264: {err_tail[0]}")

    os.replace(tmp_path, video_path)
    return True, f"Сконвертировано для Premiere Pro ({vcodec} → H.264)"


def _is_cookie_db_error(raw_error: str) -> bool:
    lower = raw_error.lower()
    return (
        ("could not copy" in lower and "cookie" in lower)
        or "dpapi" in lower
        or "failed to decrypt" in lower
        or ("could not find" in lower and "cookies database" in lower)
    )


def _classify_error(raw_error: str) -> str:
    lower = raw_error.lower()
    if _is_cookie_db_error(raw_error):
        return (
            f"{raw_error}\n"
            "Подсказка: Chrome/Edge блокирует чтение cookies пока браузер открыт или из-за шифрования Windows. "
            "Для обычных роликов переключите Cookies на «Не использовать». "
            "Для закрытых/ограниченных роликов используйте «Файл cookies.txt...» или «Mozilla Firefox»."
        )
    if (
        "isn't available to everyone" in lower
        or "certain audiences" in lower
        or "empty media response" in lower
        or "restricted video" in lower
        or "login required" in lower
        or "cookies" in lower
        or "rate-limit" in lower
        or "401" in lower
    ):
        return (
            f"{raw_error}\n"
            "Подсказка: ролик ограничен для анонимного просмотра (возраст/аудитория/вход). "
            "Выберите «Файл cookies.txt...» (или «Mozilla Firefox», если вы там вошли в Instagram)."
        )
    if "unsupported url" in lower:
        return f"{raw_error}\nПодсказка: эта ссылка не поддерживается или ведёт не на видео."
    if "private" in lower or "unavailable" in lower:
        return f"{raw_error}\nПодсказка: видео удалено или доступ к нему закрыт."
    return raw_error


def _format_speed(speed_bps: float | None) -> str:
    if not speed_bps or speed_bps <= 0:
        return ""
    if speed_bps >= 1024 * 1024:
        return f"{speed_bps / (1024 * 1024):.1f} МБ/с"
    if speed_bps >= 1024:
        return f"{speed_bps / 1024:.0f} КБ/с"
    return f"{speed_bps:.0f} Б/с"


def _format_eta(eta_seconds: float | int | None) -> str:
    if eta_seconds is None or eta_seconds < 0:
        return ""
    total = int(eta_seconds)
    mins, secs = divmod(total, 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


class _YdlLogger:
    """Route yt-dlp warnings and errors to the GUI callback."""

    def __init__(self, on_log: Callable[[str], None] | None, errors: list[str]) -> None:
        self._on_log = on_log
        self._errors = errors

    def debug(self, msg: str) -> None:
        pass

    def info(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        clean = _ANSI_RE.sub("", msg).strip()
        if not clean:
            return
        if self._on_log:
            self._on_log(f"WARNING: {clean}")

    def error(self, msg: str) -> None:
        clean = _ANSI_RE.sub("", msg).strip()
        if not clean:
            return
        if not clean.startswith("ERROR:"):
            clean = f"ERROR: {clean}"
        self._errors.append(clean)
        if self._on_log:
            self._on_log(clean)


def download_url(
    url: str,
    output_dir: Path,
    quality_key: str = "best",
    cookies_browser: str = "none",
    cookies_file: str = "",
    premiere_compatible: bool = True,
    on_progress: Callable[[float, str], None] | None = None,
    on_log: Callable[[str], None] | None = None,
    is_cancelled: Callable[[], bool] | None = None,
    register_process: Callable[[Any], None] | None = None,
) -> DownloadResult:
    """Download a single video URL into output_dir using embedded yt-dlp."""
    del register_process  # kept for backwards-compatible signature
    output_dir.mkdir(parents=True, exist_ok=True)
    output_template = str(output_dir / "%(title).80B [%(id)s].%(ext)s")

    _, quality_opts = QUALITY_PRESETS.get(quality_key, QUALITY_PRESETS["best"])
    last_errors: list[str] = []
    saved_paths: list[str] = []

    def progress_hook(data: dict[str, Any]) -> None:
        if is_cancelled and is_cancelled():
            raise DownloadCancelled("Загрузка остановлена пользователем")

        status = data.get("status")
        if status == "downloading":
            downloaded = data.get("downloaded_bytes") or 0
            total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
            if total > 0:
                pct = min(100.0, max(0.0, (downloaded / total) * 100.0))
            else:
                pct_str = _ANSI_RE.sub("", str(data.get("_percent_str") or "0")).strip().rstrip("%")
                try:
                    pct = float(pct_str)
                except ValueError:
                    pct = 0.0

            details_parts = [f"{pct:.0f}%"]
            speed_text = _format_speed(data.get("speed"))
            if speed_text:
                details_parts.append(speed_text)
            eta_text = _format_eta(data.get("eta"))
            if eta_text:
                details_parts.append(f"осталось {eta_text}")
            if on_progress:
                on_progress(pct, " • ".join(details_parts))
        elif status == "finished":
            filename = data.get("filename")
            if isinstance(filename, str) and filename:
                saved_paths.append(filename)
            if on_progress:
                on_progress(100.0, "Обработка файла...")

    def postprocessor_hook(data: dict[str, Any]) -> None:
        if data.get("status") == "finished":
            filepath = (data.get("info_dict") or {}).get("filepath")
            if isinstance(filepath, str) and filepath:
                saved_paths.append(filepath)

    ydl_opts: dict[str, Any] = {
        "outtmpl": output_template,
        "noplaylist": True,
        "windowsfilenames": True,
        "nocolor": True,
        "quiet": True,
        "no_warnings": False,
        "logger": _YdlLogger(on_log, last_errors),
        "progress_hooks": [progress_hook],
        "postprocessor_hooks": [postprocessor_hook],
        **quality_opts,
    }

    ffmpeg_path = find_ffmpeg()
    if ffmpeg_path:
        ydl_opts["ffmpeg_location"] = str(Path(ffmpeg_path).parent)

    if cookies_browser == "file":
        cookie_path = Path(cookies_file.strip()) if cookies_file else None
        if cookie_path and cookie_path.is_file():
            ydl_opts["cookiefile"] = str(cookie_path)
        else:
            return DownloadResult(
                url=url,
                success=False,
                error_message="Выбран режим «Файл cookies.txt», но файл не найден. Укажите корректный файл cookies.txt.",
                fatal_cookie_error=True,
            )
    elif cookies_browser and cookies_browser != "none":
        ydl_opts["cookiesfrombrowser"] = (cookies_browser,)

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if is_cancelled and is_cancelled():
                return DownloadResult(url=url, success=False, cancelled=True)

            final_path: str | None = None
            if isinstance(info, dict):
                requested = info.get("requested_downloads") or []
                if requested and isinstance(requested[0], dict):
                    final_path = requested[0].get("filepath")
                if not final_path:
                    final_path = info.get("_filename")
            if not final_path and saved_paths:
                final_path = saved_paths[-1]

            if premiere_compatible and quality_key != "audio" and final_path:
                final_file = Path(final_path)
                if final_file.is_file():
                    if on_progress:
                        on_progress(100.0, "Проверка кодека для Premiere Pro...")
                    converted, msg = ensure_premiere_compatible(final_file)
                    if converted and on_log:
                        on_log(f"INFO: {msg}")

            if on_progress:
                on_progress(100.0, "Готово")
            return DownloadResult(url=url, success=True, saved_path=final_path)
    except DownloadCancelled:
        return DownloadResult(url=url, success=False, cancelled=True)
    except DownloadError as exc:
        if is_cancelled and is_cancelled():
            return DownloadResult(url=url, success=False, cancelled=True)
        raw_err = last_errors[-1] if last_errors else _ANSI_RE.sub("", str(exc)).strip()
        return DownloadResult(
            url=url,
            success=False,
            error_message=_classify_error(raw_err),
            fatal_cookie_error=_is_cookie_db_error(raw_err),
        )
    except Exception as exc:
        if is_cancelled and is_cancelled():
            return DownloadResult(url=url, success=False, cancelled=True)
        raw_err = last_errors[-1] if last_errors else str(exc)
        return DownloadResult(
            url=url,
            success=False,
            error_message=_classify_error(raw_err),
            fatal_cookie_error=_is_cookie_db_error(raw_err),
        )
