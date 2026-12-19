"""Read who plays and who carries the tune from the score, page by page, and draft the
score map's "melody" record from it.

    uv run --with numpy --with pillow python3 tools/read_score.py pages <slug> <mvt> --offset -1
    uv run --with numpy --with pillow python3 tools/read_score.py read  <slug> <mvt> --offset -1
    python3 tools/read_score.py draft <slug> <mvt> [--write]

pages  Renders each page of the movement (from its score map's pageTurns) at 300 dpi with
       every staff numbered in the left margin: .work/<slug>/read/pages/p<page>.png
read   Also sends each numbered page to one vision model through OpenRouter and saves the
       answer: .work/<slug>/read/<mvt>/p<page>.json. Needs OPENROUTER_API_KEY (or
       --env-file with an API_KEY= line). Pages already read are skipped.
draft  Turns the readings into a "melody" list for the score map, adds the p<page>.<nn>
       marks it needs (timed between the page turns by bar position), and lists where the
       readings disagree with "parts". --write saves it into score-map.json.

--offset: PDF page = printed page + offset (Scheherazade's Eulenburg PDF: -1).

A reading can also be written by hand, or by any agent that looks at the numbered page
itself, as long as it has this shape:

    {"page": 12, "systems": [
      {"staves": [1, 16], "bars": 5,
       "staff": [{"n": 1, "label": "Picc.", "seat": "flutes", "plays": true,
                  "melody": true, "melody_bars": [1, 3]}, ...]}]}

melody_bars are counted from 1 within the system; null means the whole system.
"""
import argparse
import base64
import concurrent.futures as cf
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEATS = ["flutes", "oboes", "clarinets", "bassoons", "horns", "trumpets", "trombones",
         "timpani", "percussion", "harp", "violins1", "violins2", "violas", "cellos", "basses"]
MODEL = "google/gemini-4-hydrogen"
MIN_BARS = 2  # a tune change shorter than this is folded into the stretch before it

PROMPT = """This image is printed page {page} of the full orchestral score of {work}, {movement}.
Every staff has a number in the left margin, 1 to {n}, top to bottom. The staves are grouped
into systems: a system is the set of staves joined by one barline at the left; read the
systems top to bottom.

Name each staff by the instrument label printed at its left. Where no label is printed,
use the order of the score's first full page.

Give each staff a seat from this fixed list: {seats}. Doublings share a seat: piccolo ->
flutes, cor anglais -> oboes, bass clarinet -> clarinets, contrabassoon -> bassoons, tuba ->
trombones, solo violin -> violins1, any percussion except timpani -> percussion.

For each staff:
- plays: true if it has any notes in this system; false if it has only rests.
- melody: true if it carries the tune at any point in this system: the line a listener
  follows. That includes any staff doubling the tune in unison or octaves, a unison run
  shared by several sections, and a passage marked solo that is the only moving line.
  Held chords, repeated-note or arpeggio accompaniment, pizzicato chords and bass notes are
  not melody. It is fine for no staff to carry the tune.
- melody_bars: [first, last] bar of this system where it carries the tune, counting the
  system's bars from 1; null when it is the whole system or the staff has no tune."""

SCHEMA = {"name": "page_reading", "strict": True, "schema": {
    "type": "object", "additionalProperties": False, "required": ["systems"],
    "properties": {"systems": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["staves", "bars", "staff"],
        "properties": {
            "staves": {"type": "array", "items": {"type": "integer"}},
            "bars": {"type": "integer"},
            "staff": {"type": "array", "items": {
                "type": "object", "additionalProperties": False,
                "required": ["n", "label", "seat", "plays", "melody", "melody_bars"],
                "properties": {
                    "n": {"type": "integer"}, "label": {"type": "string"},
                    "seat": {"type": "string", "enum": SEATS + ["other"]},
                    "plays": {"type": "boolean"}, "melody": {"type": "boolean"},
                    "melody_bars": {"anyOf": [{"type": "array", "items": {"type": "integer"}},
                                              {"type": "null"}]}}}}}}}}}}


def movement_files(slug, mvt):
    folder = ROOT / "pieces" / slug / mvt
    work = json.loads((ROOT / "pieces" / slug / "work.json").read_text())
    info = next(m for m in work["movements"] if m["dir"] == mvt)
    return folder, work, info


def score_pdf(slug):
    pdfs = sorted((ROOT / "pieces" / slug / "score").glob("*.pdf"))
    if not pdfs:
        sys.exit(f"no PDF in pieces/{slug}/score/")
    return pdfs[0]


# ---------- numbered pages ----------

def _staves_strip(a):
    import numpy as np
    rows = np.where(a.mean(axis=1) > 0.5)[0]
    lines = []
    for r in rows:
        if lines and r - lines[-1][-1] <= 2:
            lines[-1].append(r)
        else:
            lines.append([r])
    ys = [sum(line) / len(line) for line in lines]
    staves, i = [], 0
    while i + 4 < len(ys):
        g = np.diff(ys[i:i + 5])
        if 8 < g.mean() < 30 and g.max() - g.min() < 0.35 * g.mean():
            staves.append((ys[i], ys[i + 4]))
            i += 5
        else:
            i += 1
    return staves


def find_staves(img):
    """Staff positions (top, bottom line) in a 300 dpi page: five evenly spaced dark rows,
    looked for in 12 narrow vertical strips (dense notes hide lines in some strips; pages are
    a little skewed). Staves found in any strip are merged by height."""
    import numpy as np
    a = np.asarray(img.convert("L")) < 150
    w = a.shape[1]
    found = []
    for k in range(12):
        x0 = int(w * (0.10 + 0.07 * k))
        found += _staves_strip(a[:, x0:x0 + int(w * 0.06)])
    found.sort()
    merged = []  # detections that overlap (the same staff, maybe shifted by a line) are one staff
    for y0, y1 in found:
        if merged and y0 < merged[-1][-1][1] - 0.3 * (y1 - y0):
            merged[-1].append((y0, y1))
        else:
            merged.append([(y0, y1)])
    out = []
    for m in merged:
        mid = sorted(m, key=lambda c: c[0] + c[1])[len(m) // 2]
        out.append(mid)
    return out


def numbered_page(slug, page, offset):
    from PIL import Image, ImageDraw, ImageFont
    out_dir = ROOT / ".work" / slug / "read" / "pages"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"p{page}.png"
    meta = out.with_suffix(".json")
    if out.exists() and meta.exists():
        return out, json.loads(meta.read_text())["staves"]
    raw = out_dir / f"raw{page}"
    subprocess.run(["pdftoppm", "-r", "300", "-png", "-gray", "-f", str(page + offset), "-l", str(page + offset),
                    "-singlefile", str(score_pdf(slug)), str(raw)], check=True)
    im = Image.open(f"{raw}.png").convert("L")
    staves = find_staves(im)
    pad = 110
    canvas = Image.new("L", (im.width + pad, im.height), 255)
    canvas.paste(im, (pad, 0))
    draw = ImageDraw.Draw(canvas)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 44)
    except OSError:
        font = ImageFont.load_default()
    for k, (y0, y1) in enumerate(staves, 1):
        draw.text((8, (y0 + y1) / 2 - 24), str(k), fill=0, font=font)
    canvas.save(out)
    os.remove(f"{raw}.png")
    meta.write_text(json.dumps({"staves": len(staves)}))
    return out, len(staves)


def movement_pages(score):
    return [int(p) for p in score["pageTurns"] if p != "end"]


def cmd_pages(args):
    folder, _, _ = movement_files(args.slug, args.mvt)
    score = json.loads((folder / "score-map.json").read_text())
    for page in pages_wanted(score, args.pages):
        path, n = numbered_page(args.slug, page, args.offset)
        print(f"p{page}: {n} staves  {path.relative_to(ROOT)}")


def pages_wanted(score, spec):
    pages = movement_pages(score)
    if spec:
        a, _, b = spec.partition("-")
        pages = [p for p in pages if int(a) <= p <= int(b or a)]
    return pages


# ---------- model reading ----------

def api_key(env_file):
    if os.environ.get("OPENROUTER_API_KEY"):
        return os.environ["OPENROUTER_API_KEY"]
    if env_file:
        for line in Path(env_file).read_text().splitlines():
            if line.startswith("API_KEY="):
                return line.split("=", 1)[1].strip().strip('"')
    sys.exit("set OPENROUTER_API_KEY or pass --env-file")


def read_page(args, key, work, info, page):
    out = ROOT / ".work" / args.slug / "read" / args.mvt / f"p{page}.json"
    if out.exists():
        return None
    out.parent.mkdir(parents=True, exist_ok=True)
    img, n = numbered_page(args.slug, page, args.offset)
    prompt = PROMPT.format(page=page, work=f"{work['composer']}, {work['work']}", movement=info["movement"],
                           n=n, seats=", ".join(SEATS))
    b64 = base64.b64encode(img.read_bytes()).decode()
    body = {"model": args.model, "max_tokens": 16000, "reasoning": {"effort": args.effort},
            "response_format": {"type": "json_schema", "json_schema": SCHEMA},
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}}]}]}
    t0 = time.time()
    for attempt in range(3):
        try:
            req = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", json.dumps(body).encode(),
                                         {"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
            d = json.load(urllib.request.urlopen(req, timeout=600))
            text = d["choices"][0]["message"].get("content") or ""
            doc = json.loads(re.search(r"\{.*\}", text, re.S).group(0))
            break
        except (urllib.error.URLError, AttributeError, KeyError, json.JSONDecodeError) as e:
            err = e
    else:
        return f"p{page}: failed ({err!r})"
    u = d.get("usage", {})
    cost = (u.get("cost_details") or {}).get("upstream_inference_cost") if u.get("is_byok") else u.get("cost")
    doc = {"page": page, "model": args.model, "byok": u.get("is_byok"), "cost": cost,
           "secs": round(time.time() - t0, 1), **doc}
    out.write_text(json.dumps(doc, indent=1))
    return f"p{page}: {len(doc['systems'])} system(s), ${cost or 0:.3f}, {doc['secs']}s"


def cmd_read(args):
    folder, work, info = movement_files(args.slug, args.mvt)
    score = json.loads((folder / "score-map.json").read_text())
    key = api_key(args.env_file)
    pages = pages_wanted(score, args.pages)
    for page in pages:  # render first (pdftoppm is quick; keeps the threads to the network)
        numbered_page(args.slug, page, args.offset)
    with cf.ThreadPoolExecutor(args.jobs) as ex:
        for line in ex.map(lambda p: read_page(args, key, work, info, p), pages):
            if line:
                print(line, flush=True)


# ---------- draft the melody record ----------

def page_segments(doc):
    """A page reading -> [(start, end, seats)] in hundredths of the page's bars."""
    systems = doc["systems"]
    total = sum(max(s["bars"], 1) for s in systems)
    out, before = [], 0
    for s in systems:
        bars = max(s["bars"], 1)
        per_bar = [set() for _ in range(bars)]
        for st in s["staff"]:
            if st.get("melody") and st.get("seat") in SEATS:
                mb = st.get("melody_bars")
                a, b = (mb[0], mb[-1]) if mb else (1, bars)
                for i in range(max(a, 1) - 1, min(b, bars)):
                    per_bar[i].add(st["seat"])
        # fold changes shorter than MIN_BARS into the stretch before them
        runs = []
        for i, seats in enumerate(per_bar):
            if runs and runs[-1][2] == seats:
                runs[-1][1] = i + 1
            else:
                runs.append([i, i + 1, seats])
        merged = []
        for r in runs:
            if merged and (r[1] - r[0] < MIN_BARS or merged[-1][2] == r[2]):
                merged[-1][1] = r[1]
            else:
                merged.append(r)
        for a, b, seats in merged:
            out.append((round(100 * (before + a) / total), round(100 * (before + b) / total), seats))
        before += bars
    return out


def page_plays(doc):
    return {st["seat"] for s in doc["systems"] for st in s["staff"] if st.get("plays") and st.get("seat") in SEATS}


def cmd_draft(args):
    folder, _, _ = movement_files(args.slug, args.mvt)
    path = folder / "score-map.json"
    score = json.loads(path.read_text())
    marks, turns = score["marks"], score["pageTurns"]
    pages = movement_pages(score)
    read_dir = ROOT / ".work" / args.slug / "read" / args.mvt
    order = [p for p in turns]
    melody, new_marks, notes = [], {}, []
    for page in pages:
        f = read_dir / f"p{page}.json"
        if not f.exists():
            notes.append(f"p{page}: not read; melody carried over from the page before")
            continue
        doc = json.loads(f.read_text())
        i = order.index(str(page))
        t0 = turns[str(page)]
        t1 = turns[order[i + 1]] if i + 1 < len(order) else marks["end"]["t"]
        for a, b, seats in page_segments(doc):
            if a == 0:
                point = f"p{page}"
            else:
                point = f"p{page}.{a:02d}"
                if point not in marks:
                    new_marks[point] = {"t": round(t0 + (t1 - t0) * a / 100, 2), "page": page}
            names = " ".join(s for s in SEATS if s in seats)
            if melody and melody[-1][1] == names and a != 0:
                continue
            melody.append([point, names])
        # compare with parts on this page (union over the page)
        logged = set()
        for pt, seats in score.get("parts", []):
            on_page = pt == f"p{page}" or pt.startswith(f"p{page}.") or marks.get(pt, {}).get("page") == page
            if on_page:
                logged |= set(seats.split())
        read = page_plays(doc)
        if read != logged and logged:
            extra, missing = sorted(read - logged), sorted(logged - read)
            notes.append(f"p{page}: reader hears " + ", ".join(
                [f"+{s}" for s in extra] + [f"-{s}" for s in missing]) + " compared with parts")
    print(json.dumps(melody, indent=0))
    print(f"\n{len(melody)} melody entries, {len(new_marks)} new marks")
    for n in notes:
        print("  " + n)
    if args.write:
        merged = dict(marks)
        merged.update(new_marks)
        score["marks"] = dict(sorted(merged.items(), key=lambda kv: (kv[1]["t"], list(marks).index(kv[0])
                                                                   if kv[0] in marks else 0)))
        if "end" in score["marks"]:  # keep end last
            score["marks"]["end"] = score["marks"].pop("end")
        score["melody"] = melody
        out = {}
        for k in score:  # put melody right after parts
            out[k] = score[k]
            if k == "parts":
                out["melody"] = melody
        path.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n")
        print(f"wrote {path.relative_to(ROOT)}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("pages", "read", "draft"):
        p = sub.add_parser(name)
        p.add_argument("slug")
        p.add_argument("mvt")
        p.add_argument("--pages", help="printed page range, e.g. 12-20")
        p.add_argument("--offset", type=int, default=0, help="PDF page = printed page + offset")
    sub.choices["read"].add_argument("--model", default=MODEL)
    sub.choices["read"].add_argument("--effort", default="medium", help="reasoning effort (keeps replies from running out)")
    sub.choices["read"].add_argument("--env-file")
    sub.choices["read"].add_argument("--jobs", type=int, default=6)
    sub.choices["draft"].add_argument("--write", action="store_true")
    args = ap.parse_args()
    {"pages": cmd_pages, "read": cmd_read, "draft": cmd_draft}[args.cmd](args)


if __name__ == "__main__":
    main()
