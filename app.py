"""Desktop GUI application for downloading videos from messy pasted links."""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

from downloader import (
    APP_DIR,
    BROWSER_OPTIONS,
    BUNDLE_DIR,
    QUALITY_PRESETS,
    download_url,
    ensure_premiere_compatible,
    find_ffmpeg,
    find_yt_dlp,
)
from url_parser import extract_urls


def _resolve_config_path() -> Path:
    local_cfg = APP_DIR / "config.json"
    if local_cfg.is_file() or os.access(APP_DIR, os.W_OK):
        return local_cfg
    appdata = Path(os.environ.get("APPDATA", Path.home())) / "VideoDownloader"
    appdata.mkdir(parents=True, exist_ok=True)
    return appdata / "config.json"


CONFIG_PATH = _resolve_config_path()
ICON_PATH = BUNDLE_DIR / "assets" / "app.ico"

# Color palette (modern slate dark theme)
BG_ROOT = "#0F172A"
BG_CARD = "#1E293B"
BG_INPUT = "#0B1120"
BORDER_COLOR = "#334155"
FG_PRIMARY = "#F8FAFC"
FG_MUTED = "#94A3B8"
ACCENT = "#4F46E5"
ACCENT_HOVER = "#4338CA"
BTN_SECONDARY = "#334155"
BTN_SECONDARY_HOVER = "#475569"
BTN_DANGER = "#DC2626"
BTN_DANGER_HOVER = "#B91C1C"
COLOR_SUCCESS = "#34D399"
COLOR_ERROR = "#F87171"
COLOR_WARNING = "#FBBF24"
COLOR_INFO = "#60A5FA"


def _default_download_dir() -> Path:
    downloads = Path.home() / "Downloads"
    if downloads.is_dir():
        return downloads / "VideoDownloader"
    return Path.home() / "VideoDownloader"


def _load_config() -> dict[str, Any]:
    defaults: dict[str, Any] = {
        "output_dir": str(_default_download_dir()),
        "quality": "best",
        "cookies_browser": "none",
        "cookies_file": "",
        "premiere_h264": True,
    }
    if not CONFIG_PATH.is_file():
        return defaults
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            for key in ("output_dir", "quality", "cookies_browser", "cookies_file"):
                val = data.get(key)
                if isinstance(val, str) and (val or key == "cookies_file"):
                    defaults[key] = val
            if isinstance(data.get("premiere_h264"), bool):
                defaults["premiere_h264"] = data["premiere_h264"]
    except (OSError, json.JSONDecodeError):
        pass
    return defaults


def _save_config(cfg: dict[str, Any]) -> None:
    try:
        CONFIG_PATH.write_text(
            json.dumps(cfg, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except OSError:
        pass


class VideoDownloaderApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Загрузчик видео — Instagram, YouTube, TikTok и др.")
        self.root.geometry("860x720")
        self.root.minsize(720, 600)
        self.root.configure(bg=BG_ROOT)

        if ICON_PATH.is_file() and sys.platform == "win32":
            try:
                self.root.iconbitmap(str(ICON_PATH))
            except tk.TclError:
                pass

        self.config_data = _load_config()
        self.ui_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.is_downloading = False
        self.cancel_event = threading.Event()
        self.active_proc: subprocess.Popen[str] | None = None
        self.proc_lock = threading.Lock()

        self._setup_styles()
        self._build_ui()
        self._update_link_counter()
        self._check_dependencies()
        self.root.after(80, self._poll_queue)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _setup_styles(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(
            "Dark.Horizontal.TProgressbar",
            troughcolor=BG_INPUT,
            background=ACCENT,
            bordercolor=BORDER_COLOR,
            lightcolor=ACCENT,
            darkcolor=ACCENT,
            thickness=10,
        )
        style.configure(
            "Dark.TCombobox",
            fieldbackground=BG_INPUT,
            background=BTN_SECONDARY,
            foreground=FG_PRIMARY,
            arrowcolor=FG_PRIMARY,
            bordercolor=BORDER_COLOR,
            lightcolor=BORDER_COLOR,
            darkcolor=BORDER_COLOR,
        )
        style.map(
            "Dark.TCombobox",
            fieldbackground=[("readonly", BG_INPUT)],
            foreground=[("readonly", FG_PRIMARY)],
            selectbackground=[("readonly", BG_INPUT)],
            selectforeground=[("readonly", FG_PRIMARY)],
        )

    def _make_button(
        self,
        parent: tk.Widget,
        text: str,
        command: object,
        bg: str = BTN_SECONDARY,
        hover_bg: str = BTN_SECONDARY_HOVER,
        fg: str = FG_PRIMARY,
        font: tuple[str, int, str] | tuple[str, int] = ("Segoe UI", 10),
        padx: int = 12,
        pady: int = 7,
    ) -> tk.Button:
        btn = tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground=hover_bg,
            activeforeground=fg,
            relief="flat",
            bd=0,
            cursor="hand2",
            font=font,
            padx=padx,
            pady=pady,
        )
        btn.bind("<Enter>", lambda _e: btn.cget("state") == "normal" and btn.configure(bg=hover_bg))
        btn.bind("<Leave>", lambda _e: btn.cget("state") == "normal" and btn.configure(bg=bg))
        return btn

    def _bind_clipboard_shortcuts(self, widget: tk.Widget) -> None:
        """Ensure Ctrl+C/V/X/A work on Windows even when the Russian keyboard layout is active."""

        def on_ctrl_key(event: tk.Event) -> str | None:
            # Windows virtual keycodes: A=65, C=67, V=86, X=88
            code = getattr(event, "keycode", None)
            if code == 86:
                widget.event_generate("<<Paste>>")
                self.root.after(10, self._update_link_counter)
                return "break"
            if code == 67:
                widget.event_generate("<<Copy>>")
                return "break"
            if code == 88:
                widget.event_generate("<<Cut>>")
                self.root.after(10, self._update_link_counter)
                return "break"
            if code == 65:
                if isinstance(widget, tk.Text):
                    widget.tag_add("sel", "1.0", "end-1c")
                elif isinstance(widget, tk.Entry):
                    widget.select_range(0, "end")
                    widget.icursor("end")
                return "break"
            return None

        widget.bind("<Control-KeyPress>", on_ctrl_key)

    def _attach_context_menu(self, text_widget: tk.Text) -> None:
        menu = tk.Menu(text_widget, tearoff=0, bg=BG_CARD, fg=FG_PRIMARY, activebackground=ACCENT)
        menu.add_command(
            label="Вставить",
            command=lambda: (text_widget.event_generate("<<Paste>>"), self._update_link_counter()),
        )
        menu.add_command(label="Копировать", command=lambda: text_widget.event_generate("<<Copy>>"))
        menu.add_command(
            label="Вырезать",
            command=lambda: (text_widget.event_generate("<<Cut>>"), self._update_link_counter()),
        )
        menu.add_separator()
        menu.add_command(
            label="Выделить всё",
            command=lambda: text_widget.tag_add("sel", "1.0", "end-1c"),
        )
        menu.add_command(label="Очистить", command=self._clear_links)

        def show_menu(event: tk.Event) -> None:
            menu.tk_popup(event.x_root, event.y_root)

        text_widget.bind("<Button-3>", show_menu)

    def _build_ui(self) -> None:
        container = tk.Frame(self.root, bg=BG_ROOT, padx=18, pady=16)
        container.pack(fill="both", expand=True)

        # Header
        header = tk.Frame(container, bg=BG_ROOT)
        header.pack(fill="x", pady=(0, 12))
        tk.Label(
            header,
            text="Загрузчик видео",
            bg=BG_ROOT,
            fg=FG_PRIMARY,
            font=("Segoe UI", 17, "bold"),
        ).pack(side="left")
        tk.Label(
            header,
            text="Instagram • YouTube • TikTok • VK • X • и другие",
            bg=BG_ROOT,
            fg=FG_MUTED,
            font=("Segoe UI", 10),
        ).pack(side="right", pady=(6, 0))

        # Card 1: Destination folder & options
        folder_card = tk.Frame(
            container,
            bg=BG_CARD,
            highlightthickness=1,
            highlightbackground=BORDER_COLOR,
            padx=14,
            pady=12,
        )
        folder_card.pack(fill="x", pady=(0, 12))

        tk.Label(
            folder_card,
            text="Папка для сохранения:",
            bg=BG_CARD,
            fg=FG_PRIMARY,
            font=("Segoe UI", 10, "bold"),
        ).pack(anchor="w", pady=(0, 6))

        folder_row = tk.Frame(folder_card, bg=BG_CARD)
        folder_row.pack(fill="x", pady=(0, 10))

        self.folder_var = tk.StringVar(value=self.config_data["output_dir"])
        self.folder_entry = tk.Entry(
            folder_row,
            textvariable=self.folder_var,
            bg=BG_INPUT,
            fg=FG_PRIMARY,
            insertbackground=FG_PRIMARY,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BORDER_COLOR,
            highlightcolor=ACCENT,
            font=("Segoe UI", 10),
        )
        self.folder_entry.pack(side="left", fill="x", expand=True, ipady=6, padx=(0, 8))
        self._bind_clipboard_shortcuts(self.folder_entry)

        self._make_button(
            folder_row,
            text="Выбрать папку...",
            command=self._choose_folder,
        ).pack(side="left", padx=(0, 6))

        self._make_button(
            folder_row,
            text="Открыть папку",
            command=self._open_folder,
        ).pack(side="left")

        # Options row
        options_row = tk.Frame(folder_card, bg=BG_CARD)
        options_row.pack(fill="x")

        tk.Label(
            options_row,
            text="Качество:",
            bg=BG_CARD,
            fg=FG_MUTED,
            font=("Segoe UI", 9),
        ).pack(side="left", padx=(0, 6))

        self._quality_label_to_key = {label: key for key, (label, _) in QUALITY_PRESETS.items()}
        self._quality_key_to_label = {key: label for key, (label, _) in QUALITY_PRESETS.items()}
        initial_quality_label = self._quality_key_to_label.get(
            self.config_data["quality"],
            self._quality_key_to_label["best"],
        )
        self.quality_var = tk.StringVar(value=initial_quality_label)
        self.quality_combo = ttk.Combobox(
            options_row,
            textvariable=self.quality_var,
            values=list(self._quality_label_to_key.keys()),
            state="readonly",
            width=24,
            style="Dark.TCombobox",
            font=("Segoe UI", 9),
        )
        self.quality_combo.pack(side="left", padx=(0, 18))
        self.quality_combo.bind("<<ComboboxSelected>>", lambda _e: self._persist_settings())

        tk.Label(
            options_row,
            text="Cookies (если сайт просит вход):",
            bg=BG_CARD,
            fg=FG_MUTED,
            font=("Segoe UI", 9),
        ).pack(side="left", padx=(0, 6))

        self._browser_label_to_key = {label: key for key, label in BROWSER_OPTIONS.items()}
        self._browser_key_to_label = dict(BROWSER_OPTIONS)
        initial_browser_label = self._browser_key_to_label.get(
            self.config_data["cookies_browser"],
            self._browser_key_to_label["none"],
        )
        self.browser_var = tk.StringVar(value=initial_browser_label)
        self.browser_combo = ttk.Combobox(
            options_row,
            textvariable=self.browser_var,
            values=list(self._browser_label_to_key.keys()),
            state="readonly",
            width=20,
            style="Dark.TCombobox",
            font=("Segoe UI", 9),
        )
        self.browser_combo.pack(side="left", padx=(0, 6))
        self.browser_combo.bind("<<ComboboxSelected>>", self._on_cookies_mode_changed)

        self._make_button(
            options_row,
            text="?",
            command=self._show_cookies_help,
            font=("Segoe UI", 9, "bold"),
            padx=8,
            pady=2,
        ).pack(side="left")

        # Premiere Pro compatibility row
        premiere_row = tk.Frame(folder_card, bg=BG_CARD)
        premiere_row.pack(fill="x", pady=(10, 0))

        self.premiere_var = tk.BooleanVar(value=bool(self.config_data.get("premiere_h264", True)))
        self.premiere_check = tk.Checkbutton(
            premiere_row,
            text="Совместимость с Premiere Pro (автоконвертация VP9/AV1 → H.264)",
            variable=self.premiere_var,
            command=self._persist_settings,
            bg=BG_CARD,
            fg=FG_PRIMARY,
            activebackground=BG_CARD,
            activeforeground=FG_PRIMARY,
            selectcolor=BG_INPUT,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
            font=("Segoe UI", 9),
        )
        self.premiere_check.pack(side="left")

        self.fix_premiere_btn = self._make_button(
            premiere_row,
            text="Починить папку для Premiere",
            command=self._fix_folder_for_premiere,
            font=("Segoe UI", 9),
            padx=10,
            pady=3,
        )
        self.fix_premiere_btn.pack(side="right")

        # Optional cookies.txt row (shown when "Файл cookies.txt..." is selected)
        self.cookies_row = tk.Frame(folder_card, bg=BG_CARD)
        tk.Label(
            self.cookies_row,
            text="Файл cookies.txt:",
            bg=BG_CARD,
            fg=FG_MUTED,
            font=("Segoe UI", 9),
        ).pack(side="left", padx=(0, 8))

        self.cookies_file_var = tk.StringVar(value=self.config_data["cookies_file"])
        self.cookies_entry = tk.Entry(
            self.cookies_row,
            textvariable=self.cookies_file_var,
            bg=BG_INPUT,
            fg=FG_PRIMARY,
            insertbackground=FG_PRIMARY,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BORDER_COLOR,
            highlightcolor=ACCENT,
            font=("Segoe UI", 9),
        )
        self.cookies_entry.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 8))
        self._bind_clipboard_shortcuts(self.cookies_entry)

        self._make_button(
            self.cookies_row,
            text="Выбрать cookies.txt...",
            command=self._choose_cookies_file,
            font=("Segoe UI", 9),
            padx=10,
            pady=4,
        ).pack(side="left")

        if self.config_data["cookies_browser"] == "file":
            self.cookies_row.pack(fill="x", pady=(10, 0))

        # Card 2: Links input
        links_card = tk.Frame(
            container,
            bg=BG_CARD,
            highlightthickness=1,
            highlightbackground=BORDER_COLOR,
            padx=14,
            pady=12,
        )
        links_card.pack(fill="both", expand=True, pady=(0, 12))

        links_header = tk.Frame(links_card, bg=BG_CARD)
        links_header.pack(fill="x", pady=(0, 4))

        tk.Label(
            links_header,
            text="Ссылки на видео (можно кидать прямо с текстом из чата):",
            bg=BG_CARD,
            fg=FG_PRIMARY,
            font=("Segoe UI", 10, "bold"),
        ).pack(side="left")

        self.link_count_var = tk.StringVar(value="Найдено ссылок: 0")
        self.link_count_label = tk.Label(
            links_header,
            textvariable=self.link_count_var,
            bg=BG_CARD,
            fg=COLOR_INFO,
            font=("Segoe UI", 10, "bold"),
        )
        self.link_count_label.pack(side="right")

        tk.Label(
            links_card,
            text=(
                "Пример: [11.12.2026 18:14] ADMIN: https://www.instagram.com/reel/... "
                "— дата, время и ник отбросятся автоматически."
            ),
            bg=BG_CARD,
            fg=FG_MUTED,
            font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(0, 8))

        text_frame = tk.Frame(links_card, bg=BORDER_COLOR, padx=1, pady=1)
        text_frame.pack(fill="both", expand=True, pady=(0, 10))

        self.links_text = tk.Text(
            text_frame,
            height=9,
            bg=BG_INPUT,
            fg=FG_PRIMARY,
            insertbackground=FG_PRIMARY,
            selectbackground=ACCENT,
            relief="flat",
            wrap="word",
            font=("Consolas", 10),
            padx=10,
            pady=8,
            undo=True,
        )
        links_scroll = ttk.Scrollbar(text_frame, orient="vertical", command=self.links_text.yview)
        self.links_text.configure(yscrollcommand=links_scroll.set)
        links_scroll.pack(side="right", fill="y")
        self.links_text.pack(side="left", fill="both", expand=True)

        self._bind_clipboard_shortcuts(self.links_text)
        self._attach_context_menu(self.links_text)
        self.links_text.bind("<KeyRelease>", lambda _e: self._update_link_counter())
        self.links_text.bind("<<Paste>>", lambda _e: self.root.after(15, self._update_link_counter))

        # Action bar
        action_bar = tk.Frame(links_card, bg=BG_CARD)
        action_bar.pack(fill="x")

        self.paste_btn = self._make_button(
            action_bar,
            text="Вставить из буфера",
            command=self._paste_from_clipboard,
        )
        self.paste_btn.pack(side="left", padx=(0, 8))

        self.clean_btn = self._make_button(
            action_bar,
            text="Убрать мусор (оставить ссылки)",
            command=self._clean_text_in_place,
        )
        self.clean_btn.pack(side="left", padx=(0, 8))

        self.clear_btn = self._make_button(
            action_bar,
            text="Очистить",
            command=self._clear_links,
        )
        self.clear_btn.pack(side="left")

        self.stop_btn = self._make_button(
            action_bar,
            text="Остановить",
            command=self._stop_downloads,
            bg=BTN_DANGER,
            hover_bg=BTN_DANGER_HOVER,
            font=("Segoe UI", 10, "bold"),
            padx=14,
        )
        self.stop_btn.configure(state="disabled")
        self.stop_btn.pack(side="right", padx=(8, 0))

        self.download_btn = self._make_button(
            action_bar,
            text="Скачать все",
            command=self._start_downloads,
            bg=ACCENT,
            hover_bg=ACCENT_HOVER,
            font=("Segoe UI", 10, "bold"),
            padx=18,
        )
        self.download_btn.pack(side="right")

        # Card 3: Progress & Log
        status_card = tk.Frame(
            container,
            bg=BG_CARD,
            highlightthickness=1,
            highlightbackground=BORDER_COLOR,
            padx=14,
            pady=12,
        )
        status_card.pack(fill="both", expand=False)

        progress_top = tk.Frame(status_card, bg=BG_CARD)
        progress_top.pack(fill="x", pady=(0, 6))

        self.status_var = tk.StringVar(value="Готов к работе")
        tk.Label(
            progress_top,
            textvariable=self.status_var,
            bg=BG_CARD,
            fg=FG_PRIMARY,
            font=("Segoe UI", 10, "bold"),
        ).pack(side="left")

        self.progress_detail_var = tk.StringVar(value="")
        tk.Label(
            progress_top,
            textvariable=self.progress_detail_var,
            bg=BG_CARD,
            fg=FG_MUTED,
            font=("Segoe UI", 9),
        ).pack(side="right")

        self.progress_bar = ttk.Progressbar(
            status_card,
            mode="determinate",
            maximum=100,
            style="Dark.Horizontal.TProgressbar",
        )
        self.progress_bar.pack(fill="x", pady=(0, 10))

        log_frame = tk.Frame(status_card, bg=BORDER_COLOR, padx=1, pady=1)
        log_frame.pack(fill="both", expand=True)

        self.log_text = tk.Text(
            log_frame,
            height=8,
            bg=BG_INPUT,
            fg=FG_MUTED,
            relief="flat",
            wrap="word",
            state="disabled",
            font=("Consolas", 9),
            padx=10,
            pady=8,
        )
        log_scroll = ttk.Scrollbar(log_frame, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=log_scroll.set)
        log_scroll.pack(side="right", fill="y")
        self.log_text.pack(side="left", fill="both", expand=True)

        self.log_text.tag_configure("info", foreground=COLOR_INFO)
        self.log_text.tag_configure("success", foreground=COLOR_SUCCESS)
        self.log_text.tag_configure("warning", foreground=COLOR_WARNING)
        self.log_text.tag_configure("error", foreground=COLOR_ERROR)
        self.log_text.tag_configure("muted", foreground=FG_MUTED)

    def _check_dependencies(self) -> None:
        if not find_yt_dlp():
            self._append_log("Внимание: yt-dlp не найден!", "error")
        if not find_ffmpeg():
            self._append_log(
                "Предупреждение: ffmpeg не найден — некоторые видео могут скачиваться без объединения дорожек.",
                "warning",
            )

    def _persist_settings(self) -> None:
        quality_key = self._quality_label_to_key.get(self.quality_var.get(), "best")
        browser_key = self._browser_label_to_key.get(self.browser_var.get(), "none")
        self.config_data = {
            "output_dir": self.folder_var.get().strip() or str(_default_download_dir()),
            "quality": quality_key,
            "cookies_browser": browser_key,
            "cookies_file": self.cookies_file_var.get().strip(),
            "premiere_h264": bool(self.premiere_var.get()),
        }
        _save_config(self.config_data)

    def _on_cookies_mode_changed(self, _event: tk.Event | None = None) -> None:
        browser_key = self._browser_label_to_key.get(self.browser_var.get(), "none")
        if browser_key == "file":
            self.cookies_row.pack(fill="x", pady=(10, 0))
            if not self.cookies_file_var.get().strip():
                self._choose_cookies_file()
        else:
            self.cookies_row.pack_forget()
        self._persist_settings()

    def _choose_cookies_file(self) -> None:
        initial = self.cookies_file_var.get().strip()
        initial_dir = str(Path(initial).parent) if initial and Path(initial).parent.exists() else str(Path.home() / "Downloads")
        chosen = filedialog.askopenfilename(
            parent=self.root,
            title="Выберите файл cookies.txt",
            initialdir=initial_dir,
            filetypes=[("Cookies files", "*.txt"), ("All files", "*.*")],
        )
        if chosen:
            self.cookies_file_var.set(str(Path(chosen)))
            self._persist_settings()

    def _show_cookies_help(self) -> None:
        messagebox.showinfo(
            "Как настроить Cookies",
            "• «Не использовать» — подходит для большинства обычных публичных видео.\n\n"
            "• Если Instagram пишет «isn't available to everyone» — ролик требует входа в аккаунт.\n\n"
            "• Почему не срабатывает «Google Chrome» / «Microsoft Edge»:\n"
            "  На Windows Chrome/Edge блокируют доступ к своим cookies пока браузер открыт и шифруют их.\n\n"
            "• Надёжный способ для Chrome/Edge (занимает 30 секунд):\n"
            "  1) Поставьте расширение «Get cookies.txt LOCALLY» в Chrome/Edge.\n"
            "  2) Откройте instagram.com (где вы вошли в аккаунт) и сохраните файл cookies.txt.\n"
            "  3) Выберите здесь «Файл cookies.txt...» и укажите этот файл.",
            parent=self.root,
        )

    def _choose_folder(self) -> None:
        initial = self.folder_var.get().strip()
        if not initial or not Path(initial).exists():
            initial = str(Path.home())
        chosen = filedialog.askdirectory(
            parent=self.root,
            title="Выберите папку для сохранения видео",
            initialdir=initial,
        )
        if chosen:
            self.folder_var.set(str(Path(chosen)))
            self._persist_settings()

    def _open_folder(self) -> None:
        folder = Path(self.folder_var.get().strip() or str(_default_download_dir()))
        folder.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(folder))
        else:
            subprocess.Popen(["xdg-open", str(folder)])

    def _get_extracted_urls(self) -> list[str]:
        raw = self.links_text.get("1.0", "end-1c")
        return extract_urls(raw)

    def _update_link_counter(self) -> None:
        urls = self._get_extracted_urls()
        count = len(urls)
        self.link_count_var.set(f"Найдено ссылок: {count}")
        self.link_count_label.configure(fg=COLOR_SUCCESS if count > 0 else FG_MUTED)

    def _paste_from_clipboard(self) -> None:
        try:
            clip = self.root.clipboard_get()
        except tk.TclError:
            messagebox.showinfo("Буфер обмена пуст", "В буфере обмена нет текста.", parent=self.root)
            return

        clip = clip.strip()
        if not clip:
            return
        existing = self.links_text.get("1.0", "end-1c").strip()
        if existing:
            self.links_text.insert("end", "\n" + clip)
        else:
            self.links_text.delete("1.0", "end")
            self.links_text.insert("1.0", clip)
        self._update_link_counter()

    def _clean_text_in_place(self) -> None:
        urls = self._get_extracted_urls()
        if not urls:
            messagebox.showinfo(
                "Ссылки не найдены",
                "В тексте не обнаружено ни одной ссылки на видео.",
                parent=self.root,
            )
            return
        self.links_text.delete("1.0", "end")
        self.links_text.insert("1.0", "\n".join(urls))
        self._update_link_counter()

    def _clear_links(self) -> None:
        self.links_text.delete("1.0", "end")
        self._update_link_counter()

    def _append_log(self, message: str, tag: str = "muted") -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", message + "\n", tag)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _set_busy(self, busy: bool) -> None:
        self.is_downloading = busy
        if busy:
            self.download_btn.configure(state="disabled", bg=BTN_SECONDARY)
            self.stop_btn.configure(state="normal", bg=BTN_DANGER)
            self.clean_btn.configure(state="disabled")
            self.clear_btn.configure(state="disabled")
            self.fix_premiere_btn.configure(state="disabled")
        else:
            self.download_btn.configure(state="normal", bg=ACCENT)
            self.stop_btn.configure(state="disabled", bg=BTN_SECONDARY)
            self.clean_btn.configure(state="normal")
            self.clear_btn.configure(state="normal")
            self.fix_premiere_btn.configure(state="normal")

    def _fix_folder_for_premiere(self) -> None:
        if self.is_downloading:
            return
        folder_str = self.folder_var.get().strip()
        folder = Path(folder_str) if folder_str else None
        if not folder or not folder.is_dir():
            messagebox.showwarning("Папка не найдена", "Укажите существующую папку с видео.", parent=self.root)
            return

        mp4_files = sorted(folder.glob("*.mp4"))
        if not mp4_files:
            messagebox.showinfo("Нет файлов", "В выбранной папке нет .mp4 файлов.", parent=self.root)
            return

        self.cancel_event.clear()
        self._set_busy(True)
        self.progress_bar["value"] = 0
        self.status_var.set(f"Проверка кодеков ({len(mp4_files)} файлов)...")
        self.progress_detail_var.set("")
        self._append_log(f"--- Проверка {len(mp4_files)} MP4 в {folder} для Premiere Pro ---", "info")

        thread = threading.Thread(
            target=self._fix_folder_worker,
            args=(mp4_files,),
            daemon=True,
        )
        thread.start()

    def _fix_folder_worker(self, mp4_files: list[Path]) -> None:
        total = len(mp4_files)
        converted_count = 0
        fail_count = 0

        for idx, path in enumerate(mp4_files, start=1):
            if self.cancel_event.is_set():
                break
            pct = (idx - 1) / total * 100.0
            self.ui_queue.put(("progress", pct))
            self.ui_queue.put(("status", (f"Проверка {idx} из {total}...", path.name)))
            try:
                converted, msg = ensure_premiere_compatible(path)
                if converted:
                    converted_count += 1
                    self.ui_queue.put(("log", (f"  ✓ {path.name}: {msg}", "success")))
            except Exception as exc:
                fail_count += 1
                self.ui_queue.put(("log", (f"  ✗ {path.name}: {exc}", "error")))

        self.ui_queue.put(("progress", 100.0))
        self.ui_queue.put(("done_fix", (converted_count, fail_count, total, self.cancel_event.is_set())))

    def _start_downloads(self) -> None:
        if self.is_downloading:
            return

        urls = self._get_extracted_urls()
        if not urls:
            messagebox.showwarning(
                "Нет ссылок",
                "Вставьте хотя бы одну ссылку на видео (можно вместе с текстом из чата).",
                parent=self.root,
            )
            return

        folder_str = self.folder_var.get().strip()
        if not folder_str:
            messagebox.showwarning("Не указана папка", "Укажите папку для сохранения.", parent=self.root)
            return

        output_dir = Path(folder_str)
        try:
            output_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            messagebox.showerror(
                "Ошибка папки",
                f"Не удалось создать папку:\n{output_dir}\n\n{exc}",
                parent=self.root,
            )
            return

        self._persist_settings()
        quality_key = self.config_data["quality"]
        cookies_browser = self.config_data["cookies_browser"]
        cookies_file = self.config_data["cookies_file"]
        premiere_h264 = bool(self.config_data.get("premiere_h264", True))

        self.cancel_event.clear()
        self._set_busy(True)
        self.progress_bar["value"] = 0
        self.status_var.set(f"Подготовка: найдено ссылок — {len(urls)}")
        self.progress_detail_var.set("")
        self._append_log(f"--- Старт загрузки ({len(urls)} шт.) в {output_dir} ---", "info")

        thread = threading.Thread(
            target=self._download_worker,
            args=(urls, output_dir, quality_key, cookies_browser, cookies_file, premiere_h264),
            daemon=True,
        )
        thread.start()

    def _stop_downloads(self) -> None:
        if not self.is_downloading:
            return
        self.cancel_event.set()
        self.status_var.set("Остановка загрузки...")
        with self.proc_lock:
            if self.active_proc and self.active_proc.poll() is None:
                try:
                    self.active_proc.terminate()
                except OSError:
                    pass

    def _register_proc(self, proc: subprocess.Popen[str] | None) -> None:
        with self.proc_lock:
            self.active_proc = proc

    def _download_worker(
        self,
        urls: list[str],
        output_dir: Path,
        quality_key: str,
        cookies_browser: str,
        cookies_file: str,
        premiere_h264: bool,
    ) -> None:
        total = len(urls)
        ok_count = 0
        fail_count = 0

        for idx, url in enumerate(urls, start=1):
            if self.cancel_event.is_set():
                break

            self.ui_queue.put(("status", (f"Скачивание {idx} из {total}...", "")))
            self.ui_queue.put(("progress", 0.0))
            self.ui_queue.put(("log", (f"[{idx}/{total}] {url}", "info")))

            def on_progress(pct: float, detail: str, current_idx: int = idx) -> None:
                self.ui_queue.put(("progress", pct))
                self.ui_queue.put(
                    ("status", (f"Скачивание {current_idx} из {total}...", detail))
                )

            def on_log(line: str) -> None:
                if line.startswith("[download]") or line.startswith("[Merger]"):
                    return
                if "No CSRF token set by Instagram API" in line:
                    return
                if line.startswith("INFO:"):
                    self.ui_queue.put(("log", ("  " + line[5:].strip(), "info")))
                elif line.startswith("WARNING:"):
                    self.ui_queue.put(("log", ("  " + line, "warning")))

            res = download_url(
                url=url,
                output_dir=output_dir,
                quality_key=quality_key,
                cookies_browser=cookies_browser,
                cookies_file=cookies_file,
                premiere_compatible=premiere_h264,
                on_progress=on_progress,
                on_log=on_log,
                is_cancelled=self.cancel_event.is_set,
                register_process=self._register_proc,
            )

            if res.cancelled:
                self.ui_queue.put(("log", ("  Загрузка остановлена пользователем.", "warning")))
                break
            if res.success:
                ok_count += 1
                filename = Path(res.saved_path).name if res.saved_path else "файл сохранён"
                self.ui_queue.put(("log", (f"  ✓ Готово: {filename}", "success")))
            else:
                fail_count += 1
                self.ui_queue.put(
                    ("log", (f"  ✗ Ошибка: {res.error_message or 'неизвестная ошибка'}", "error"))
                )
                if res.fatal_cookie_error:
                    self.ui_queue.put(
                        (
                            "log",
                            (
                                "  Очередь остановлена, чтобы не повторять ошибку чтения cookies для остальных ссылок.",
                                "warning",
                            ),
                        )
                    )
                    break

        self.ui_queue.put(("done", (ok_count, fail_count, total, self.cancel_event.is_set())))

    def _poll_queue(self) -> None:
        try:
            while True:
                kind, payload = self.ui_queue.get_nowait()
                if kind == "status":
                    title, detail = payload  # type: ignore[misc]
                    self.status_var.set(title)
                    self.progress_detail_var.set(detail)
                elif kind == "progress":
                    self.progress_bar["value"] = float(payload)  # type: ignore[arg-type]
                elif kind == "log":
                    msg, tag = payload  # type: ignore[misc]
                    self._append_log(msg, tag)
                elif kind == "done":
                    ok_count, fail_count, total, cancelled = payload  # type: ignore[misc]
                    self._set_busy(False)
                    if cancelled:
                        self.status_var.set(f"Остановлено (скачано {ok_count} из {total})")
                        self.progress_detail_var.set("")
                    elif fail_count == 0:
                        self.progress_bar["value"] = 100
                        self.status_var.set(f"Готово! Скачано видео: {ok_count} из {total}")
                        self.progress_detail_var.set("Все файлы в выбранной папке")
                        self._append_log(f"--- Завершено успешно ({ok_count}/{total}) ---", "success")
                    else:
                        self.status_var.set(
                            f"Завершено: успешно {ok_count}, с ошибками {fail_count}"
                        )
                        self.progress_detail_var.set("")
                        self._append_log(
                            f"--- Завершено: успешно {ok_count}, ошибок {fail_count} ---",
                            "warning",
                        )
                elif kind == "done_fix":
                    converted_count, fail_count, total, cancelled = payload  # type: ignore[misc]
                    self._set_busy(False)
                    if cancelled:
                        self.status_var.set(f"Проверка остановлена (сконвертировано {converted_count})")
                        self.progress_detail_var.set("")
                    elif fail_count == 0:
                        self.status_var.set(
                            f"Готово! Сконвертировано для Premiere: {converted_count} из {total}"
                        )
                        self.progress_detail_var.set("Все MP4 совместимы с Premiere Pro")
                        self._append_log(
                            f"--- Проверка завершена: сконвертировано {converted_count} из {total} ---",
                            "success",
                        )
                    else:
                        self.status_var.set(
                            f"Проверка завершена: сконвертировано {converted_count}, ошибок {fail_count}"
                        )
                        self.progress_detail_var.set("")
                        self._append_log(
                            f"--- Проверка завершена: сконвертировано {converted_count}, ошибок {fail_count} ---",
                            "warning",
                        )
        except queue.Empty:
            pass
        self.root.after(80, self._poll_queue)

    def _on_close(self) -> None:
        self._persist_settings()
        if self.is_downloading:
            self.cancel_event.set()
            with self.proc_lock:
                if self.active_proc and self.active_proc.poll() is None:
                    try:
                        self.active_proc.terminate()
                    except OSError:
                        pass
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    VideoDownloaderApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
