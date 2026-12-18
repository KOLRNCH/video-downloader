"""Unit tests for downloader error classification and helper functions."""

import unittest
from pathlib import Path
from unittest.mock import patch

from downloader import (
    BROWSER_OPTIONS,
    _classify_error,
    _is_cookie_db_error,
    ensure_premiere_compatible,
)


class DownloaderTests(unittest.TestCase):
    def test_instagram_audience_restriction_gets_cookies_hint(self) -> None:
        err = (
            "ERROR: [Instagram] DgggA_oqVLb: This content isn't available to everyone: "
            "It can't be seen by certain audiences."
        )
        msg = _classify_error(err)
        self.assertIn("cookies.txt", msg)

    def test_windows_cookie_lock_gets_specific_hint(self) -> None:
        err = "ERROR: Could not copy Chrome cookie database."
        msg = _classify_error(err)
        self.assertIn("Chrome/Edge", msg)
        self.assertIn("cookies.txt", msg)
        self.assertTrue(_is_cookie_db_error(err))

    def test_file_cookie_option_exists(self) -> None:
        self.assertIn("file", BROWSER_OPTIONS)

    def test_h264_aac_skips_transcoding(self) -> None:
        fake_path = Path(__file__)
        with patch("downloader.probe_codecs", return_value=("h264", "aac")):
            converted, msg = ensure_premiere_compatible(fake_path)
        self.assertFalse(converted)
        self.assertIn("h264", msg)


if __name__ == "__main__":
    unittest.main()
