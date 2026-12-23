# SPDX-License-Identifier: MPL-2.0
"""Append one endpoint-scoped block, or restore the exact prior bytes."""

import hashlib
import math
import os
import tempfile
import uuid
from contextlib import suppress

MARK = "# BEGIN speaker-calibration"


def digest(b):
    return hashlib.sha256(b).hexdigest()


def state(raw):
    """Hash the config, the part before the managed block, and the block itself."""
    if raw is None:
        return dict.fromkeys(["config_sha256", "base_sha256", "block_sha256"])
    base, found, rest = raw.partition(b"\r\n" + MARK.encode())
    return {
        "config_sha256": digest(raw),
        "base_sha256": digest(base),
        "block_sha256": digest(MARK.encode() + rest) if found else None,
    }


def status(session, plan, original=None):
    """The plan's state while a session was measured; only "ON" is verified.

    Sessions without block hashes need the original config to rebuild both states.
    """
    block = render(plan).encode("ascii")
    expected = plan["config_sha256"]
    seen = session.get("config_sha256")
    if "block_sha256" in session:
        if session["base_sha256"] is None:
            return "no APO config"
        if session["base_sha256"] != expected:
            return "other settings changed"
        known = {
            digest(block): "ON",
            digest(disabled(block)): "OFF",
            None: "not applied",
        }
        return known.get(session["block_sha256"], "different managed block")
    if seen == expected:
        return "not applied"
    if not seen or original is None or digest(original) != expected:
        return "unknown (older session without a matching backup)"
    known = {
        digest(original + b"\r\n" + tail): name
        for tail, name in [(block, "ON"), (disabled(block), "OFF")]
    }
    return known.get(seen, "other settings changed")


def validate(plan):
    a = plan["preamp"]
    filters = plan["filters"]
    if not math.isfinite(a) or not -24 <= a <= 0 or len(filters) > 24:
        raise ValueError("Invalid preamp or filter count")
    for ch, f, g, q in filters:
        if ch not in ("ALL", "L", "R") or not (
            30 <= f <= 18000 and -20 <= g <= 4 and 0.25 <= q <= 15
        ):
            raise ValueError("Expected [ALL/L/R, Hz 30..18000, gain -20..4, Q .25..15]")
    return filters, a


def render(plan):
    from acoustics import gains

    filters, a = validate(plan)
    if gains(filters, a).max() > 1.000001:
        raise ValueError("Insufficient headroom: reduce preamp")
    guid = "{" + str(uuid.UUID(plan["endpoint"])) + "}"
    lines = [MARK, "Device: " + guid, "Channel: ALL", f"Preamp: {a:.8g} dB"]
    for ch, f, g, q in filters:
        lines.extend(
            ["Channel: " + ch, f"Filter: ON PK Fc {f:.8g} Hz Gain {g:.8g} dB Q {q:.8g}"]
        )
    return "\r\n".join(lines + ["Channel: ALL", "# END speaker-calibration", ""])


def disabled(block):
    """Leave the marker visible to duplicate detection; comment out the payload."""
    return b"".join(
        line if line.startswith(b"#") else b"# " + line
        for line in block.splitlines(keepends=True)
    )


def backup_path(path, plan):
    expected = plan["config_sha256"]
    if (
        not isinstance(expected, str)
        or len(expected) != 64
        or not all(c in "0123456789abcdef" for c in expected)
    ):
        raise ValueError("Missing valid config hash")
    return path.with_name("speaker-before-" + expected + ".bak")


def replace(path, prior, data):
    handle, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(handle, "wb") as tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        if path.read_bytes() != prior:
            raise RuntimeError("Concurrent edit: stopped before replace")
        os.replace(name, path)
    finally:
        # Keep the new file if the config itself vanished: it may be the only copy.
        # A failed cleanup must not hide the original error.
        if path.exists():
            with suppress(OSError):
                path.with_name(os.path.basename(name)).unlink(missing_ok=True)
    if path.read_bytes() != data:
        raise RuntimeError("Read-back mismatch")


def update(path, plan, commit=False, restore=False):
    block = render(plan).encode("ascii")
    if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
        raise ValueError("Refusing redirected config")
    before = path.read_bytes()
    if b"\x00" in before:
        raise ValueError("Expected ASCII-compatible config")
    expected = plan["config_sha256"]
    backup = backup_path(path, plan)
    if backup.is_symlink():
        raise ValueError("Backup is a link")
    original = backup.read_bytes() if restore else before
    if digest(original) != expected:
        raise ValueError("Baseline config changed")
    if MARK.encode() in original:
        raise ValueError("Restore the previous managed block before a new baseline")
    patched = original + b"\r\n" + block
    if restore and before not in (patched, original + b"\r\n" + disabled(block)):
        raise ValueError("Config changed after apply; refusing to overwrite edits")
    target = original if restore else patched
    print(
        "Restore" if restore else "Append", path, digest(before), "->", digest(target)
    )
    print(block.decode())
    if commit:
        if not backup.exists():
            with backup.open("xb") as handle:
                handle.write(original)
        if backup.read_bytes() != original:
            raise ValueError("Backup mismatch")
        replace(path, before, target)
        print("Verified bytes; backup:", backup)
    else:
        print("Preview only. No changes.")
