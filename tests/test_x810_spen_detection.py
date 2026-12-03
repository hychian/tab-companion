# SPDX-License-Identifier: MIT
"""The X810 hardware service must recognise the SM-X810 WEZ01 S Pen."""
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DAEMONS = (
    ROOT / "ports/fedora-x810/usr/libexec/tab-companion-hardware",
    ROOT / "ports/fedora-x810/packaging/tab-companion-x810/usr/libexec/tab-companion-hardware",
)


class X810SPenDetectionTests(unittest.TestCase):
    def test_both_stages_accept_x910_and_x810_pen_names(self):
        for daemon in DAEMONS:
            source = daemon.read_text(encoding="utf-8")
            self.assertIn('PEN_NAMES = ("Wacom EMR Digitizer", "Wacom WEZ01 S Pen")', source, daemon)
            self.assertIn('read_text(Path(path) / "device/name") in PEN_NAMES', source, daemon)
            self.assertNotIn("== PEN_NAME", source, daemon)
        self.assertEqual(DAEMONS[0].read_bytes(), DAEMONS[1].read_bytes())

    def test_finds_x810_pen_event_and_dock_attribute(self):
        source = DAEMONS[0].read_text(encoding="utf-8")
        # Exercise the two lookups without importing GTK/D-Bus dependencies.
        start = source.index("    @staticmethod\n    def _find_wacom():")
        end = source.index("    def _apply_pen_options(self):")
        pen_start = source.index("    @staticmethod\n    def _find_pen_event():")
        pen_end = source.index("    def _ensure_keyboard_reader(self):")
        namespace = {}
        code = ("from glob import glob\nfrom pathlib import Path\n"
                "def read_text(path):\n"
                "    try:\n        return Path(path).read_text().strip()\n"
                "    except OSError:\n        return ''\n"
                'PEN_NAMES = ("Wacom EMR Digitizer", "Wacom WEZ01 S Pen")\n'
                "class D:\n" + source[start:end] + source[pen_start:pen_end])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            i2c = root / "sys/bus/i2c/devices/3-0056"
            i2c.mkdir(parents=True)
            (i2c / "pen_docked").write_text("1\n")
            event = root / "sys/class/input/event7/device"
            event.mkdir(parents=True)
            (event / "name").write_text("Wacom WEZ01 S Pen\n")
            code = code.replace('"/sys/', f'"{root}/sys/')
            exec(compile(code, "daemon-extract", "exec"), namespace)
            daemon = namespace["D"]
            self.assertEqual(daemon._find_wacom(), i2c)
            self.assertEqual(daemon._find_pen_event(), "/dev/input/event7")

    def test_pen_page_does_not_call_an_undetected_pen_not_inserted(self):
        for window in (ROOT / "src/tab_companion/window.py",
                       ROOT / "ports/fedora-x810/usr/lib/tab-companion/tab_companion/window.py"):
            source = window.read_text(encoding="utf-8")
            self.assertIn('"unavailable": _("Hardware service unavailable"),', source, window)
            self.assertNotIn('_("Inserted") if state.pen_state == "docked" else _("Not inserted")', source)


if __name__ == "__main__":
    unittest.main()
