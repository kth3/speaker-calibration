# SPDX-License-Identifier: MPL-2.0
"""Build an optional per-plan WinForms tray app; never change APO or startup."""

import argparse
import hashlib
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import apo
import calibrate

ASSETS = (
    "speaker.png",
    "headset.png",
    "error_outline.png",
    "info.png",
    "power_settings_new.png",
    "LICENSE.txt",
)


def profile(path, plan):
    # restore preview verifies the backup, plan and exact active OR bypassed state.
    apo.update(path, plan, restore=True)
    original = path.with_name(
        "speaker-before-" + plan["config_sha256"] + ".bak"
    ).read_bytes()
    if apo.digest(original) != plan["config_sha256"]:
        raise ValueError("Backup changed")
    block = apo.render(plan).encode("ascii")
    data = bytearray()
    for payload in (apo.disabled(block), block):
        tail = b"\r\n" + payload
        data.extend(hashlib.sha256(original + tail).digest())
        data.extend(struct.pack("<I", len(tail)))
        data.extend(tail)
    return data


def compile_app(data, output, harness=None):
    compiler = (
        Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    )
    output = output.resolve()
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as work:
        temp = Path(work)
        (temp / "profile.bin").write_bytes(data)
        args = [
            compiler,
            "/nologo",
            "/platform:x64",
            "/optimize+",
            "/resource:profile.bin",
            "/out:app.exe",
        ]
        if harness:
            args.extend(["/target:exe", harness.resolve()])
        else:
            args.extend(
                [
                    "/target:winexe",
                    "/win32icon:" + str(HERE / "speaker.ico"),
                    HERE / "ErisEQ.cs",
                ]
            )
            args.extend(f"/resource:{HERE / name},{name}" for name in ASSETS)
        subprocess.run([*args, HERE / "Profile.cs"], cwd=temp, check=True)
        (temp / "app.exe").rename(output)
    print("Built:", output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--out", type=Path, required=True, help="New .exe path")
    args = parser.parse_args()
    if args.out.suffix.lower() != ".exe":
        parser.error("--out must end in .exe")
    compile_app(profile(calibrate.config(), calibrate.load(args.plan)), args.out)
