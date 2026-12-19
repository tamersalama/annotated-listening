"""Carry a piece's timings from one recording to another (audio-to-audio alignment).

    uv run --with librosa python3 tools/align_recordings.py <slug> <new-media> --out <dir>
        [--ref .work/<slug>/video.mkv] [--clips]

The timed, ear-checked recording (the reference) and the new one are turned into chroma
features (which notes sound, ~10 per second) and lined up with dynamic time warping:
  1. coarse (1 s frames), whole piece against the whole new recording: finds the piece,
     skipping applause, tuning and talk before and after;
  2. fine (0.1 s frames), whole piece again, kept within ±20 s of the coarse path, so one
     movement's opening can't be matched to a look-alike elsewhere (the solo violin theme
     opens and closes several movements);
Every mark, page turn and movement start/end is then carried through the warping path.
A movement ends at its "end" mark. Cue and replay offsets (fromOffset/toOffset) are
rescaled to the new tempo.

Writes, under --out:
  <mvt>/score-map.json, <mvt>/cues.json   ready to drop into pieces/<new-slug>/
  report.md                               one row per named mark: old time, new time, local
                                          tempo, confidence; "check" rows are worth a listen
  marks.json                              every mark, including part changes (p<page>.<nn>)
  review.html (with --clips)              each named mark as two short clips, old and new

Score positions (pages, parts, seats) do not change, so the seat check still applies.
Needs ffmpeg and librosa.
"""
import argparse
import copy
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
SR = 22050
FINE = 2205          # hop in samples: 0.1 s
COARSE = 10          # fine frames per coarse frame: 1 s


def load_audio(path):
    cmd = ["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def chroma(y):
    """Log-compressed, L2-normalised chroma at 0.1 s; silent frames become flat vectors."""
    import librosa
    C = librosa.feature.chroma_stft(y=y, sr=SR, n_fft=8192, hop_length=FINE, tuning=0.0)
    rms = librosa.feature.rms(y=y, frame_length=8192, hop_length=FINE)[0]
    n = min(C.shape[1], len(rms))
    C, rms = C[:, :n], rms[:n]
    C = np.log1p(100 * C)
    C = librosa.util.normalize(C, norm=2, axis=0)
    quiet = rms < np.percentile(rms, 99) * 10 ** (-50 / 20)   # 50 dB under the loud passages
    C[:, quiet] = 1 / np.sqrt(12)
    return C, 20 * np.log10(rms + 1e-9)


def smooth(C, k):
    """Average k frames into one, then renormalise (CENS-like, tolerant of ornaments)."""
    import librosa
    n = C.shape[1] // k
    S = C[:, :n * k].reshape(12, n, k).mean(2)
    return librosa.util.normalize(S, norm=2, axis=0)


def banded_dtw(X, Y, centre, radius):
    """DTW of X (reference) against Y, where reference frame i may only match new frames
    centre[i] ± radius. Free start and end inside the band. Returns path and per-step cost."""
    from numba import njit

    @njit(cache=False)
    def run(X, Y, lo, hi):
        n, W = X.shape[0], int((hi - lo).max())
        D = np.full((n, W), np.inf)
        P = np.zeros((n, W), np.int8)
        steps = ((1, 1, 1.0), (0, 1, 1.5), (1, 0, 1.5), (1, 2, 2.0), (2, 1, 2.0))
        for i in range(n):
            for k in range(hi[i] - lo[i]):
                j = lo[i] + k
                c = 1.0 - np.dot(X[i], Y[j])
                if i == 0:
                    D[i, k] = c
                    continue
                best, arg = np.inf, -1
                for s in range(5):
                    di, dj, w = steps[s]
                    pi, pj = i - di, j - dj
                    if pi < 0 or pj < lo[pi] or pj >= hi[pi]:
                        continue
                    v = D[pi, pj - lo[pi]] + w * c
                    if v < best:
                        best, arg = v, s
                D[i, k], P[i, k] = best, arg
        return D, P

    m = Y.shape[1]
    lo = np.clip(np.minimum.accumulate(centre[::-1])[::-1] - radius, 0, m - 1).astype(np.int64)
    hi = np.clip(np.maximum.accumulate(centre) + radius + 1, 1, m).astype(np.int64)
    D, P = run(np.ascontiguousarray(X.T, np.float64), np.ascontiguousarray(Y.T, np.float64), lo, hi)
    steps = ((1, 1), (0, 1), (1, 0), (1, 2), (2, 1))
    i = X.shape[1] - 1
    k = int(np.argmin(D[i, :hi[i] - lo[i]]))
    j = lo[i] + k
    path = [(i, j)]
    while i > 0:
        di, dj = steps[P[i, j - lo[i]]]
        i, j = i - di, j - dj
        path.append((i, j))
    wp = np.array(path[::-1])
    cost = 1 - np.einsum("ij,ij->j", X[:, wp[:, 0]], Y[:, wp[:, 1]])
    return wp, cost


def dtw(X, Y, subseq):
    """X = reference frames (query), Y = new frames. Returns path (i, j) ascending and per-step cost."""
    import librosa
    D, wp = librosa.sequence.dtw(X=X, Y=Y, metric="cosine", subseq=subseq,
                                 step_sizes_sigma=np.array([[1, 1], [0, 1], [1, 0], [1, 2], [2, 1]]),
                                 weights_add=np.array([0, 0, 0, 0, 0]),
                                 weights_mul=np.array([1, 1.5, 1.5, 2, 2]))
    wp = wp[::-1]
    cost = 1 - np.einsum("ij,ij->j", X[:, wp[:, 0]], Y[:, wp[:, 1]])
    return wp, cost


class Warp:
    """Reference seconds -> new seconds, from a DTW path given in seconds."""

    def __init__(self, ref_s, new_s, cost):
        ref_u, inv = np.unique(ref_s, return_inverse=True)
        groups = [new_s[inv == k] for k in range(len(ref_u))]
        self.ref = ref_u
        self.new = np.maximum.accumulate([np.median(g) for g in groups])
        self.first = np.maximum.accumulate([g.min() for g in groups])
        self.last = np.maximum.accumulate([g.max() for g in groups])
        self.cost_ref, self.cost = ref_s, cost
        self.median_cost = float(np.median(cost))

    def __call__(self, t):
        return float(np.interp(t, self.ref, self.new))

    def late(self, t, near=0.3):
        """Where a movement starts. Across a pause or applause the path lingers on one reference
        frame next to t; the music starts at the end of that lingering, not in the middle."""
        sel = np.abs(self.ref - t) <= near
        return max([self(t)] + list(self.last[sel] - (self.ref[sel] - t)))

    def early(self, t, near=0.3):
        """Where a movement ends: the beginning of any lingering next to t."""
        sel = np.abs(self.ref - t) <= near
        return min([self(t)] + list(self.first[sel] - (self.ref[sel] - t)))

    def tempo(self, t, half=5.0):
        """Local ratio new/ref duration around t (>1 = the new performance is slower here)."""
        a, b = max(self.ref[0], t - half), min(self.ref[-1], t + half)
        return (self(b) - self(a)) / max(b - a, 1e-6)

    def confidence(self, t, half=3.0):
        """Local match cost relative to the movement median (1 = typical, higher = worse)."""
        sel = np.abs(self.cost_ref - t) <= half
        return float(np.mean(self.cost[sel]) / max(self.median_cost, 1e-6)) if sel.any() else 9.9


def rescale_offsets(node, marks, old_marks, warp, start_old, start_new):
    """fromOffset/toOffset are seconds after a mark: carry the offset point across too."""
    if isinstance(node, list):
        for x in node:
            rescale_offsets(x, marks, old_marks, warp, start_old, start_new)
        return
    if not isinstance(node, dict):
        return
    for key in ("from", "to"):
        off = key + "Offset"
        if isinstance(node.get(key), str) and node.get(off) and node[key] in old_marks:
            t_old = old_marks[node[key]]["t"] + node[off]
            t_new = warp(start_old + t_old) - start_new
            node[off] = round(t_new - marks[node[key]]["t"], 1)
    for v in node.values():
        if isinstance(v, (dict, list)):
            rescale_offsets(v, marks, old_marks, warp, start_old, start_new)


def clip(src, start, dur, dest):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{max(0, start):.2f}", "-t", f"{dur:.2f}", "-i", str(src),
                    "-vn", "-ac", "1", "-ar", "22050", "-b:a", "64k", str(dest)], check=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slug")
    ap.add_argument("new", help="the new recording (any file ffmpeg reads)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--ref", help="reference recording (default .work/<slug>/video.mkv)")
    ap.add_argument("--clips", action="store_true", help="also cut old/new clips per mark and write review.html")
    args = ap.parse_args()

    work = json.loads((ROOT / "pieces" / args.slug / "work.json").read_text())
    ref_path = Path(args.ref or ROOT / ".work" / args.slug / "video.mkv")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    maps = {m["dir"]: json.loads((ROOT / "pieces" / args.slug / m["dir"] / "score-map.json").read_text())
            for m in work["movements"]}

    print("loading audio…", file=sys.stderr)
    (A, _), (B, _) = chroma(load_audio(ref_path)), chroma(load_audio(args.new))
    hop = FINE / SR

    # 1. coarse: the whole piece (first movement start .. last movement end) inside the new recording
    def span(score):
        s0 = score["video"]["movementStartSeconds"]
        return s0, s0 + score["marks"]["end"]["t"]

    scores = list(maps.values())
    p0, p1 = span(scores[0])[0], span(scores[-1])[1]
    i0, i1 = int(p0 / hop) // COARSE, int(p1 / hop) // COARSE + 1
    wp, cost = dtw(smooth(A, COARSE)[:, i0:i1], smooth(B, COARSE), subseq=True)
    coarse = Warp((wp[:, 0] + i0) * COARSE * hop, wp[:, 1] * COARSE * hop, cost)
    print(f"coarse: piece found at {coarse(p0):.0f}–{coarse(p1):.0f} s of the new recording", file=sys.stderr)

    # 2. fine: whole piece, inside a ±20 s band around the coarse path
    a0, a1 = int(p0 / hop), int(p1 / hop) + 1
    centre = np.array([coarse(i * hop) / hop for i in range(a0, a1)]).round().astype(np.int64)
    wp, cost = banded_dtw(A[:, a0:a1], B, centre, radius=int(20 / hop))
    fine = Warp((wp[:, 0] + a0) * hop, wp[:, 1] * hop, cost)

    rows = []
    for name, score in maps.items():
        s_old, e_old = span(score)
        warp = fine
        s_new, e_new = warp.late(s_old), warp.early(e_old)

        new = copy.deepcopy(score)
        new["video"].update({
            "movementStartSeconds": round(s_new, 1),
            "method": "Carried from the reference recording (" + work["video"]["videoId"] + ") by audio-to-audio "
                      "alignment (tools/align_recordings.py, chroma DTW at 0.1 s). Not yet checked by ear.",
        })
        def carry(t):
            if t <= 0:
                return 0.0
            if s_old + t >= e_old:
                return round(e_new - s_new, 1)
            return round(max(0.0, warp(s_old + t) - s_new), 1)

        for k, t in score["pageTurns"].items():
            new["pageTurns"][k] = carry(t)
        for k, m in score["marks"].items():
            t_new = carry(m["t"])
            new["marks"][k]["t"] = t_new
            conf, tempo = warp.confidence(s_old + m["t"]), warp.tempo(s_old + m["t"])
            flag = "check" if conf > 1.6 or not 0.7 <= tempo <= 1.4 or k in ("start", "end") else ""
            rows.append((name, k, m["t"], t_new, tempo, conf, flag, s_old + m["t"], s_new + t_new))
        (out / name).mkdir(exist_ok=True)
        (out / name / "score-map.json").write_text(json.dumps(new, ensure_ascii=False, indent=2) + "\n")

        cues_path = ROOT / "pieces" / args.slug / name / "cues.json"
        if cues_path.exists():
            cues = json.loads(cues_path.read_text())
            rescale_offsets(cues, new["marks"], score["marks"], warp, s_old, s_new)
            (out / name / "cues.json").write_text(json.dumps(cues, ensure_ascii=False, indent=2) + "\n")
        print(f"{name}: {s_old:.1f}–{e_old:.1f} s -> {s_new:.1f}–{e_new:.1f} s "
              f"(×{(e_new - s_new) / (e_old - s_old):.2f}), median cost {warp.median_cost:.3f}", file=sys.stderr)

    # part-change marks (p<page>.<nn>) are carried like the rest but left out of the
    # report and the review: they're estimates in the reference too
    named = [r for r in rows if not re.fullmatch(r"p\d+\.\d+", r[1])]
    lines = ["| mvt | mark | old (s) | new (s) | tempo | cost | |", "|---|---|---:|---:|---:|---:|---|"]
    lines += [f"| {r[0]} | {r[1]} | {r[2]:.1f} | {r[3]:.1f} | {r[4]:.2f} | {r[5]:.2f} | {r[6]} |" for r in named]
    (out / "report.md").write_text("\n".join(lines) + "\n")
    (out / "marks.json").write_text(json.dumps(
        [dict(mvt=r[0], mark=r[1], old=r[2], new=r[3], tempo=round(r[4], 3), cost=round(r[5], 3),
              old_abs=round(r[7], 2), new_abs=round(r[8], 2)) for r in rows], indent=1))
    print(f"{sum(1 for r in named if r[6])} of {len(named)} named marks flagged for a listen "
          f"({len(rows) - len(named)} part-change marks carried too)", file=sys.stderr)

    if args.clips:
        cdir = out / "clips"
        cdir.mkdir(exist_ok=True)
        html = ["<!doctype html><meta charset=utf-8><title>Alignment review</title>",
                "<style>body{font:14px system-ui;margin:24px}td{padding:4px 10px;border-bottom:1px solid #ddd}"
                ".check{background:#fff3d6}</style><h1>Alignment review</h1>",
                "<p>Each clip starts 2 s before the mark. The mark should land at the same musical moment in both.</p>",
                "<table><tr><th>mvt</th><th>mark</th><th>old</th><th>new</th><th>tempo</th><th>cost</th>"
                "<th>reference</th><th>new recording</th></tr>"]
        for r in named:
            tag = f"{r[0]}-{r[1]}".replace(".", "_")
            clip(ref_path, r[7] - 2, 6, cdir / f"{tag}-ref.m4a")
            clip(args.new, r[8] - 2, 6, cdir / f"{tag}-new.m4a")
            html.append(f"<tr class='{r[6]}'><td>{r[0]}</td><td>{r[1]}</td><td>{r[2]:.1f}</td><td>{r[3]:.1f}</td>"
                        f"<td>{r[4]:.2f}</td><td>{r[5]:.2f}</td>"
                        f"<td><audio controls preload=none src='clips/{tag}-ref.m4a'></audio></td>"
                        f"<td><audio controls preload=none src='clips/{tag}-new.m4a'></audio></td></tr>")
        (out / "review.html").write_text("\n".join(html) + "</table>\n")
    print(out)


if __name__ == "__main__":
    main()
