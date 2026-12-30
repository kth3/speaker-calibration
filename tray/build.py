# SPDX-License-Identifier: MPL-2.0
"""Build an optional per-plan native Rust tray app; never change APO or startup."""

import argparse
import hashlib
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import apo
import calibrate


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


def tool(name):
    path = shutil.which(name)
    if path:
        return Path(path)
    if name == "rc.exe":
        kits = Path(os.environ["ProgramFiles(x86)"]) / "Windows Kits/10/bin"
        options = sorted(kits.glob("*/x64/rc.exe"))
        if options:
            return options[-1]
    local = Path.home() / ".cargo/bin" / name
    if local.exists():
        return local
    raise FileNotFoundError(name)


def compile_app(data, output):
    output = output.resolve()
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as work:
        temp = Path(work)
        (temp / "profile.bin").write_bytes(data)
        for image in (HERE / "native/art").glob("*.png"):
            shutil.copyfile(image, temp / image.name)
        shutil.copyfile(HERE / "speaker.ico", temp / "speaker.ico")
        shutil.copyfile(HERE / "LICENSE.txt", temp / "LICENSE.txt")
        resources = ['1 ICON "speaker.ico"', '100 RCDATA "profile.bin"', '101 RCDATA "LICENSE.txt"']
        for mode in range(3):
            resources.extend([f'{110+mode} RCDATA "icon{mode}.png"',
                              f'{120+mode} RCDATA "card{mode}.png"'])
            resources.extend(f'{130+4*mode+i} RCDATA "menu{mode}-{i}.png"' for i in range(4))
        (temp / "data.rc").write_text("\n".join(resources) + "\n", encoding="ascii")
        subprocess.run([tool("rc.exe"), "/nologo", "data.rc"], check=True, cwd=temp)
        cargo = tool("cargo.exe")
        env = dict(os.environ, ERIS_RES=str(temp / "data.res"))
        env["PATH"] = str(cargo.parent) + os.pathsep + env["PATH"]
        target = HERE / "native/target"
        subprocess.run([cargo, "build", "--release", "--locked", "--target-dir", target],
                       cwd=HERE / "native", env=env, check=True)
        shutil.copyfile(target / "release/eris-eq.exe", temp / "ready.exe")
        (temp / "ready.exe").rename(output)
    print("Built native:", output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--out", type=Path, required=True, help="New .exe path")
    parser.add_argument("--rust", action="store_true", help=argparse.SUPPRESS)  # older Rust commands
    args = parser.parse_args()
    if args.out.suffix.lower() != ".exe":
        parser.error("--out must end in .exe")
    compile_app(profile(calibrate.config(), calibrate.load(args.plan)), args.out)
