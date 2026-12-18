"""Unit tests for noisy chat text URL extraction."""

import unittest

from url_parser import extract_urls


class ExtractUrlsTests(unittest.TestCase):
    def test_extracts_from_chat_log_with_timestamps_and_nicks(self) -> None:
        raw = (
            "[11.12.2026 18:14] ADMIN: https://www.instagram.com/reel/DgxX-1byLdp/?fqnt=MXU5MXF5Z3Fscm5vOA==\n"
            "[11.12.2026 18:15] ADMIN: https://www.instagram.com/reel/DgzEv0go5zv/?lqvp=cjFwdHpxYXJ4M3Fh"
        )
        self.assertEqual(
            extract_urls(raw),
            [
                "https://www.instagram.com/reel/DgxX-1byLdp/?fqnt=MXU5MXF5Z3Fscm5vOA==",
                "https://www.instagram.com/reel/DgzEv0go5zv/?lqvp=cjFwdHpxYXJ4M3Fh",
            ],
        )

    def test_strips_wrapping_punctuation_but_keeps_balanced_parens(self) -> None:
        raw = (
            "Смотри (https://youtu.be/dQw4w9WgXcQ), "
            "и еще [https://www.tiktok.com/@user/video/123456]; "
            "и вики https://en.wikipedia.org/wiki/Video_(format)!"
        )
        self.assertEqual(
            extract_urls(raw),
            [
                "https://youtu.be/dQw4w9WgXcQ",
                "https://www.tiktok.com/@user/video/123456",
                "https://en.wikipedia.org/wiki/Video_(format)",
            ],
        )

    def test_handles_bare_known_hosts_without_matching_dates(self) -> None:
        raw = (
            "[11.12.2026 18:14] User: instagram.com/reel/AbCdEf123/ и youtu.be/xyz987\n"
            "просто время 18.14 и дата 11.12.2026 без ссылки"
        )
        self.assertEqual(
            extract_urls(raw),
            [
                "https://instagram.com/reel/AbCdEf123/",
                "https://youtu.be/xyz987",
            ],
        )

    def test_deduplicates_preserving_order(self) -> None:
        raw = (
            "https://www.instagram.com/reel/AAA/\n"
            "https://www.instagram.com/reel/BBB/\n"
            "[11.12.2026 18:20] ADMIN: https://www.instagram.com/reel/AAA/\n"
        )
        self.assertEqual(
            extract_urls(raw),
            [
                "https://www.instagram.com/reel/AAA/",
                "https://www.instagram.com/reel/BBB/",
            ],
        )

    def test_empty_or_noise_only_returns_empty_list(self) -> None:
        self.assertEqual(extract_urls(""), [])
        self.assertEqual(extract_urls("[11.12.2026 18:14] ADMIN: привет как дела"), [])


if __name__ == "__main__":
    unittest.main()
