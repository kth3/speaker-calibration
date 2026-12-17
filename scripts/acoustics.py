# SPDX-License-Identifier: MPL-2.0
"""Signal processing shared by offline replay and live measurements."""

import numpy as np
from scipy import signal

FS = 48000
BANDS = np.array(
    [
        63,
        80,
        100,
        125,
        160,
        200,
        250,
        315,
        400,
        500,
        630,
        800,
        1000,
        1250,
        1600,
        2000,
        2500,
        3150,
        4000,
        5000,
        6300,
        8000,
        10000,
        12500,
    ]
)
F = np.arange(FS // 2 + 1)
MID = (BANDS >= 250) & (BANDS <= 2000)


def db(power):
    return 10 * np.log10(np.maximum(power, 1e-25))


def band_power(p):
    return np.array(
        [
            p[(F >= c * 2 ** (-1 / 6)) & (F < c * 2 ** (1 / 6))].mean(axis=0)
            for c in BANDS
        ]
    )


def excitation(peak=-30):
    if not -50 <= peak <= -24:
        raise ValueError("Peak must be -50 to -24 dBFS")
    t = np.arange(6 * FS) / FS
    u = (
        10 ** (peak / 20)
        * signal.chirp(t, 53, 6, 15500, method="logarithmic")
        * np.clip(np.minimum(t, 6 - t) / 0.14, 0, 1)
    )
    x = np.zeros((30 * FS, 2), dtype=np.float32)
    for j in range(4):
        start = (2 + j * 7) * FS
        x[start : start + len(u), j % 2] = u
    return x


def analyze(x, y):
    # Matched inverse sweep; find the impulse separately to tolerate clock drift.
    if y.ndim == 2:
        y = y.mean(axis=1)
    if len(y) < 30 * FS or not np.isfinite(y).all() or np.max(abs(y)) >= 0.999:
        raise ValueError("Truncated, invalid or clipped capture")
    curves = []
    scores = []
    for j in range(4):
        start = (2 + j * 7) * FS
        u = x[start : start + 6 * FS, j % 2].astype(float)
        inv = u[::-1] * np.exp(-np.arange(len(u)) / len(u) * np.log(15500 / 53))
        ir = signal.fftconvolve(y[start : start + 7 * FS], inv)
        i = len(u) + np.argmax(abs(ir[len(u) : len(u) + int(0.85 * FS)]))
        score = float(abs(ir[i]) / (np.std(ir[i - 5000 : i - 1000]) + 1e-15))
        if score < 12:
            raise ValueError(
                f"Weak or missing sweep {j + 1}: check routing, mic and audio processing"
            )
        scores.append(score)
        r = ir[i - 480 : i + 14400].copy()
        r[:300] *= np.linspace(0, 1, 300)
        r[-4800:] *= np.linspace(1, 0, 4800)
        curves.append(abs(np.fft.rfft(r, FS)) ** 2 / np.max(abs(u)) ** 4)
    p = np.stack(curves, axis=1).reshape(-1, 2, 2)
    repeats = db(band_power(p))
    delta = np.abs(repeats[:, 0] - repeats[:, 1])
    return p.mean(axis=1), delta, float(min(scores))


def stats(p):
    lr = db(band_power(p))
    mean = db(band_power(p.mean(axis=1)))
    return lr, mean, float(mean[MID].mean())


def noise(y):
    if y.ndim == 2:
        y = y.mean(axis=1)
    if len(y) < 11 * FS or not np.isfinite(y).all() or np.max(abs(y)) >= 0.999:
        raise ValueError("Invalid noise capture")
    chunks = y[: 11 * FS].reshape(11, FS)
    if np.any(np.max(abs(chunks), axis=1) < 1e-7):
        raise ValueError("Digital silence: check mute or gate")
    f, p = signal.welch(chunks, FS, nperseg=8192)
    result = {}
    for low, high in [(200, 1000), (1000, 4000), (4000, 10000), (2000, 12000)]:
        levels = db(p[:, (f >= low) & (f < high)].sum(1) * (f[1] - f[0]))
        result[f"{low}-{high}"] = np.percentile(levels, [10, 50, 90]).round(3).tolist()
    return result


def gains(filters, preamp=0):
    """RBJ peaking filters: return stereo power ratios (not amplitude)."""
    out = np.full((len(F), 2), 10 ** (preamp / 10))
    w = 2 * np.pi * F / FS
    for ch, h, g, q in filters:
        w0 = 2 * np.pi * h / FS
        a = 10 ** (g / 40)
        v = (np.cos(w) - np.cos(w0)) ** 2
        u = (np.sin(w) * np.sin(w0) / (2 * q)) ** 2
        out[:, {"L": [0], "R": [1], "ALL": [0, 1]}[ch]] *= (
            (v + u * a * a) / (v + u / (a * a))
        )[:, None]
    return out


def suggest(p, delta):
    # Use the common midrange reference; fit only repeatable bass peaks.
    ref = stats(p)[2]
    filters = []
    for ch, index in [("L", 0), ("R", 1)]:
        power = p[:, index].copy()
        valid = (BANDS >= 80) & (BANDS <= 250) & (delta[:, index] < 1.5)
        for _ in range(3):
            heights = db(band_power(power)) - ref
            j = int(np.argmax(np.where(valid, heights, -np.inf)))
            if not valid[j] or heights[j] < 3.5:
                break
            c = BANDS[j]
            lo, hi = int(c / 2 ** (1 / 6)), int(c * 2 ** (1 / 6))
            h = int(lo + np.argmax(np.convolve(power[lo:hi], np.ones(5), mode="same")))
            flt = [ch, h, -round(min(6.0, heights[j] - 2), 1), 4.0]
            power *= gains([flt])[:, index]
            filters.append(flt)
            valid[j] = False
    return filters
