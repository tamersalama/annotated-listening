"""Audio cross-check: does a listening model agree with the melody record?

For a set of (movement, mark) test points, cut a short clip from the recording at the
mark's absolute time and ask two audio-capable models: who is playing, and who carries
the tune. Compare each reply with the score-map melody record at that point (same
timeline logic as tools/build.py) and print a side-by-side table.

    python3 tools/audio_check.py [--models m1,m2] [--points mark1,mark2] [--dry]

Needs OPENROUTER_API_KEY (or --env-file FILE with API_KEY=...). Test points live in
--test-json (default .work/audiocheck/points.json), written by --write-points.
"""
import argparse
import base64
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEATS = ["flutes", "oboes", "clarinets", "bassoons", "horns", "trumpets", "trombones",
         "timpani", "percussion", "harp", "violins1", "violins2", "violas", "cellos", "basses"]
SEAT_ORDER = set(SEATS)

PROMPT = """A short clip of an orchestral performance. Report what you hear.

Choose instrument names ONLY from this list (use the closest match, add "solo" if it is one player):
flutes, oboes, clarinets, bassoons, horns, trumpets, trombones, timpani, percussion, harp, violins1, violins2, violas, cellos, basses

Reply with ONLY a valid JSON object, no extra text:
{"playing": ["<seat names that are actually sounding>"], "tune": ["<seat name or names carrying the main melody, or []>"]}
If nothing clearly carries a melody (chords, figuration, no tune), set "tune": [].
"""


def api_key(env_file):
    if env_file:
        for line in Path(env_file).read_text().splitlines():
            if line.startswith("API_KEY="):
                return line.split("=", 1)[1].strip().strip('"')
    return None


def melody_at(score, t):
    """Seats carrying the tune at movement-second t, as build.py computes the timeline."""
    marks, turns = score["marks"], score.get("pageTurns", {})

    def time_of(pt):
        if pt in marks:
            return marks[pt]["t"]
        if pt.startswith("p") and pt[1:] in turns:
            return turns[pt[1:]]
        return None

    entries = score["melody"]
    times = [time_of(pt) for pt, _ in entries] + [marks["end"]["t"]]
    for j, (pt, seats) in enumerate(entries):
        t0, t1 = times[j], times[j + 1]
        if t0 is None or t1 is None:
            continue
        if t0 <= t < t1:
            return sorted(set(seats.split()))
    return None


def parts_at(score, t):
    marks, turns = score["marks"], score.get("pageTurns", {})

    def time_of(pt):
        if pt in marks:
            return marks[pt]["t"]
        if pt.startswith("p") and pt[1:] in turns:
            return turns[pt[1:]]
        return None

    entries = score["parts"]
    times = [time_of(pt) for pt, _ in entries] + [marks["end"]["t"]]
    for j, (pt, seats) in enumerate(entries):
        t0, t1 = times[j], times[j + 1]
        if t0 is None or t1 is None:
            continue
        if t0 <= t < t1:
            return sorted(set(seats.split()))
    return None


def clip(media, t, dur, out):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.1f}", "-t", f"{dur}",
                    "-i", str(media), "-ac", "1", "-ar", "16000", str(out)], check=True)


def ask(model, key, wav, max_tokens=1200):
    b64 = base64.b64encode(wav.read_bytes()).decode()
    body = {"model": model, "max_tokens": max_tokens, "reasoning": {"effort": "low"},
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": PROMPT},
                {"type": "input_audio", "input_audio": {"data": b64, "format": "wav"}}]}]}
    req = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions", json.dumps(body).encode(),
        {"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    for attempt in range(3):
        try:
            d = json.load(urllib.request.urlopen(req, timeout=300))
            msg = d["choices"][0]["message"]
            text = msg.get("content") or msg.get("reasoning") or ""
            cost = d.get("usage", {}).get("cost")
            model_used = d.get("model")
            try:
                doc = json.loads(text[text.index("{"): text.rindex("}") + 1])
            except (ValueError, json.JSONDecodeError):
                doc = None
            return doc, cost, model_used
        except (urllib.error.URLError, KeyError, json.JSONDecodeError) as e:
            last = e
            time.sleep(3)
    return None, None, f"failed ({last!r})"


def norm_seat(s):
    """Map a model's instrument name to a seat, or None if generic group."""
    s = s.strip().lower().replace("solo ", "").replace("the ", "")
    rules = [
        ("violins2", "violins2"), ("second violins", "violins2"), ("violin ii", "violins2"),
        ("violins1", "violins1"), ("first violins", "violins1"), ("violin i", "violins1"),
        ("double basses", "basses"), ("contrabass", "basses"), ("violas", "violas"),
        ("cello", "cellos"), ("flutes", "flutes"), ("flute", "flutes"),
        ("oboes", "oboes"), ("oboe", "oboes"), ("clarinets", "clarinets"),
        ("clarinet", "clarinets"), ("bassoons", "bassoons"), ("bassoon", "bassoons"),
        ("horns", "horns"), ("horn", "horns"), ("trumpets", "trumpets"), ("trumpet", "trumpets"),
        ("trombones", "trombones"), ("trombone", "trombones"), ("timpani", "timpani"),
        ("harp", "harp"), ("percussion", "percussion"), ("basses", "basses"), ("bass", "basses"),
    ]
    for needle, seat in rules:
        if needle in s:
            return seat
    if any(w in s for w in ("string", "woodwind", "wind", "brass", "orchestra")):
        return None
    return s if s in SEAT_ORDER else None


def tune_match(model_tune, record):
    """How does the model's tune choice compare with the record? 1 = exact match."""
    if not model_tune:
        return "no-match"
    ms = {norm_seat(s) for s in model_tune} - {None}
    rs = set(record)
    if not ms or not rs:
        return "match" if (not ms and not rs) else "miss"
    return "match" if ms == rs else (f"partial {sorted(ms & rs)}" if ms & rs else "miss")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="qwen/qwen3.8-omni-flash")
    ap.add_argument("--points", default="")
    ap.add_argument("--clip-dur", type=float, default=14.0)
    ap.add_argument("--out", default=".work/scheherazade-alt/audiocheck")
    ap.add_argument("--env-file", default="")
    ap.add_argument("--write-points", action="store_true")
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()

    out = ROOT / args.out
    clips = out / "clips"
    clips.mkdir(parents=True, exist_ok=True)
    key = api_key(args.env_file)

    with (ROOT / out / "points.json").open() as f:
        points = json.load(f)
    if args.points:
        wanted = set(args.points.split(","))
        points = [p for p in points if p["mark"] in wanted]

    import os
    if not key or args.dry:
        key = key or os.environ.get("OPENROUTER_API_KEY")
    if not key:
        sys.exit("set OPENROUTER_API_KEY or pass --env-file")

    results = []
    for p in points:
        slug, mvt, mark = p["slug"], p["mvt"], p["mark"]
        score = json.loads((ROOT / "pieces" / slug / mvt / "score-map.json").read_text())
        mss = score["video"].get("movementStartSeconds", 0.0)
        t_rel = score["marks"][mark]["t"]
        t_abs = mss + t_rel
        wav = clips / f"{slug}-{mvt}-{mark}.wav"
        if not wav.exists():
            media = p.get("media")
            if not media:
                media = ROOT / ".work" / (p.get("media_hint") or "scheherazade-alt") / "gergiev-vpo.m4a"
            clip(media, t_abs, args.clip_dur, wav)
        record_tune = melody_at(score, t_rel)
        record_parts = parts_at(score, t_rel)

        print(f"\n== {slug} {mvt} @ {mark} (t={t_abs:.1f}s, clip={wav.name})")
        print(f"   record: playing={record_parts} tune={record_tune}")
        row = {"pt": f"{slug} {mvt} {mark}", "t": round(t_abs, 1),
               "record_tune": record_tune, "record_parts": record_parts}
        for model in args.models.split(","):
            doc, cost, used = ask(model, key, wav)
            if doc is None:
                print(f"   {model}: no parseable reply ({used})")
                row[model] = {"error": used}
                continue
            mt = doc.get("tune") or []
            mm = tune_match(mt, record_tune)
            print(f"   {model}: playing={doc.get('playing')} tune={mt} -> {mm} ({cost}$)")
            row[model] = {"playing": doc.get("playing"), "tune": mt, "match": mm, "cost": cost,
                          "model_used": used}
        results.append(row)

    report = out / "results.json"
    report.write_text(json.dumps(results, indent=2))
    print(f"\nwrote {report}")


if __name__ == "__main__":
    main()