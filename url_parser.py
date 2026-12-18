"""Utilities for extracting clean video URLs from messy chat logs or text."""

from __future__ import annotations

import re

# Match explicit http/https URLs up to whitespace or common delimiters.
_EXPLICIT_URL_RE = re.compile(
    r"https?://[^\s<>\"'`]+",
    re.IGNORECASE,
)

# Known video/social hosts matched even if the user pasted them without https://
_KNOWN_BARE_HOSTS = (
    r"www\.[a-z0-9-]+(?:\.[a-z0-9-]+)+"
    r"|(?:m\.)?instagram\.com"
    r"|instagr\.am"
    r"|(?:www\.|m\.|music\.)?youtube\.com"
    r"|youtu\.be"
    r"|(?:www\.|vm\.|vt\.|m\.)?tiktok\.com"
    r"|(?:www\.|m\.)?vk\.com"
    r"|vkvideo\.ru"
    r"|(?:www\.)?(?:x|twitter)\.com"
    r"|t\.me"
    r"|(?:www\.|old\.)?reddit\.com"
    r"|(?:www\.)?vimeo\.com"
    r"|(?:www\.|m\.)?facebook\.com"
    r"|fb\.watch"
    r"|(?:www\.|clips\.)?twitch\.tv"
    r"|(?:www\.)?pinterest\.[a-z.]+"
    r"|pin\.it"
    r"|rutube\.ru"
    r"|ok\.ru"
    r"|(?:www\.)?dailymotion\.com"
    r"|(?:www\.)?threads\.(?:net|com)"
)

_BARE_URL_RE = re.compile(
    rf"(?<![\w/.-])(?:{_KNOWN_BARE_HOSTS})/[^\s<>\"'`]*",
    re.IGNORECASE,
)

_SIMPLE_TRAILING_PUNCT = ".,;:!?\"'`}】）"


def _clean_trailing_punctuation(url: str) -> str:
    """Strip trailing wrapper/sentence punctuation while keeping valid URL chars like '='."""
    changed = True
    while changed and url:
        changed = False
        if url[-1] in _SIMPLE_TRAILING_PUNCT:
            url = url[:-1]
            changed = True
        elif url[-1] == ")" and url.count(")") > url.count("("):
            url = url[:-1]
            changed = True
        elif url[-1] == "]" and url.count("]") > url.count("["):
            url = url[:-1]
            changed = True
    return url


def extract_urls(text: str) -> list[str]:
    """Extract unique, cleaned URLs from arbitrary text (chat logs, timestamps, etc.).

    Preserves the order of first appearance and ignores surrounding noise such as
    ``[11.12.2026 18:14] ADMIN:``.
    """
    if not text:
        return []

    matches: list[tuple[int, str]] = []
    occupied_spans: list[tuple[int, int]] = []

    for match in _EXPLICIT_URL_RE.finditer(text):
        cleaned = _clean_trailing_punctuation(match.group(0))
        if cleaned and len(cleaned) > 8:  # longer than "https://"
            matches.append((match.start(), cleaned))
            occupied_spans.append((match.start(), match.end()))

    for match in _BARE_URL_RE.finditer(text):
        start, end = match.span()
        # Skip if already inside an explicit http(s):// match
        if any(s <= start and end <= e for s, e in occupied_spans):
            continue
        cleaned = _clean_trailing_punctuation(match.group(0))
        if cleaned:
            matches.append((start, f"https://{cleaned}"))

    matches.sort(key=lambda item: item[0])

    seen: set[str] = set()
    result: list[str] = []
    for _, url in matches:
        if url not in seen:
            seen.add(url)
            result.append(url)
    return result
