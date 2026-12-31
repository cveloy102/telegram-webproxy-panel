"""Regression for the installer fetching official Telegram inputs before maintenance."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import installer


SECRET = b"x" * 128
CONFIG = b"default 2;\n" + b"proxy_for 2 192.0.2.2:443;\n" * 5


class OfficialInputs(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.live = Path(self.temp.name)
        self.old = {"proxy-secret": b"old-secret", "proxy-multi.conf": b"old-config"}
        self.new = {"proxy-secret": SECRET, "proxy-multi.conf": CONFIG}
        for name, value in self.old.items():
            (self.live / name).write_bytes(value)
        self.chown = patch.object(installer.shutil, "chown")
        self.chown.start()
        self.addCleanup(self.chown.stop)

    def retrieved(self, replies):
        calls = []
        def download(url, dest):
            calls.append(url)
            self.assertNotEqual(dest.parent, self.live)
            value = replies[len(calls) - 1]
            if isinstance(value, Exception):
                raise value
            dest.write_bytes(value)
        with patch.object(installer, "download", download):
            try:
                return installer.prepare_telegram_inputs()
            finally:
                self.assertEqual(calls, [u for _, u in installer.TELEGRAM_INPUTS][:len(calls)])

    def test_valid_fresh_pair_is_staged_without_touching_installed_files(self):
        self.assertEqual(self.retrieved([SECRET, CONFIG]), self.new)
        self.assertEqual({n: (self.live/n).read_bytes() for n in self.old}, self.old)

    def test_missing_first_or_second_official_input_does_not_change_live_pair(self):
        for replies in ([OSError("upstream unavailable")], [SECRET, OSError("second unavailable")]):
            with self.subTest(replies=len(replies)), self.assertRaises(OSError):
                self.retrieved(replies)
            self.assertEqual({n: (self.live/n).read_bytes() for n in self.old}, self.old)

    def test_rejects_bad_first_or_second_payload(self):
        for replies in ([SECRET[:-1]], [SECRET, b"x"*127], [SECRET, CONFIG * 9000]):
            with self.subTest(replies=len(replies)), self.assertRaises(RuntimeError):
                self.retrieved(replies)
            self.assertEqual({n: (self.live/n).read_bytes() for n in self.old}, self.old)

    def test_valid_replacement_and_no_extra_files(self):
        installer.install_telegram_inputs(self.new, self.live)
        self.assertEqual({p.name:p.read_bytes() for p in self.live.iterdir()}, self.new)

    def test_second_rename_failure_restores_both_old_or_empty_files(self):
        replace = os.replace
        def fail_second(src, dst):
            if Path(src).name == "proxy-multi.conf":
                raise OSError("replacement failed")
            return replace(src, dst)
        for initial in (self.old, {}):
            if not initial:
                for file in self.live.iterdir():
                    file.unlink()
            with self.subTest(initial=len(initial)), patch.object(os, "replace", fail_second):
                with self.assertRaisesRegex(OSError, "replacement failed"):
                    installer.install_telegram_inputs(self.new, self.live)
            self.assertEqual({p.name:p.read_bytes() for p in self.live.iterdir()}, initial)

    def test_partial_stage_never_changes_installed_pair(self):
        with self.assertRaises(KeyError):
            installer.install_telegram_inputs({"proxy-secret": SECRET}, self.live)
        self.assertEqual({p.name:p.read_bytes() for p in self.live.iterdir()}, self.old)

if __name__ == "__main__":
    unittest.main()
