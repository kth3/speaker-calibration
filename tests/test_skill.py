# SPDX-License-Identifier: MPL-2.0
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import BytesIO, StringIO, TextIOWrapper
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import acoustics as dsp
import apo
import calibrate as cli
import windows_audio as win


class Volume:
    level = -20
    mute = False

    def GetMute(self):
        return self.mute

    def GetMasterVolumeLevel(self):
        return self.level

    def GetMasterVolumeLevelScalar(self):
        return 0.3

    def SetMasterVolumeLevel(self, v, _):
        self.level = v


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
        cli.record(self.root / "after", corrected, e, {"synthetic": True})
        cli.compare(
            folder, self.root / "after", folder / "plan.json", self.root / "result"
        )
        errors = np.loadtxt(
            self.root / "result/comparison.csv", skiprows=1, delimiter=","
        )[:, -1]
        self.assertLess(max(abs(errors)), 0.001)
        self.assertTrue((folder / "preview/response.svg").is_file())

    def test_flat_path_reads_flat(self):
        x = dsp.excitation()
        y = np.pad(x.sum(axis=1), (12000, 0))
        p, e, _ = dsp.analyze(x, y)
        lr, _, ref = dsp.stats(p)
        self.assertLess(abs(lr - ref).max(), 0.05)
        # Sessions saved before the correction receive it when they are read.
        cli.record(self.root / "old", p * dsp.sweep_shape(), e, {})
        meta = cli.load(self.root / "old/session.json")
        del meta["sweep_normalized"]
        (self.root / "old/session.json").unlink()
        cli.dump(self.root / "old/session.json", meta)
        np.testing.assert_allclose(cli.read(self.root / "old")[0], p)

    def test_suggest_only_peaks(self):
        stable = np.zeros((len(dsp.BANDS), 2))
        octave = np.log2(np.maximum(dsp.F, 1))

        def fit(curve):
            return dsp.suggest(
                np.repeat(10 ** (curve[:, None] / 10), 2, axis=1), stable
            )

        self.assertEqual(fit(8 / (1 + (dsp.F / 280) ** 6)), [])
        self.assertEqual(fit(np.clip(6 * (np.log2(200) - octave), 0, 12)), [])
        # A plateau above a 63 Hz roll-off is not a peak either.
        plateau = np.where(dsp.F < 260, 6.0, 0) - np.where(dsp.F < 71, 16, 0)
        self.assertEqual(fit(plateau), [])
        for hz in (74, 90, 130, 158, 270):
            left, right = fit(9 * np.exp(-(((octave - np.log2(hz)) / 0.15) ** 2)))
            self.assertEqual((left[0], right[0]), ("L", "R"))
            self.assertLess(abs(left[1] - hz), 3)
        for hz, wide in [(130, 0.5), (125, 0.3)]:  # One wide filter, not a comb.
            curve = 9 * np.exp(-(((octave - np.log2(hz)) / wide) ** 2))
            left, _ = fit(curve)
            self.assertLess(abs(left[1] - hz), 6)
            self.assertLessEqual(left[3], 4)
        f = dsp.F

        def box(low, high, gain):
            return np.where((f >= low) & (f < high), gain, 0.0)

        # Dips do not make peaks of the level shelf between them.
        self.assertEqual(fit(box(0, 350, 7) - box(90, 112, 10) - box(180, 223, 10)), [])
        self.assertEqual(fit(box(0, 350, 7) - box(120, 140, 12)), [])
        # A flat top is cut in its middle, not at its first bin.
        for curve in (box(112, 141, 7), box(112, 141, 7) + box(134, 137, 1)):
            self.assertLess(abs(fit(curve)[0][1] - 125), 5)
        # Both peaks are found although a deep dip lies beside the first one.
        two = 9 * np.exp(-(((octave - np.log2(130)) / 0.12) ** 2))
        two += 7 * np.exp(-(((octave - np.log2(200)) / 0.12) ** 2)) - box(95, 105, 15)
        self.assertEqual(len(fit(two)), 4)
        # Unstable repeats around the peak block the draft.
        shaky = stable.copy()
        shaky[dsp.BANDS == 125] = 3
        p = np.repeat(10 ** (two[:, None] / 10), 2, axis=1)
        self.assertTrue(all(c > 160 for _, c, _, _ in dsp.suggest(p, shaky)))

    def test_suggest_skips_unstable_peaks_only(self):
        octave = np.log2(np.maximum(dsp.F, 1))

        def fit(*peaks):
            # Each peak: Hz and its height in the first and second repeat.
            first, second = (
                10
                ** (
                    sum(
                        q[i] * np.exp(-(((octave - np.log2(q[0])) / 0.095) ** 2))
                        for q in peaks
                    )
                    / 10
                )
                for i in (1, 2)
            )
            change = abs(dsp.db(dsp.band_power(first) / dsp.band_power(second)))
            power, delta = (first + second) / 2, change
            return dsp.suggest(
                np.tile(power[:, None], (1, 2)), np.tile(delta[:, None], (1, 2))
            )

        # Interpolated repeat differences once let a filter slide to a stable edge.
        for hz in (113, 125, 135, 139, 142, 160):
            for second in (13, 14, 15):
                with self.subTest(hz=hz, second=second):
                    self.assertEqual(fit((hz, 10, second)), [])
        for unstable, stable in (((135, 10, 13), 200), ((200, 7, 10), 135)):
            found = fit(unstable, (stable, 8, 8))
            self.assertEqual([f[0] for f in found], ["L", "R"])
            self.assertLess(abs(found[0][1] - stable), 5)

    def test_real_session_without_config_is_not_verified(self):
        p = np.ones((len(dsp.F), 2))
        e = np.zeros((len(dsp.BANDS), 2))
        meta = {"endpoint": self.plan["endpoint"], "windows_db": -20}
        raw, plan = self.root / "raw", self.root / "raw/plan.json"
        cli.record(raw, p, e, meta | apo.state(None))
        cli.make_plan(raw)
        cli.record(self.root / "demo", p, e, meta | {"synthetic": True})
        for before, after in [("raw", "raw"), ("demo", "raw"), ("raw", "demo")]:
            pair = self.root / before, self.root / after
            with self.assertRaisesRegex(ValueError, "no APO config"):
                cli.compare(*pair, plan, self.root / "x")
        self.assertFalse((self.root / "x").exists())
        cli.compare(raw, None, plan, self.root / "prediction")
        cli.compare(raw, raw, None, self.root / "plain")

    def test_compare_needs_active_plan_and_same_volume(self):
        p = np.ones((len(dsp.F), 2))
        delta = np.zeros((len(dsp.BANDS), 2))
        block = apo.render(self.plan).encode()
        off = self.orig + b"\r\n" + apo.disabled(block)
        on = self.orig + b"\r\n" + block
        cli.dump(self.root / "plan.json", self.plan)

        def session(name, raw, volume=-20):
            meta = {"endpoint": self.plan["endpoint"], "windows_db": volume}
            cli.record(self.root / name, p, delta, dict(meta, **apo.state(raw)))
            return self.root / name

        before = session("before", self.orig)
        plan = self.root / "plan.json"
        for name, raw, reason in [
            ("unapplied", self.orig, "not applied"),
            ("off", off, "OFF"),
            ("edited", b"# new\r\n" + on, "other settings changed"),
            ("tuned", on.replace(b"Q 6", b"Q 5"), "different managed block"),
            ("removed", None, "no APO config"),
        ]:
            with self.subTest(name), self.assertRaisesRegex(ValueError, reason):
                cli.compare(before, session(name, raw), plan, self.root / "x")
        louder = session("louder", on, -17)
        with self.assertRaisesRegex(ValueError, r"volume changed by \+3\.00 dB"):
            cli.compare(before, louder, plan, self.root / "x")
        with self.assertRaisesRegex(ValueError, "volume was not recorded"):
            cli.compare(before, session("silent", on, None), plan, self.root / "x")
        self.assertFalse((self.root / "x").exists())
        # Without --plan the same sessions stay comparable.
        cli.compare(before, louder, None, self.root / "no_plan")
        cli.compare(before, session("edge", on, -20.1), plan, self.root / "verified")

    def test_older_session_needs_backup_to_verify(self):
        block = apo.render(self.plan).encode()
        on = {"config_sha256": apo.digest(self.orig + b"\r\n" + block)}
        off = apo.digest(self.orig + b"\r\n" + apo.disabled(block))
        for session, original, expected in [
            (on, self.orig, "ON"),
            ({"config_sha256": off}, self.orig, "OFF"),
            ({"config_sha256": self.plan["config_sha256"]}, None, "not applied"),
            ({"config_sha256": "f" * 64}, self.orig, "other settings changed"),
            (on, None, "unknown"),
            (on, b"wrong backup", "unknown"),
            ({}, self.orig, "unknown"),
        ]:
            with self.subTest(expected):
                self.assertIn(expected, apo.status(session, self.plan, original))

        p = np.ones((len(dsp.F), 2))
        delta = np.full((len(dsp.BANDS), 2), 5.0)
        meta = {"endpoint": self.plan["endpoint"], "windows_db": -20}
        old = {"config_sha256": self.plan["config_sha256"]}
        cli.record(self.root / "before", p, delta, meta | old)
        cli.record(self.root / "after", p, delta, meta | on)
        cli.dump(self.root / "plan.json", self.plan)
        run = [self.root / n for n in ("before", "after", "plan.json")]
        with patch.object(cli, "config", return_value=self.path):
            with self.assertRaisesRegex(ValueError, "unknown"):
                cli.compare(*run, self.root / "x")
            apo.backup_path(self.path, self.plan).write_bytes(self.orig)
            text = StringIO()
            with redirect_stdout(text):
                cli.compare(*run, self.root / "verified")
        self.assertIn("Warning: after repeats differ 5.0 dB", text.getvalue())

    def test_config_toggle_during_measurement(self):
        argv = ["x", "measure", str(self.root / "m"), "--mic", "1", "--speaker", "2"]

        def toggle_twice(args, watch):
            watch()
            self.path.write_bytes(self.orig)  # OFF and ON again: identical bytes.
            os.utime(self.path, ns=(1, 1))
            watch()

        with (
            patch.object(sys, "argv", [*argv, "--play"]),
            patch.object(sys, "stdout", TextIOWrapper(BytesIO())),
            patch.object(cli, "config", return_value=self.path),
            patch.object(win, "capture", toggle_twice),
            self.assertRaisesRegex(RuntimeError, "config changed"),
        ):
            cli.main()
        self.assertFalse((self.root / "m").exists())

    def test_late_sweep_is_not_called_weak(self):
        x = dsp.excitation()
        mono = x.sum(axis=1)
        _, _, quality = dsp.analyze(x, np.pad(mono, (14400, 0)))
        self.assertEqual(quality["delay_ms"], [300.0] * 4)
        with self.assertRaisesRegex(ValueError, r"arrives 0\.95 s late"):
            dsp.analyze(x, np.pad(mono, (45600, 0)))

    def test_failed_replace_leaves_no_temporary_file(self):
        with (
            patch("os.replace", side_effect=PermissionError),
            self.assertRaises(PermissionError),
        ):
            apo.replace(self.path, self.orig, b"new")
        with self.assertRaises(RuntimeError):
            apo.replace(self.path, b"stale", b"new")
        self.assertEqual(list(self.root.iterdir()), [self.path])
        self.assertEqual(self.path.read_bytes(), self.orig)
        # The original error survives a failed cleanup.
        with (
            patch("os.replace", side_effect=PermissionError("in use")),
            patch.object(Path, "unlink", side_effect=OSError("cleanup")),
            self.assertRaisesRegex(PermissionError, "in use"),
        ):
            apo.replace(self.path, self.orig, b"new")

        # If the config itself vanished, the new file is kept as the only copy.
        def vanish(*_):
            self.path.unlink()
            raise PermissionError

        for leftover in self.root.glob("tmp*"):
            leftover.unlink()
        with patch("os.replace", vanish), self.assertRaises(PermissionError):
            apo.replace(self.path, self.orig, b"new")
        self.assertEqual([f.read_bytes() for f in self.root.iterdir()], [b"new"])

    def test_device_name_outside_code_page(self):
        raw = BytesIO()
        with (
            patch.object(sys, "argv", ["calibrate.py", "devices"]),
            patch.object(sys, "stdout", TextIOWrapper(raw, encoding="cp949")),
            patch.object(win, "inventory", lambda: print("스피커 \u00b5", flush=True)),
        ):
            cli.main()
            self.assertEqual(raw.getvalue().decode("cp949").strip(), "스피커 \\xb5")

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
        from unittest.mock import MagicMock

        rows = {
            "in": (8, {"name": "virtual mic"}),
            "out": (2, {"name": "virtual speaker", "max_output_channels": 2}),
        }
        endpoint = SimpleNamespace(
            FriendlyName="virtual speaker",
            id="mock." + self.plan["endpoint"],
            EndpointVolume=Volume(),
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
        stream = MagicMock()

        def hear(mono, status=None):
            fake.InputStream.call_args.kwargs["callback"](
                (mono[:, None] * 32768).astype("int16"), len(mono), None, status
            )

        played = []

        def open_output():
            hear(np.zeros(43200), "overflow")  # 0.9 s and a glitch before playback.
            played.clear()
            return stream

        def write(stereo):
            played.append(stereo)
            if sum(map(len, played)) == 43 * dsp.FS:
                x = np.concatenate(played)
                mono = np.pad(x[:, 0] + x[:, 1] * 0.9, (14400, 0))
                hear(mono + np.random.default_rng(3).normal(0, 0.00008, len(mono)))
            return False

        stream.write.side_effect = write
        fake.OutputStream.return_value.__enter__.side_effect = open_output
        with (
            patch.dict(sys.modules, {"sounddevice": fake}),
            patch.object(win, "devices", return_value=(rows, endpoint)),
            patch("time.sleep"),
        ):
            p, delta, meta = win.capture(args)
            for change in ({"level": -19.5}, {"mute": True}):
                moved = Volume()
                endpoint.EndpointVolume = moved

                def touch(stereo, change=change, moved=moved):
                    vars(moved).update(change)

                stream.write.side_effect = touch
                with self.assertRaisesRegex(RuntimeError, "volume changed"):
                    win.capture(args)
        fake.WasapiSettings.assert_called_with(exclusive=True)
        self.assertNotIn("extra_settings", fake.OutputStream.call_args.kwargs)
        self.assertIn("2000-12000", meta["noise"])
        self.assertEqual(meta["delay_ms"], [300.0] * 4)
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
