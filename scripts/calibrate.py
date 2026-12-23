# SPDX-License-Identifier: MPL-2.0
"""Stereo room calibration CLI. Session data belongs outside the skill."""

import argparse
import csv
import json
import os
import sys
from pathlib import Path

import apo
import numpy as np
import windows_audio
from acoustics import (
    BANDS,
    FS,
    MID,
    analyze,
    excitation,
    gains,
    stats,
    suggest,
    sweep_shape,
)


def config():
    return (
        Path(
            os.environ.get(
                "ProgramW6432", os.environ.get("ProgramFiles", "C:/Program Files")
            )
        )
        / "EqualizerAPO/config/config.txt"
    )


def stamp(path):
    try:
        return path.stat().st_mtime_ns
    except FileNotFoundError:
        return None


def dump(path, obj):
    with path.open("x", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def record(folder, p, delta, meta):
    folder.mkdir(parents=True, exist_ok=False)
    if p is not None:
        np.savez_compressed(folder / "response.npz", power=p, delta=delta)
        lr, m, ref = stats(p)
        idx = (BANDS >= 250) & (BANDS <= 4000)
        meta.update(
            mid_db=ref,
            balance_db=float((lr[idx, 0] - lr[idx, 1]).mean()),
            mid_balance_db=float((lr[MID, 0] - lr[MID, 1]).mean()),
            repeat_max_db=float(delta.max()),
            sweep_normalized=True,
        )
        np.savetxt(
            folder / "bands.csv",
            np.c_[BANDS, lr - ref, m - ref, delta],
            fmt="%.4f",
            delimiter=",",
            header="Hz,L_rel,R_rel,mean_rel,L_repeat_diff,R_repeat_diff",
            comments="",
        )
        if delta.max() > 2:
            print("Warning: inspect unstable bands before correction")
        if np.ptp(meta.get("delay_ms", [0])) > 5:
            print("Warning: sweep timing moved over 5 ms; check for audio dropouts")
    dump(folder / "session.json", meta)
    print(json.dumps(meta, ensure_ascii=False, indent=2))


def read(folder):
    with np.load(folder / "response.npz", allow_pickle=False) as d:
        p, delta, meta = d["power"], d["delta"], load(folder / "session.json")
    # Older sessions lack the sweep correction; the same factor applies afterwards.
    if not meta.get("sweep_normalized"):
        p = p / sweep_shape()
        print(
            "Note: older session; its repeat differences predate the sweep correction"
        )
    return p, delta, meta


def make_plan(folder):
    p, delta, meta = read(folder)
    if np.median(delta[MID]) > 1.5:
        raise ValueError("Unstable measurement: repeat before fitting")
    plan = {
        "endpoint": meta.get("endpoint"),
        "config_sha256": meta.get("config_sha256"),
        "preamp": 0,
        "filters": suggest(p, delta),
    }
    dump(folder / "plan.json", plan)
    print(json.dumps(plan, indent=2))


def predict(p, plan):
    filters, a = apo.validate(plan)
    ratios = gains(filters, a)
    print("Peak incremental gain dB:", round(float(10 * np.log10(ratios.max())), 3))
    return p * ratios


def compare(folder, after, plan, out):
    p, delta, m = read(folder)
    repeats = {"before": delta}
    old = stats(p)
    ref = old[2]
    curves = {"Before": old[1] - ref}
    pre = 0
    if plan:
        spec = load(plan)
        if spec["endpoint"] != m.get("endpoint") or spec["config_sha256"] != m.get(
            "config_sha256"
        ):
            raise ValueError("Plan mismatch")
        pre = spec["preamp"]
        curves["Predicted"] = stats(predict(p, spec))[1] - ref - pre
    if after:
        new, repeats["after"], meta = read(after)
        for key in ["endpoint", "input", "mic_channel", "channels", "shared", "peak"]:
            if m.get(key) != meta.get(key):
                raise ValueError("Changed measurement setting: " + key)
        problems = []
        # Only a comparison of two synthetic sessions has no APO state to verify.
        verify = plan and not (m.get("synthetic") and meta.get("synthetic"))
        if verify and not spec["config_sha256"]:
            problems.append("no APO config was recorded for the baseline")
        elif verify:
            backup = apo.backup_path(config(), spec)
            original = backup.read_bytes() if backup.is_file() else None
            state = apo.status(meta, spec, original)
            if state != "ON":
                problems.append("plan state in --after: " + state)
        levels = [s.get("windows_db") for s in (m, meta)]
        if None in levels:
            if verify:
                problems.append("Windows volume was not recorded")
        elif round(abs(levels[1] - levels[0]), 3) > 0.1:
            problems.append(
                f"Windows volume changed by {levels[1] - levels[0]:+.2f} dB"
            )
        if problems and plan:
            raise ValueError(
                "Cannot verify the plan: "
                + "; ".join(problems)
                + ". Measure again, or compare without --plan"
            )
        for text in problems:
            print("Warning:", text)
        lr, y, r = stats(new)
        curves["Measured"] = y - ref - pre
        print(
            "Mid change including preamp:",
            round(r - ref, 3),
            "dB; L/R change:",
            (lr[MID] - old[0][MID]).mean(0).round(3),
        )
        if plan:
            error = curves["Measured"] - curves["Predicted"]
            print(
                "63-200 Hz mean absolute error:",
                round(float(abs(error[:6]).mean()), 3),
                "dB",
            )
    if len(curves) == 1:
        raise ValueError("Supply --after and/or --plan")
    for name, change in repeats.items():
        if change.max() > 2:
            band = BANDS[change.max(axis=1).argmax()]
            print(f"Warning: {name} repeats differ {change.max():.1f} dB at {band} Hz")
    out.mkdir(parents=True, exist_ok=False)
    with (out / "comparison.csv").open("x", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Hz", *curves] + (["Error"] if plan and after else []))
        for i, h in enumerate(BANDS):
            w.writerow(
                [h, *[round(v[i], 3) for v in curves.values()]]
                + ([round(error[i], 3)] if plan and after else [])
            )
    plot(curves, out / "response.svg")


def plot(curves, path):
    limit = max(6, 3 * np.ceil(max(abs(v).max() for v in curves.values()) / 3))
    x = lambda f: 65 + 870 * np.log(f / 63) / np.log(12500 / 63)
    y = lambda v: 235 - v * 158 / limit
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 990 460" font-family="sans-serif" fill="#193044"><rect width="990" height="460" fill="white"/>',
        '<text x="38" y="32" font-size="21">Room response · 1/3 octave · relative dB (plan preamp removed)</text>',
    ]
    for a in np.linspace(-limit, limit, 7):
        svg.append(
            f'<path d="M60 {y(a)}h880" stroke="#d9e1ea"/><text x="20" y="{y(a) + 5}">{a:g}</text>'
        )
    for h in BANDS[::2]:
        svg.append(f'<text x="{x(h)}" y="423" text-anchor="middle">{h}</text>')
    svg.append('<text x="939" y="423">Hz</text>')
    for j, ((name, v), color) in enumerate(
        zip(curves.items(), ["#67768a", "#c5551b", "#008578"])
    ):
        pts = " ".join(f"{x(f):.1f},{y(a):.1f}" for f, a in zip(BANDS, v))
        svg.append(
            f'<text x="{65 + 240 * j}" y="61" fill="{color}">{name}</text><polyline stroke="{color}" stroke-width="{5 - j}" fill="none" points="{pts}"/>'
        )
    path.write_text("".join(svg) + "</svg>", encoding="utf-8")


def demo(folder):
    from scipy.signal import iirpeak, lfilter

    x = excitation()
    b, a = iirpeak(130, 4, fs=FS)
    mono = x[:, 0] + 0.88 * x[:, 1]
    y = np.pad(mono + 2 * lfilter(b, a, mono), (12000, 0))
    p, delta, quality = analyze(x, y)
    record(folder, p, delta, {"synthetic": True, **quality})
    make_plan(folder)
    compare(folder, None, folder / "plan.json", folder / "preview")


def diagnostics(folders, out):
    sessions = [load(folder / "session.json") for folder in folders]
    first = sessions[0]
    if "mid_db" not in first:
        raise ValueError("Start with an active reference")
    rows = []
    for folder, m in zip(folders, sessions):
        active = "mid_db" in m
        keys = ["input", "mic_channel", "channels", "shared"]
        if active:
            keys += ["endpoint", "peak", "config_sha256"]
        if any(first.get(k) != m.get(k) for k in keys):
            raise ValueError("Mismatched sessions: " + str(folder))
        diff = m["mid_db"] - first["mid_db"] if active else None
        if diff is not None and abs(diff) > 0.3 and "noise" in m:
            print("Level mismatch:", folder, "adjust test dB by", round(-diff, 2))
        rows.append(
            [
                folder.name,
                m.get("windows_percent"),
                diff,
                m.get("balance_db"),
                m.get("mid_balance_db"),
                *m.get("noise", {}).get("2000-12000", [None] * 3),
            ]
        )
    header = [
        "Run",
        "Win_percent",
        "Mid_change_dB",
        "L_minus_R_dB",
        "Mid_L_minus_R_dB",
        "Hiss_p10",
        "Hiss_median",
        "Hiss_p90",
    ]
    with out.open("x", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file)
        writer.writerow(header)
        print(*header)
        for row in rows:
            rounded = [round(v, 3) if isinstance(v, float) else v for v in row]
            print(*rounded)
            writer.writerow(rounded)


def main():
    # Device names may not fit the console code page, e.g. cp949.
    sys.stdout.reconfigure(errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    subs.add_parser("devices")
    group = subs.add_parser("diagnostics")
    group.add_argument("folders", nargs="+", type=Path)
    group.add_argument("--out", type=Path, required=True)
    for cmd in ["measure", "ambient", "plan", "compare", "demo"]:
        sub = subs.add_parser(cmd)
        sub.add_argument("folder", type=Path)
        if cmd in ("measure", "ambient"):
            sub.add_argument("--mic", required=True)
            sub.add_argument("--channels", type=int, choices=[1, 2], default=1)
            sub.add_argument("--mic-channel", type=int, choices=[1, 2], default=1)
            sub.add_argument("--shared", action="store_true")
        if cmd == "measure":
            sub.add_argument("--speaker", required=True)
            sub.add_argument("--offset", type=float, default=0)
            sub.add_argument("--peak", type=float, default=-30)
            sub.add_argument("--hiss", action="store_true")
            sub.add_argument("--play", action="store_true", required=True)
        if cmd == "compare":
            sub.add_argument("--after", type=Path)
            sub.add_argument("--plan", type=Path)
            sub.add_argument("--out", type=Path, required=True)
    for cmd in ["apply", "restore"]:
        sub = subs.add_parser(cmd)
        sub.add_argument("plan", type=Path)
        sub.add_argument("--commit", action="store_true")
    args = parser.parse_args()
    if args.action == "diagnostics":
        return diagnostics(args.folders, args.out)
    if args.action == "devices":
        return windows_audio.inventory()
    if args.action in ("measure", "ambient"):
        if args.folder.exists():
            raise FileExistsError(args.folder)
        path = config()
        begin = stamp(path)
        state = apo.state(path.read_bytes() if path.is_file() else None)

        def watch():
            # Every toggle rewrites the file, so OFF and back ON is noticed too.
            if stamp(path) != begin:
                raise RuntimeError("APO config changed during measurement")

        p, delta, m = windows_audio.capture(args, watch)
        watch()
        record(args.folder, p, delta, dict(m, **state))
    elif args.action == "demo":
        demo(args.folder)
    elif args.action == "plan":
        make_plan(args.folder)
    elif args.action == "compare":
        compare(args.folder, args.after, args.plan, args.out)
    else:
        spec = load(args.plan)
        restore = args.action == "restore"
        if (
            not restore
            and spec["endpoint"] != windows_audio.devices()[1].id.split(".")[-1]
        ):
            raise ValueError("Default endpoint changed")
        apo.update(config(), spec, args.commit, restore)


if __name__ == "__main__":
    main()
