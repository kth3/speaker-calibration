# SPDX-License-Identifier: MPL-2.0
"""Hardware I/O. No audio device imports at offline module import time."""

import hashlib
import time
from contextlib import contextmanager

import numpy as np
from acoustics import FS, analyze, excitation, noise


def devices(need_output=True):
    import sounddevice as sd
    from pycaw.pycaw import AudioUtilities

    endpoint = AudioUtilities.GetSpeakers() if need_output else None
    rows = {}
    for i, d in enumerate(sd.query_devices()):
        if sd.query_hostapis(d["hostapi"])["name"] != "Windows WASAPI":
            continue
        key = str(i) + "-" + hashlib.sha256(d["name"].encode()).hexdigest()[:8]
        rows[key] = (i, d)
    return rows, endpoint


def inventory():
    rows, d = devices()
    print(
        "Default:",
        d.FriendlyName,
        d.id,
        "volume %",
        round(d.EndpointVolume.GetMasterVolumeLevelScalar() * 100, 2),
    )
    import winreg

    import sounddevice as sd

    guid = d.id.split(".")[-1]
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\EqualizerAPO\Child APOs" + chr(92) + guid,
        ):
            print("Equalizer APO registration found. Verify processing acoustically.")
    except OSError:
        print("Equalizer APO registration not confirmed for the default endpoint.")
    for k, (index, r) in rows.items():
        print(
            k, "in", r["max_input_channels"], "out", r["max_output_channels"], r["name"]
        )
        if r["max_input_channels"]:
            available = []
            for channels in [1, 2]:
                if channels > r["max_input_channels"]:
                    continue
                try:
                    sd.check_input_settings(
                        device=index,
                        channels=channels,
                        samplerate=FS,
                        dtype="int16",
                        extra_settings=sd.WasapiSettings(exclusive=True),
                    )
                    available.append(channels)
                except sd.PortAudioError:
                    pass
            print("  48 kHz exclusive int16 channel options:", available)


@contextmanager
def compensated(v, offset):
    if v.GetMute():
        raise ValueError("Default output muted")
    start = v.GetMasterVolumeLevel()
    if not -12 <= offset <= 12 or start + offset > 0:
        raise ValueError("Invalid volume offset or insufficient headroom")
    try:
        if offset:
            v.SetMasterVolumeLevel(start + offset, None)
            time.sleep(0.35)
        yield {
            "windows_db": v.GetMasterVolumeLevel(),
            "windows_percent": v.GetMasterVolumeLevelScalar() * 100,
        }
    finally:
        if offset:
            v.SetMasterVolumeLevel(start, None)
            if abs(v.GetMasterVolumeLevel() - start) > 0.1:
                raise RuntimeError("Check Windows volume: restore failed")


def capture(args, watch=lambda: None):
    import sounddevice as sd

    rows, d = devices(args.action != "ambient")
    mic, mi = rows[args.mic]
    channels = args.channels
    extra = sd.WasapiSettings(exclusive=not args.shared)
    sd.check_input_settings(
        device=mic,
        channels=channels,
        samplerate=FS,
        dtype="int16",
        extra_settings=extra,
    )
    ambient = args.action == "ambient"
    meta = {
        "input": mi["name"],
        "shared": args.shared,
        "mic_channel": args.mic_channel,
        "channels": channels,
    }
    if args.mic_channel > channels:
        raise ValueError("Invalid mic channel")
    if not ambient:
        out, sp = rows[args.speaker]
        if (
            sp["name"] != d.FriendlyName
            or sum(
                r["name"] == sp["name"] and r["max_output_channels"] >= 2
                for _, r in rows.values()
            )
            != 1
        ):
            raise ValueError(
                "Select a unique default stereo Windows output; rerun devices"
            )
        sd.check_output_settings(device=out, channels=2, samplerate=FS, dtype="float32")
        meta.update(output=sp["name"], endpoint=d.id.split(".")[-1], peak=args.peak)
        x = excitation(args.peak)
        if args.hiss:
            # Keep output active with a near-silent pilot outside the analysis bands.
            pilot = 1e-5 * np.sin(2 * np.pi * 41 * np.arange(13 * FS) / FS)
            x = np.vstack([x, np.tile(pilot[:, None], (1, 2))]).astype("float32")
    frames = []
    errors = []

    def callback(data, n, stamp, status):
        if status:
            errors.append(str(status))
        frames.append(data.copy())

    with sd.InputStream(
        device=mic,
        samplerate=FS,
        channels=channels,
        dtype="int16",
        extra_settings=extra,
        callback=callback,
    ):
        if ambient:
            sd.sleep(13000)
        else:
            with compensated(d.EndpointVolume, args.offset) as volume:
                meta.update(volume)

                def steady():
                    v = d.EndpointVolume
                    shift = v.GetMasterVolumeLevel() - volume["windows_db"]
                    if v.GetMute() or round(abs(shift), 3) > 0.1:
                        raise RuntimeError("Windows volume changed during measurement")
                    watch()

                time.sleep(0.25)
                with sd.OutputStream(
                    device=out, channels=2, samplerate=FS, dtype="float32"
                ) as stream:
                    # Drop what came before playback, so only latency remains.
                    frames.clear()
                    errors.clear()
                    for k in range(0, len(x), FS // 2):
                        if stream.write(x[k : k + FS // 2]):
                            errors.append("output underflow")
                        steady()
                time.sleep(0.4)
                steady()
    if errors:
        raise RuntimeError(errors)
    if not frames:
        raise ValueError("Empty capture")
    samples = np.concatenate(frames).astype(float) / 32768
    y = samples[:, args.mic_channel - 1]
    if ambient:
        return None, None, dict(meta, noise=noise(y[FS:]))
    if devices()[1].id != d.id:
        raise RuntimeError("Audio route changed during measurement")
    p, delta, quality = analyze(x, y)
    if args.hiss:
        meta["noise"] = noise(y[31 * FS : 42 * FS])
    return p, delta, dict(meta, **quality)
