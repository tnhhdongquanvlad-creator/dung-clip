"""Music beat grid, SFX placement and final mix."""
import json
import subprocess
from pathlib import Path

import numpy as np

SR = 48000

# Level of each SFX role relative to the music's loudness (LU). EditAtlas: ~3 LU under music.
ROLE_GAIN = {"whoosh": -4, "swoosh": -5, "whip": -4, "swipe": -6, "pop": -7, "pop_tiny": -3,
             "shutter": -7, "shutter2": -7, "riser": -6, "boom": -1}


def decode(path, start=0.0, dur=None):
    cmd = ["ffmpeg", "-v", "error", "-ss", str(start), "-i", str(path)]
    if dur:
        cmd += ["-t", str(dur)]
    cmd += ["-f", "f32le", "-ac", "2", "-ar", str(SR), "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).reshape(-1, 2).copy()


def loudness(x):
    import pyloudnorm as pyln
    if len(x) < SR * 0.45:
        rms = np.sqrt(np.mean(x ** 2) + 1e-12)
        return 20 * np.log10(rms) - 0.7
    v = pyln.Meter(SR).integrated_loudness(x)
    return v if np.isfinite(v) else -40.0


class BeatGrid:
    def __init__(self, times, bpm):
        self.times = np.asarray(times, float)
        self.bpm = float(bpm)
        self.period = 60.0 / self.bpm

    def at(self, b):
        """Absolute time of fractional beat index b (extrapolates past the ends)."""
        n = len(self.times)
        if b <= 0:
            return self.times[0] + b * self.period
        if b >= n - 1:
            return self.times[-1] + (b - (n - 1)) * self.period
        i = int(np.floor(b))
        return self.times[i] + (b - i) * (self.times[i + 1] - self.times[i])

    def to_json(self):
        return {"bpm": self.bpm, "beats": [round(t, 4) for t in self.times]}


def analyze(music, start=0.0, dur=60.0, bpm=None, cache=None):
    """Beat grid for music[start:start+dur], times relative to `start`."""
    if cache and Path(cache).exists():
        d = json.load(open(cache))
        if d.get("key") == [str(music), start, dur, bpm]:
            return BeatGrid(d["beats"], d["bpm"])
    import librosa
    y, sr = librosa.load(str(music), sr=22050, offset=start, duration=dur, mono=True)
    onset = librosa.onset.onset_strength(y=y, sr=sr, aggregate=np.median)
    if bpm:
        tempo, beats = librosa.beat.beat_track(onset_envelope=onset, sr=sr, bpm=bpm, units="time",
                                               tightness=400)
    else:
        tempo, beats = librosa.beat.beat_track(onset_envelope=onset, sr=sr, units="time", tightness=120)
    tempo = float(np.atleast_1d(tempo)[0])
    # Regularize: fit a straight grid to detected beats (removes jitter, keeps phase).
    # Beat indices come from summing rounded gaps, so a tempo estimate that is a few BPM off
    # (librosa quantizes it to its hop size) cannot make the indices slip over long songs.
    if len(beats) > 8:
        gaps = np.diff(beats)
        p0 = float(np.median(gaps))
        k = np.concatenate([[0], np.cumsum(np.maximum(1, np.round(gaps / p0)))])
        A = np.vstack([k, np.ones_like(k)]).T
        p, o = np.linalg.lstsq(A, beats, rcond=None)[0]
        # Phase: beat trackers can lock onto the off-beat (hi-hats/claps). The kick lives on
        # the beat, so pick the half-period shift with more low-band onset energy.
        S = np.abs(librosa.stft(y, n_fft=2048, hop_length=256))
        freqs = librosa.fft_frequencies(sr=sr, n_fft=2048)
        low = S[freqs < 150].sum(axis=0)
        low_on = np.maximum(0, np.diff(low, prepend=low[:1]))
        ft = librosa.frames_to_time(np.arange(len(low_on)), sr=sr, hop_length=256)

        def energy(off):
            g = off + p * np.arange(int((dur - off) / p) + 1)
            idx = np.searchsorted(ft, g)
            idx = idx[idx < len(low_on) - 2]
            return sum(low_on[max(0, i - 2):i + 3].max() for i in idx)
        if energy(o + p / 2) > 1.25 * energy(o):
            o += p / 2
        o = o % p  # earliest beat >= 0
        beats = o + p * np.arange(int((dur - o) / p) + 1)
        tempo = 60.0 / p
    grid = BeatGrid(beats, tempo)
    if cache:
        d = grid.to_json()
        d["key"] = [str(music), start, dur, bpm]
        json.dump(d, open(cache, "w"))
    return grid


def mix(music, music_start, total, events, sfx_dir, out_wav, music_gain_db=0.0, fade_out=1.2, sfx_only=False):
    """Music bed + SFX events -> wav. events: list of (time, role, extra_db)."""
    n = int(total * SR)
    mus = decode(music, music_start, total + 0.1)[:n] if music else np.zeros((n, 2), np.float32)
    if len(mus) < n:
        mus = np.vstack([mus, np.zeros((n - len(mus), 2), np.float32)])
    fi = int(0.03 * SR)
    mus[:fi] *= np.linspace(0, 1, fi)[:, None]
    fo = int(fade_out * SR)
    mus[-fo:] *= (np.linspace(1, 0, fo) ** 1.5)[:, None]
    mus *= 10 ** (music_gain_db / 20)
    ref = loudness(mus) if music else -16.0
    bus = np.zeros_like(mus) if sfx_only else mus.copy()
    kit = json.load(open(Path(sfx_dir) / "kit.json"))
    cache = {}
    for t, role, extra in events:
        if role not in kit:
            continue
        if role not in cache:
            x = decode(Path(sfx_dir).parent.parent / kit[role]["file"])
            lufs = kit[role].get("lufs")
            lufs = lufs if lufs is not None else loudness(x)
            gain = ref + ROLE_GAIN.get(role, -6) - lufs
            cache[role] = x * 10 ** (gain / 20)
        x = cache[role] * 10 ** (extra / 20)
        i = int(round(t * SR))
        if i >= n:
            continue
        if i < 0:
            x, i = x[-i:], 0
        m = min(len(x), n - i)
        bus[i:i + m] += x[:m]
    peak = np.abs(bus).max()
    if peak > 0.98:
        bus *= 0.98 / peak
    import soundfile as sf
    sf.write(str(out_wav), bus, SR, subtype="PCM_24")
    return out_wav
