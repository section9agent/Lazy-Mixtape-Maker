"""What the analysis hears in a song, worked out a stretch at a time.

These are the steps of librosa the analysis needs, giving the same results, but never with more than a few seconds of
spectrum in memory: a song's whole spectrum is several hundred MB, a DJ set's several GB. The slowest one by far (telling
a song's harmonies from its drums, which takes the median around every point of the spectrum) is also done a much
quicker way."""
from __future__ import annotations

import os
import threading

import numpy as np

N_FFT = 2048
BLOCK = 512                         # spectra worked on at once (12 seconds at the analysis' rate)
WIDE = 31                           # the medians' width
LONG = 20 * 60                      # seconds: anything longer has its chroma done in stretches too


def count(y: np.ndarray, hop: int) -> int:
    """How many spectra librosa makes of y (centred: the first is around its very start)."""
    return 1 + len(y) // hop


def _piece(y: np.ndarray, a: int, b: int, hop: int) -> np.ndarray:
    """The samples spectra a..b are made from: silence before the start and after the end."""
    lo, hi = a * hop - N_FFT // 2, (b - 1) * hop + N_FFT // 2
    out = np.zeros(hi - lo, np.float32)
    s, e = max(0, lo), min(len(y), hi)
    out[s - lo:e - lo] = y[s:e]
    return out


def spectrum(y: np.ndarray, a: int, b: int, hop: int) -> np.ndarray:
    """librosa.stft(y, n_fft=2048, hop_length=hop)[:, a:b]"""
    import librosa
    return librosa.stft(_piece(y, a, b, hop), n_fft=N_FFT, hop_length=hop, center=False)


def first_look(y: np.ndarray, sr: int, hop: int, low: tuple[float, float] | None = None):
    """-> (the mel spectrum in dB (128 bands), the level of each frame, the strength of the frequencies `low`).
    Without `low`, only the first."""
    import librosa
    mel = librosa.filters.mel(sr=sr, n_fft=N_FFT, fmax=0.5 * sr)
    f = librosa.fft_frequencies(sr=sr, n_fft=N_FFT)
    band = (f >= low[0]) & (f <= low[1]) if low else None
    n = count(y, hop)
    S, rms, bass = np.empty((len(mel), n), np.float32), np.empty(n, np.float32), np.empty(n, np.float32)
    for a in range(0, n, BLOCK):
        b = min(n, a + BLOCK)
        x = _piece(y, a, b, hop)
        D = np.abs(librosa.stft(x, n_fft=N_FFT, hop_length=hop, center=False))
        if band is not None:
            rms[a:b] = librosa.feature.rms(y=x, frame_length=N_FFT, hop_length=hop, center=False)[0]
            bass[a:b] = D[band].sum(axis=0)
        S[:, a:b] = mel @ (D * D)
    return librosa.power_to_db(S), rms, bass


def tempo(oenv: np.ndarray, sr: int, hop: int) -> float:
    """librosa.feature.tempo(onset_envelope=oenv, start_bpm=120, aggregate=np.median): beats per minute, roughly."""
    import librosa
    n, win = len(oenv), int(librosa.time_to_frames(8.0, sr=sr, hop_length=hop))
    x = np.pad(oenv, win // 2, mode="linear_ramp", end_values=0)
    tg = np.empty((win, n), x.dtype)
    for a in range(0, n, BLOCK):
        b = min(n, a + BLOCK)
        tg[:, a:b] = librosa.feature.tempogram(onset_envelope=x[a:b + win - 1], sr=sr, hop_length=hop, win_length=win,
                                               center=False)
    mid = np.array([np.median(row, overwrite_input=True) for row in tg], tg.dtype)[:, None]
    return float(np.atleast_1d(librosa.feature.tempo(tg=mid, sr=sr, hop_length=hop, start_bpm=120, aggregate=None))[0])


def rises(y: np.ndarray, sr: int) -> np.ndarray:
    """How suddenly the sound gets louder at each sample, over 3 ms: the exact moments of the hits."""
    from scipy.ndimage import uniform_filter1d
    n, w, lag, step = len(y), max(3, int(0.002 * sr)), max(2, int(0.003 * sr)), 1 << 20
    out, side = np.empty(n, np.float32), w + 3 * lag
    for a in range(0, n, step):
        b = min(n, a + step)
        lo, hi = max(0, a - side), min(n, b + side)
        e = uniform_filter1d(np.abs(y[lo:hi]).astype(np.float32), size=w)
        d = np.zeros(hi - lo, np.float32)
        d[:-lag] = np.maximum(0.0, e[lag:] - e[:-lag])
        out[a:b] = uniform_filter1d(d, size=max(3, int(0.003 * sr)))[a - lo:b - lo]
    return out


# ------------------------------------------------------------------ harmonies without the drums
_medians = None
_once = threading.Lock()


def _running_medians():
    """f(x): the median of WIDE neighbours along the last axis of x (float32), its edges mirrored, as
    scipy.ndimage.median_filter gives it. Each step takes one number out of a sorted list and puts one in, which is
    dozens of times quicker than sorting the lot every time."""
    with _once:                                                 # (several songs may be starting at once)
        return _make_medians()


def _make_medians():
    global _medians
    if _medians is None:
        try:
            import numba

            @numba.njit(nogil=True)
            def run(x, out):
                rows, n = x.shape
                h = WIDE // 2
                w = np.empty(WIDE, np.float32)
                for r in range(rows):
                    row = x[r]
                    for j in range(WIDE):                       # the first window, sorted
                        i = j - h
                        v = row[-i - 1 if i < 0 else i]
                        k = j
                        while k > 0 and w[k - 1] > v:
                            w[k] = w[k - 1]
                            k -= 1
                        w[k] = v
                    out[r, 0] = w[h]
                    for c in range(1, n):
                        i = c - 1 - h
                        old = row[-i - 1 if i < 0 else i]
                        i = c + h
                        new = row[2 * n - 1 - i if i >= n else i]
                        if new > old:
                            k = 0
                            while w[k] != old:
                                k += 1
                            while k < WIDE - 1 and w[k + 1] < new:
                                w[k] = w[k + 1]
                                k += 1
                            w[k] = new
                        elif new < old:
                            k = WIDE - 1
                            while w[k] != old:
                                k -= 1
                            while k > 0 and w[k - 1] > new:
                                w[k] = w[k - 1]
                                k -= 1
                            w[k] = new
                        out[r, c] = w[h]

            def f(x):
                x = np.ascontiguousarray(x, dtype=np.float32)
                out = np.empty_like(x)
                run(x, out)
                return out
            f(np.arange(80, dtype=np.float32).reshape(1, 80))   # (compiled now)
            _medians = f
        except Exception:  # noqa: BLE001 - no compiler here: the slow way
            if os.environ.get("LMM_STRICT"):                    # (the check of a packaged app wants to know)
                raise
            from scipy.ndimage import median_filter
            _medians = lambda x: median_filter(x, size=(1, WIDE))  # noqa: E731
    return _medians


def harmonic(y: np.ndarray, hop: int, margin: float = 3.0) -> np.ndarray:
    """librosa.effects.harmonic(y, margin=margin): a song with its drums taken out."""
    import librosa
    import scipy.fft
    median = _running_medians()
    n, h = count(y, hop), WIDE // 2
    window = librosa.filters.get_window("hann", N_FFT, fftbins=True)[:, None]
    out = np.zeros((n + N_FFT // hop, hop), np.float32)           # (from half a window before the song's start on)
    for a in range(0, n, BLOCK):
        b = min(n, a + BLOCK)
        lo, hi = max(0, a - h), min(n, b + h)                     # (with the neighbours the medians look at)
        D = spectrum(y, lo, hi, hop)
        S = np.abs(D)
        keep = slice(a - lo, b - lo)
        steady = median(S)[:, keep]                               # a held note is steady in time...
        D, S = D[:, keep], S[:, keep]
        sharp = median(S.T).T                                     # ...a drum is spread over the frequencies
        D *= librosa.util.softmask(steady, sharp * margin, power=2.0)
        x = window * scipy.fft.irfft(D, n=N_FFT, axis=0)
        for q in range(N_FFT // hop):
            out[a + q:b + q] += x[q * hop:(q + 1) * hop].T
    parts = window[:, 0].astype(np.float32).reshape(-1, hop) ** 2  # (the windows overlap: how much there is of each sample)
    for k in range(min(len(out), len(parts))):                    # fewer of them at the song's very start and end...
        for row in {k, len(out) - 1 - k}:
            total = sum((parts[q] for q in range(len(parts)) if 0 <= row - q < n), np.zeros(hop, np.float32))
            out[row] /= np.where(total > np.finfo(np.float32).tiny, total, 1)
    if len(out) > 2 * len(parts):                                 # ...and the same everywhere between
        out[len(parts):-len(parts)] /= parts.sum(axis=0)
    return out.reshape(-1)[N_FFT // 2:N_FFT // 2 + len(y)]


def tuning(y: np.ndarray, sr: int, hop: int) -> float:
    """librosa.estimate_tuning(y=y, sr=sr): how far the song is from A = 440, in semitones."""
    import librosa
    n = count(y, hop)
    pitches, mags = [], []
    for a in range(0, n, BLOCK):
        p, m = librosa.piptrack(S=np.abs(spectrum(y, a, min(n, a + BLOCK), hop)), sr=sr, n_fft=N_FFT)
        on = p > 0
        pitches.append(p[on])
        mags.append(m[on])
    p, m = np.concatenate(pitches), np.concatenate(mags)
    return float(librosa.pitch_tuning(p[m >= np.median(m)] if len(p) else p, resolution=0.01, bins_per_octave=12))


def chroma(y: np.ndarray, sr: int, hop: int, tune: float) -> np.ndarray:
    """How strongly each of the 12 notes sounds over time (librosa's chroma_cqt from A2 up, five octaves)."""
    import librosa

    def run(x):
        return librosa.feature.chroma_cqt(y=x, sr=sr, hop_length=hop, tuning=tune, norm=None,
                                          fmin=float(librosa.note_to_hz("A2")), n_octaves=5)
    if len(y) <= LONG * sr:
        return run(y)
    n, step, side = count(y, hop), 64 * (600 * sr // hop // 64), 64 * 4        # ten minutes, and 6 s either side
    out = np.empty((12, n), np.float32)
    for a in range(0, n, step):
        b = min(n, a + step)
        lo, hi = max(0, a - side), min(n, b + side)
        c = run(y[lo * hop:hi * hop])
        c = np.pad(c, ((0, 0), (0, max(0, b - lo - c.shape[1]))), mode="edge")
        out[:, a:b] = c[:, a - lo:b - lo]
    return out


def loudness(y: np.ndarray, sr: int) -> float:
    """Integrated loudness in LUFS (-inf for silence)."""
    if len(y) <= LONG * sr:
        import pyloudnorm as pyln
        return float(pyln.Meter(sr).integrated_loudness(y.astype(np.float64)))
    from scipy import signal

    from . import loudness as ld
    sos, hop, step = ld.k_weighting_sos(sr), int(round(ld.SUB_SECONDS * sr)), 600 * sr // 10 * 10
    zi, sub = np.zeros((len(sos), 2)), []
    for a in range(0, len(y) // hop * hop, step):
        x, zi = signal.sosfilt(sos, y[a:min(a + step, len(y) // hop * hop)].astype(np.float64), zi=zi)
        sub.append((x.reshape(-1, hop) ** 2).sum(axis=1))
    return ld.integrated_lufs(ld.block_powers(np.concatenate(sub)[:, None], hop))
