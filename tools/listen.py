"""Listen to the recording: print what the sound does around a time, so marks
can be snapped to the moment something actually starts.

    uv run --with librosa python3 tools/listen.py .work/<slug>/video.mkv --from 0:36 --to 1:30
    uv run --with librosa python3 tools/listen.py .work/<slug>/video.mkv --marks pieces/<slug>/<mvt>/score-map.json [--only A,E] [--window 6]

Range mode prints one row per step (default 0.25 s):
    time   total dB   low dB (<500 Hz)   high dB (>1.5 kHz)   attack   pitch (with --pitch)
  - a sudden rise in total dB or a high "attack" value = something starts (a tutti, a chord);
  - low up, high down = basses, harp chords, low brass; high up, low down = flutes, violins;
  - pitch is the single strongest line (only reliable for a solo: a violin, flute, clarinet);
    "?" = several lines at once, or none.

Marks mode reads a score map, adds the movement start from it, looks in a window around
each mark and lists the 3 strongest changes as candidates, with a short strip.
Choose using the mark's texture (e.g. "sudden pianissimo" = the biggest drop; "solo violin"
= a high pitch appearing). Times printed are seconds from the movement start, like the map.

Needs ffmpeg and librosa (run it with `uv run --with librosa`, or `pip install librosa`).
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

SR = 22050
HOP = 256


def seconds(v):
    sec = 0.0
    for part in str(v).split(":"):
        sec = sec * 60 + float(part)
    return sec


def load(path, start, dur):
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{max(0.0, start):.3f}", "-t", f"{dur:.3f}", "-i", str(path),
           "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def features(path, a, b, step, pitch):
    import librosa
    y = load(path, a, b - a)
    if len(y) < SR // 4:
        sys.exit(f"no audio between {a:.1f} and {b:.1f}")
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=HOP)) ** 2
    f = librosa.fft_frequencies(sr=SR, n_fft=2048)
    db = lambda x: 10 * np.log10(x + 1e-10)
    tot, lo, hi = db(S.sum(0)), db(S[f < 500].sum(0)), db(S[f > 1500].sum(0))
    att = librosa.onset.onset_strength(S=librosa.power_to_db(S), sr=SR, hop_length=HOP)
    t = librosa.frames_to_time(np.arange(S.shape[1]), sr=SR, hop_length=HOP) + a
    f0 = vp = None
    if pitch:
        f0, _, vp = librosa.pyin(y, fmin=80, fmax=2500, sr=SR, hop_length=HOP * 4)
        tp = librosa.frames_to_time(np.arange(len(f0)), sr=SR, hop_length=HOP * 4) + a
    rows = []
    for s in np.arange(a, b - step / 2, step):
        m = (t >= s) & (t < s + step)
        if not m.any():
            continue
        row = {"t": round(float(s), 2), "db": float(tot[m].mean()), "lo": float(lo[m].mean()),
               "hi": float(hi[m].mean()), "att": float(att[m].max())}
        if pitch:
            pm = (tp >= s) & (tp < s + step)
            good = pm & (vp > 0.3) & ~np.isnan(f0)
            row["pitch"] = librosa.hz_to_note(float(np.median(f0[good])), unicode=False) if good.any() else "?"
        rows.append(row)
    top = max(r["db"] for r in rows)
    for r in rows:  # relative to the loudest moment in view, so numbers read the same everywhere
        for k in ("db", "lo", "hi"):
            r[k] = round(r[k] - top, 1)
    return rows


def show(rows, offset=0.0, mark=None):
    for r in rows:
        bar = "#" * max(0, int((r["db"] + 50) / 2))
        flag = "  <" if mark is not None and abs(r["t"] - mark) < 0.13 else ""
        p = f" {r['pitch']:>4}" if "pitch" in r else ""
        print(f"{r['t'] - offset:7.2f} {r['db']:6.1f} lo{r['lo']:6.1f} hi{r['hi']:6.1f} att{r['att']:5.1f}{p}  {bar}{flag}")


def candidates(rows, n=3, min_gap=1.0):
    """Score each step by attack and by the level change across it (1 s before vs 1 s after)."""
    out = []
    for i, r in enumerate(rows):
        before = [x for x in rows[max(0, i - 4):i]]
        after = [x for x in rows[i:i + 4]]
        if not before or not after:
            continue
        d = lambda k: np.mean([x[k] for x in after]) - np.mean([x[k] for x in before])
        change = d("db")
        score = r["att"] + abs(change) / 2
        out.append((score, r["t"], change, d("lo"), d("hi")))
    out.sort(reverse=True)
    picked = []
    for c in out:
        if all(abs(c[1] - p[1]) >= min_gap for p in picked):
            picked.append(c)
        if len(picked) == n:
            break
    return picked


def describe(change, dlo, dhi):
    words = [f"{change:+.0f} dB"]
    if dlo - dhi > 4:
        words.append("lower register")
    elif dhi - dlo > 4:
        words.append("higher register")
    return ", ".join(words)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("audio", type=Path, help="video or audio file")
    ap.add_argument("--from", dest="start", help="range start, s or mm:ss (full-file time)")
    ap.add_argument("--to", dest="end", help="range end")
    ap.add_argument("--marks", type=Path, help="score-map.json: check each mark")
    ap.add_argument("--only", help="comma-separated mark names (with --marks)")
    ap.add_argument("--window", type=float, default=5.0, help="seconds either side of a mark (default 5)")
    ap.add_argument("--step", type=float, default=0.25)
    ap.add_argument("--pitch", action="store_true", help="add the strongest single pitch (slower)")
    args = ap.parse_args()

    if args.marks:
        smap = json.loads(args.marks.read_text())
        base = float(smap["video"]["movementStartSeconds"])
        only = set(args.only.split(",")) if args.only else None
        for name, m in smap["marks"].items():
            if only and name not in only:
                continue
            t = float(m["t"])
            a, b = max(0.0, base + t - args.window), base + t + args.window
            rows = features(args.audio, a, b, args.step, args.pitch)
            print(f"\n== {name}  t={t:.1f}  p.{m.get('page', '?')}  {m.get('texture', '')[:110]}")
            for score, ct, ch, dlo, dhi in candidates(rows):
                print(f"   candidate {ct - base:7.2f}  ({ct - base - t:+.1f} s)  {describe(ch, dlo, dhi)}, attack {score:.1f}")
            show(rows, base, base + t)
        return

    if args.start is None or args.end is None:
        ap.error("give --from and --to, or --marks")
    show(features(args.audio, seconds(args.start), seconds(args.end), args.step, args.pitch))


if __name__ == "__main__":
    main()
