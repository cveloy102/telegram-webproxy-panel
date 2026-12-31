"""Contract for the PanelTURN static/template assets shipped in the source tarball."""
import re
import struct
import unittest
from pathlib import Path

from PIL import Image

PANEL = Path(__file__).resolve().parents[1] / 'panel'
STATIC = PANEL / 'static'


class PanelturnPackage(unittest.TestCase):
    def test_assets_and_font_licenses_in_installed_tree(self):
        for name in ('templates/protocol.html', 'templates/icon-prompt.txt', 'device_icons.py',
                     'release.pub', 'static/terminal.css', 'static/terminal.js', 'static/presentation.js', 'static/navigation.js', 'static/motion.js',
                     'static/OFL-Inter.txt', 'static/OFL-JetBrainsMono.txt', 'static/devices.js'):
            with self.subTest(name=name):
                self.assertGreater((PANEL / name).stat().st_size, 0)
        css = (STATIC / 'terminal.css').read_text(encoding='utf-8')
        fonts = re.findall(r'url\(["\']?([^)"\']+\.ttf)["\']?\)', css)
        self.assertEqual(len(set(fonts)), 3)
        for name in fonts:
            with self.subTest(name=name):
                data = (STATIC / name).read_bytes()
                self.assertIn(data[:4], (b'\0\1\0\0', b'OTTO', b'ttcf'))
                self.assertGreater(len(data), 1024)

    def test_each_packaged_owner_icon_decodes(self):
        icons = sorted((PANEL / 'device-icons').glob('*.ico'))
        self.assertTrue(icons, 'stock catalogue missing from archive')
        for path in icons:
            with self.subTest(icon=path.name):
                data = path.read_bytes()
                self.assertEqual(data[:4], b'\0\0\1\0')
                self.assertGreater(struct.unpack_from('<H', data, 4)[0], 0)
                with Image.open(path) as image:
                    self.assertEqual(image.format, 'ICO')
                    image.load()
                    self.assertGreater(min(image.size), 0)


if __name__ == '__main__':
    unittest.main()

