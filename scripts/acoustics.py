# SPDX-License-Identifier: MPL-2.0
"""Signal processing shared by offline replay and live measurements."""

from functools import lru_cache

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
STEPS = 24  # Bass peak search: 1/24-octave steps, 60 to 555 Hz.
GRID = 60 * 2 ** (np.arange(78) / STEPS)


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


def deconvolve(u, y):
    inv = u[::-1] * np.exp(-np.arange(len(u)) / len(u) * np.log(15500 / 53))
    return signal.fftconvolve(y, inv)


def spectrum(ir, i, u):
    r = ir[i - 480 : i + 14400].copy()
    r[:300] *= np.linspace(0, 1, 300)
    r[-4800:] *= np.linspace(1, 0, 4800)
    return abs(np.fft.rfft(r, FS)) ** 2 / np.max(abs(u)) ** 4


@lru_cache(maxsize=1)
def sweep_shape():
    """Power response of the sweep itself (0 dB midrange): its fades dim the edges."""
    u = excitation()[2 * FS : 8 * FS, 0].astype(float)
    p = spectrum(deconvolve(u, np.pad(u, FS)), FS + len(u) - 1, u)
    p /= 10 ** (db(band_power(p))[MID].mean() / 10)
    # Hold the edge values: beyond the reported bands there is no energy to divide by.
    low, high = int(BANDS[0] * 2 ** (-1 / 6)), int(BANDS[-1] * 2 ** (1 / 6)) + 1
    return p[np.clip(F, low, high)][:, None]


def arrival(ir, n, limit):
    """Strongest arrival within limit samples, and its ratio to the noise before it."""
    i = n + int(np.argmax(abs(ir[n : n + limit])))
    return i, float(abs(ir[i]) / (np.std(ir[i - 5000 : i - 1000]) + 1e-15))


def analyze(x, y):
    # Matched inverse sweep; find the impulse separately to tolerate clock drift.
    if y.ndim == 2:
        y = y.mean(axis=1)
    if len(y) < 30 * FS or not np.isfinite(y).all():
        raise ValueError(f"Truncated or invalid capture: {len(y) / FS:.2f} of 30 s")
    if np.max(abs(y)) >= 0.999:
        raise ValueError("Clipped capture: lower the input level, do not touch the mic")
    curves = []
    scores = []
    delays = []
    for j in range(4):
        start = (2 + j * 7) * FS
        u = x[start : start + 6 * FS, j % 2].astype(float)
        ir = deconvolve(u, y[start : start + 7 * FS])
        i, score = arrival(ir, len(u), int(0.85 * FS))
        if score < 12:
            late, strength = arrival(ir, len(u), 7 * FS)
            if strength >= 12:
                raise ValueError(
                    f"Sweep {j + 1} arrives {(late - len(u)) / FS:.2f} s late "
                    "(limit 0.85 s): use a wired, lower-latency output"
                )
            raise ValueError(
                f"Weak or missing sweep {j + 1}: check routing, mic and audio processing"
            )
        scores.append(score)
        delays.append(round((i - len(u) + 1) / FS * 1000, 2))
        curves.append(spectrum(ir, i, u))
    p = (np.stack(curves, axis=1) / sweep_shape()).reshape(-1, 2, 2)
    repeats = db(band_power(p))
    delta = np.abs(repeats[:, 0] - repeats[:, 1])
    return p.mean(axis=1), delta, {"peak_ratio": min(scores), "delay_ms": delays}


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


def fine(p):
    """1/6-octave smoothed level on GRID."""
    low, high = (np.ceil(GRID * 2 ** (s / 12)).astype(int) for s in (-1, 1))
    total = np.concatenate([[0], np.cumsum(p[: high[-1]])])
    return db((total[high] - total[low]) / (high - low))


def misfit(level, base, now):
    """Height left above the base, plus any level lost below it."""
    lost = np.minimum(level, base) - now
    return np.mean(np.maximum(now - base, 0) ** 2 + np.maximum(lost, 0) ** 2)


def suggest(p, delta):
    """Draft cuts for repeatable bass peaks, up to 3 per channel and 6 dB each.

    A peak rises above the median of the octave on both sides, so shelves and tilts
    stay, and a narrow dip does not turn its surroundings into a peak.
    """
    ref = stats(p)[2]
    bins = GRID.round().astype(int)
    band = abs(np.log(GRID[:, None] / BANDS)).argmin(axis=1)
    filters = []
    for ch, index in [("L", 0), ("R", 1)]:
        power = p[:, index].copy()
        shaky = delta[band, index] >= 1.5
        valid = (GRID >= 71) & (GRID <= 280)
        count = 0
        while count < 3:
            level = fine(power) - ref
            excess = np.full(len(GRID), -np.inf)
            for k in np.flatnonzero(valid):
                sides = level[max(k - STEPS, 0) : k], level[k + 1 : k + 1 + STEPS]
                excess[k] = level[k] - max(2, *map(np.median, sides))
            k = int(np.argmax(excess))
            if excess[k] < 1.5:
                break
            base = level[k] - excess[k]
            # The top reaches 1.5 dB down on both sides and up any slope k sits on, so
            # the flank of an unstable peak is judged together with that peak.
            low = high = k
            while low > 0 and level[low - 1] >= level[k] - 1.5:
                low -= 1
            while high < len(GRID) - 1 and level[high + 1] >= level[k] - 1.5:
                high += 1
            top = np.zeros(len(GRID), dtype=bool)
            top[low : high + 1] = True
            # Let the error pick center and width, so a flat top is cut in its middle.
            gain = -round(float(min(6, excess[k])), 1)
            best = misfit(level, base, level), None, None
            for h in bins[top & (excess >= excess[k] - 1) & ~shaky[top].any()]:
                for q in (2.0, 3.0, 4.0, 6.0):
                    ratio = gains([[ch, h, gain, q]])[:, index]
                    if shaky[db(ratio[bins]) <= gain / 2].any():
                        continue
                    error = misfit(level, base, fine(power * ratio) - ref)
                    if error < best[0]:
                        best = error, [ch, int(h), gain, q], ratio
            if best[1] is None:
                valid &= ~top
                continue
            power *= best[2]
            filters.append(best[1])
            valid &= abs(np.log2(GRID / best[1][1])) > 1 / 3
            count += 1
    return filters
