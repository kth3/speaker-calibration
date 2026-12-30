# SPDX-License-Identifier: MPL-2.0
"""Integration test: simulated APO directory, no system writes or hotkey registration."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tray"))
import build
from build import apo


class TrayTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="EQ test ")
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.path = self.folder / "config.txt"
        self.original = "# 기존 설정\nPreamp: -1 dB\r\n# tail".encode()
        self.path.write_bytes(self.original)
        self.plan = {
            "endpoint": "{00000000-0000-0000-0000-000000000001}",
            "config_sha256": apo.digest(self.original),
            "preamp": -2,
            "filters": [["L", 132, -3, 4]],
        }
        apo.update(self.path, self.plan, commit=True)
        self.on = self.path.read_bytes()
        self.off = (
            self.original + b"\r\n" + apo.disabled(apo.render(self.plan).encode())
        )

    def test_bypass_restore(self):
        data = build.profile(self.path, self.plan)
        self.assertNotIn(self.original, data)
        self.assertEqual(self.path.read_bytes(), self.on)
        self.path.write_bytes(self.off)
        self.assertEqual(data, build.profile(self.path, self.plan))
        apo.update(self.path, self.plan, restore=True, commit=True)
        self.assertEqual(self.path.read_bytes(), self.original)
        self.path.write_bytes(self.off + b"# manual")
        with self.assertRaises(ValueError):
            build.profile(self.path, self.plan)
        with self.assertRaises(ValueError):
            apo.update(self.path, self.plan, restore=True, commit=True)

    @unittest.skipUnless(os.name == "nt", "Windows Rust MSVC and SDK")
    def test_compiled_app(self):
        data = build.profile(self.path, self.plan)
        app = self.folder / "ErisEQ.exe"
        build.compile_app(data, app)
        subprocess.run([app, "--preview"], check=True, timeout=15)
        self.assertTrue(
            (self.folder / "preview.png").read_bytes().startswith(b"\x89PNG")
        )
        with self.assertRaises(FileExistsError):
            build.compile_app(data, app)
        for name, payload in (("on", self.on), ("off", self.off), ("profile", data)):
            (self.folder / (name + ".bin")).write_bytes(payload)
        cargo = build.tool("cargo.exe")
        env = dict(os.environ, ERIS_FIXTURE=str(self.folder))
        env["PATH"] = str(cargo.parent) + os.pathsep + env["PATH"]
        subprocess.run(
            [cargo, "test", "--locked", "--", "--include-ignored"],
            cwd=build.HERE / "native", env=env, check=True, timeout=180,
        )
        self.assertEqual(self.path.read_bytes(), self.on)
