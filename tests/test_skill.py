# SPDX-License-Identifier: MPL-2.0
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import acoustics as dsp
import apo
import calibrate as cli
import windows_audio as win


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "config.txt"
        self.orig = b"# original\r\nPreamp: -1 dB\r\n"
        self.path.write_bytes(self.orig)
        self.plan = {
            "endpoint": "{00000000-0000-0000-0000-000000000001}",
            "config_sha256": apo.digest(self.orig),
            "preamp": -2,
            "filters": [["ALL", 90, 2, 2.5], ["L", 127, -2, 6]],
        }
        ctx = redirect_stdout(StringIO())
        ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)

    def test_sweep_demo(self):
        folder = self.root / "demo"
        cli.demo(folder)
        p, e, m = cli.read(folder)
        self.assertAlmostEqual(m["balance_db"], -20 * np.log10(0.88), places=2)
        plan = cli.load(folder / "plan.json")
        self.assertTrue(any(abs(h - 130) < 4 for _, h, _, _ in plan["filters"]))
        corrected = cli.predict(p, plan)
        self.assertLess(dsp.stats(corrected)[1][3], dsp.stats(p)[1][3] - 2)
        cli.record(self.root / "after", corrected, e, {})
        cli.compare(
            folder, self.root / "after", folder / "plan.json", self.root / "result"
        )
        errors = np.loadtxt(
            self.root / "result/comparison.csv", skiprows=1, delimiter=","
        )[:, -1]
        self.assertLess(max(abs(errors)), 0.001)
        self.assertTrue((folder / "preview/response.svg").is_file())

    def test_stereo_power_and_headroom(self):
        ratio = dsp.gains([["L", 130, -6, 5]])
        self.assertAlmostEqual(dsp.db(ratio[130, 0]), -6)
        self.assertEqual(ratio[130, 1], 1)
        with self.assertRaises(ValueError):
            apo.render(dict(self.plan, preamp=0))
        with self.assertRaises(ValueError):
            apo.render(dict(self.plan, endpoint="ALL\nInclude: bad"))
        with self.assertRaises(ValueError):
            apo.render(dict(self.plan, filters=[["L", 100, 30, 1]]))

    def test_missing_clipped_and_unstable(self):
        x = dsp.excitation()
        for y in [np.zeros(len(x)), np.ones(len(x))]:
            with self.assertRaises(ValueError):
                dsp.analyze(x, y)
        p = np.ones((len(dsp.F), 2))
        p[115:135] *= 100
        self.assertEqual(dsp.suggest(p, np.ones((len(dsp.BANDS), 2)) * 3), [])

    def test_preview_apply_restore(self):
        apo.update(self.path, self.plan)
        self.assertEqual(self.path.read_bytes(), self.orig)
        self.assertFalse(list(self.root.glob("*.bak")))
        apo.update(self.path, self.plan, True)
        self.assertIn(
            b"Device: {00000000-0000-0000-0000-000000000001}", self.path.read_bytes()
        )
        self.assertTrue(self.path.read_bytes().startswith(self.orig))
        with self.assertRaises(ValueError):
            apo.update(self.path, self.plan, True)
        apo.update(self.path, self.plan, True, True)
        self.assertEqual(self.path.read_bytes(), self.orig)

    def test_preserve_external_edits(self):
        apo.update(self.path, self.plan, True)
        self.path.write_bytes(b"# external edit")
        for restore in [False, True]:
            with self.assertRaises(ValueError):
                apo.update(self.path, self.plan, True, restore)
        self.assertEqual(self.path.read_bytes(), b"# external edit")

    def test_noise(self):
        x = np.random.default_rng(4).normal(0, 1e-4, 11 * dsp.FS)
        med = lambda v: dsp.noise(v)["2000-12000"][1]
        self.assertAlmostEqual(med(x * 2) - med(x), 6.02, places=2)
        with self.assertRaises(ValueError):
            med(x * 0)

    def test_volume_on_error(self):
        class Volume:
            level = -20

            def GetMute(self):
                return False

            def GetMasterVolumeLevel(self):
                return self.level

            def GetMasterVolumeLevelScalar(self):
                return 0.3

            def SetMasterVolumeLevel(self, v, _):
                self.level = v

        v = Volume()
        with self.assertRaises(RuntimeError), win.compensated(v, 4):
            self.assertEqual(v.level, -16)
            raise RuntimeError("simulated interruption")
        self.assertEqual(v.level, -20)

    def test_reject_wrong_output_before_play(self):
        args = SimpleNamespace(
            mic="mic",
            speaker="wrong",
            action="measure",
            channels=1,
            shared=False,
            mic_channel=1,
        )
        rows = {"mic": (2, {"name": "mic"}), "wrong": (1, {"name": "wrong"})}
        with (
            patch.object(
                win,
                "devices",
                return_value=(rows, SimpleNamespace(FriendlyName="correct")),
            ),
            patch("sounddevice.check_input_settings"),
            patch("sounddevice.WasapiSettings"),
            patch("sounddevice.OutputStream") as output,
        ):
            with self.assertRaises(ValueError):
                win.capture(args)
            output.assert_not_called()

    def test_virtual_capture_and_diagnostics(self):
        from contextlib import nullcontext
        from unittest.mock import MagicMock

        rows = {
            "in": (8, {"name": "virtual mic"}),
            "out": (2, {"name": "virtual speaker", "max_output_channels": 2}),
        }
        endpoint = SimpleNamespace(
            FriendlyName="virtual speaker",
            id="mock." + self.plan["endpoint"],
            EndpointVolume=object(),
        )
        args = SimpleNamespace(
            mic="in",
            speaker="out",
            action="measure",
            channels=1,
            shared=False,
            mic_channel=1,
            peak=-30,
            hiss=True,
            offset=0,
        )
        fake = MagicMock()

        def write(stereo):
            mono = stereo[:, 0] + stereo[:, 1] * 0.9
            mono += np.random.default_rng(3).normal(0, 0.00008, len(mono))
            fake.InputStream.call_args.kwargs["callback"](
                (mono[:, None] * 32768).astype("int16"), len(mono), None, None
            )
            return False

        fake.OutputStream.return_value.__enter__.return_value.write.side_effect = write
        with (
            patch.dict(sys.modules, {"sounddevice": fake}),
            patch.object(win, "devices", return_value=(rows, endpoint)),
            patch.object(win, "compensated", return_value=nullcontext({})),
        ):
            p, delta, meta = win.capture(args)
        fake.WasapiSettings.assert_called_once_with(exclusive=True)
        self.assertNotIn("extra_settings", fake.OutputStream.call_args.kwargs)
        self.assertIn("2000-12000", meta["noise"])
        cli.record(self.root / "active", p, delta, meta)
        cli.record(self.root / "off", None, None, meta)
        cli.diagnostics(
            [self.root / "active", self.root / "off"], self.root / "summary.csv"
        )
        self.assertIn(
            "off,", (self.root / "summary.csv").read_text(encoding="utf-8-sig")
        )
        self.assertAlmostEqual(meta["balance_db"], 0.915, delta=0.1)


if __name__ == "__main__":
    unittest.main()
