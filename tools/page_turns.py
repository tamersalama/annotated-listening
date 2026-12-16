"""Find page turns (scene changes) and silences in a score video.

    python3 tools/page_turns.py .work/<slug>/video.mkv [--from 22:10] [--to 30:40] [--threshold 0.15]

Writes next to the video:
    scenes/t<seconds>.png   one frame just after each scene change (plus one at the start)
    scenes.json             {"scenes": [{"t", "frame"}], "silences": [{"start", "end"}]}

All times are seconds in the full video. A score-mapper then matches
each frame to a PDF page. Expect a few false hits (title cards, camera cuts)
and the odd missed turn when two pages look alike.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path


def seconds(v):
    """'1335', '22:15' or '1:02:15' -> seconds."""
    sec = 0.0
    for part in str(v).split(":"):
        sec = sec * 60 + float(part)
    return sec


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video", type=Path)
    ap.add_argument("--from", dest="start", default="0", help="start of the range, s or mm:ss (default 0)")
    ap.add_argument("--to", dest="end", default=None, help="end of the range, s or mm:ss (default: end of video)")
    ap.add_argument("--threshold", type=float, default=0.15, help="ffmpeg scene score, 0–1 (default 0.15)")
    ap.add_argument("--min-gap", type=float, default=2.0, help="merge changes closer than this (s)")
    ap.add_argument("--silence-db", type=float, default=-45.0)
    ap.add_argument("--silence-min", type=float, default=1.5, help="shortest silence to report (s)")
    args = ap.parse_args()

    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg not found")
    if not args.video.exists():
        sys.exit(f"no such file: {args.video}")
    out = args.video.parent
    start = seconds(args.start)
    rng = ["-ss", f"{start:.2f}"] + (["-to", f"{seconds(args.end):.2f}"] if args.end else [])
    frames = out / "scenes"
    if frames.exists():
        shutil.rmtree(frames)
    frames.mkdir()

    # 1. Scene changes. showinfo prints the pts_time of every frame the select keeps.
    r = run(["ffmpeg", "-hide_banner", "-nostats", *rng, "-i", str(args.video), "-an",
             "-vf", f"select='gt(scene,{args.threshold})',showinfo", "-f", "null", "-"])
    times = [float(x) for x in re.findall(r"pts_time:([0-9.]+)", r.stderr)]
    kept = [0.0]
    for t in times:
        if t - kept[-1] >= args.min_gap:
            kept.append(t)

    # 2. One frame per scene, taken 1 s in so the page has settled.
    scenes = []
    for t in kept:
        name = f"t{t + start:07.1f}.png"
        run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t + start + 1.0:.2f}", "-i", str(args.video),
             "-frames:v", "1", "-vf", "scale=640:-1", str(frames / name)])
        scenes.append({"t": round(t + start, 1), "frame": f"scenes/{name}"})

    # 3. Silences (movement boundaries). Skipped if the file has no audio.
    silences = []
    r = run(["ffmpeg", "-hide_banner", "-nostats", *rng, "-i", str(args.video), "-vn",
             "-af", f"silencedetect=n={args.silence_db}dB:d={args.silence_min}", "-f", "null", "-"])
    starts = [float(x) for x in re.findall(r"silence_start: ([0-9.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([0-9.]+)", r.stderr)]
    for s, e in zip(starts, ends):
        silences.append({"start": round(s + start, 1), "end": round(e + start, 1)})

    (out / "scenes.json").write_text(json.dumps({
        "video": str(args.video), "from": start, "threshold": args.threshold,
        "scenes": scenes, "silences": silences,
    }, indent=2) + "\n")
    print(f"{len(scenes)} scenes, {len(silences)} silences → {out / 'scenes.json'}")
    if not silences:
        print("(no silences found — check the file has an audio track, or try --silence-db -40)")


if __name__ == "__main__":
    main()
