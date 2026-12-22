#!/usr/bin/env python3
"""F0-Schätzer (Median) fuer mp3/wav: grob maennlich (~90-140 Hz) vs weiblich (~180-230 Hz)."""
import subprocess, sys
import numpy as np

SR = 16000


def load(path):
    p = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(SR),
                        "-f", "s16le", "-"], capture_output=True)
    return np.frombuffer(p.stdout, dtype=np.int16).astype(np.float32) / 32768.0


def median_f0(path, win=1024, hop=512, fmin=70, fmax=350):
    x = load(path)
    f0s = []
    for i in range(0, len(x) - win, hop):
        frame = x[i:i + win]
        if np.sqrt(np.mean(frame ** 2)) < 0.01:      # Stille
            continue
        frame = frame - frame.mean()
        w = frame * np.hanning(win)
        spec = np.fft.rfft(w, 2 * win)
        ac = np.fft.irfft(spec * np.conj(spec))[:win]
        if ac[0] <= 0:
            continue
        ac = ac / ac[0]
        lo, hi = int(SR / fmax), int(SR / fmin)
        if hi >= len(ac):
            continue
        lag = lo + int(np.argmax(ac[lo:hi]))
        if ac[lag] < 0.35:                            # kein klares stimmhaftes Signal
            continue
        f0s.append(SR / lag)
    if not f0s:
        return None
    return float(np.median(f0s))


if __name__ == "__main__":
    for p in sys.argv[1:]:
        f = median_f0(p)
        print(f"{p}: {'%.0f Hz' % f if f else 'n/a'}")
