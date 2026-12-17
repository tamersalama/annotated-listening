"""Validate and compile annotated pieces.

    python3 tools/build.py              # every piece in pieces/
    python3 tools/build.py scheherazade # one piece
    python3 tools/build.py --check      # fail if outputs are stale (no writes)

Reads   pieces/<slug>/work.json and pieces/<slug>/<mvt>/{score-map.json,cues.json}
Writes  <slug>/data.js (window.PIECE) and <slug>/index.html (from player/template.html)
"""
import argparse
import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PIECES = ROOT / "pieces"
TEMPLATE = ROOT / "player" / "template.html"

SCHEMA = "antar-annotation-mvp/v1"
# One orchestra map for every piece. Doublings share a seat: piccolo -> flutes,
# cor anglais -> oboes, bass clarinet -> clarinets, contrabassoon -> bassoons,
# tuba -> trombones, solo violin -> violins1, snare/cymbals/tam-tam/etc. -> percussion.
SEATS = {
    "flutes", "oboes", "clarinets", "bassoons",
    "horns", "trumpets", "trombones",
    "timpani", "percussion", "harp",
    "violins1", "violins2", "violas", "cellos", "basses",
}
KINDS = {"story", "theme", "tip", "instrument", "form", "craft", "context"}
ROLES = {"melody", "accompaniment", "bass", "colour", "accent"}


def load(path):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        sys.exit(f"missing file: {path.relative_to(ROOT)}")
    except json.JSONDecodeError as e:
        sys.exit(f"{path.relative_to(ROOT)}: invalid JSON: {e}")


def mmss(sec):
    sec = int(sec)
    return f"{sec // 60}:{sec % 60:02d}"


SEAT_ORDER = ["flutes", "oboes", "clarinets", "bassoons", "horns", "trumpets", "trombones",
              "timpani", "percussion", "harp", "violins1", "violins2", "violas", "cellos", "basses"]
PLAYING = 0.5    # a section playing for this share of a cue must be lit
SILENT_MIN = 6.0  # a lit section playing under 5% of a cue this long is an error
SILENT_SHARE = 0.05


def parts_timeline(score, err):
    """score-map "parts" -> [(t0, t1, seats)] in movement seconds.

    parts: {"<page>": [[fraction, "seat seat ..."], ...]}: from that point down the
    page (0 = top, 0.5 = halfway through the page's bars) those sections have notes.
    Score position maps to time through anchors: every page turn, plus every mark that
    says where it sits on its page ("pos", 0-1). Between anchors time is spread evenly,
    so give "pos" to marks after a cadenza, fermata or big ritardando."""
    turns = sorted((v, k) for k, v in score.get("pageTurns", {}).items() if k != "end")
    end = score.get("pageTurns", {}).get("end")
    anchors = [(int(k), t) for t, k in turns]
    anchors.append((int(turns[-1][1]) + 1, end))
    for name, m in score["marks"].items():
        if "pos" in m:
            if not 0 <= m["pos"] < 1:
                err(f"mark {name}: pos must be 0-1")
            anchors.append((m["page"] + m["pos"], m["t"]))
    anchors.sort()
    for (p0, t0), (p1, t1) in zip(anchors, anchors[1:]):
        if t1 < t0:
            err(f"parts: mark positions out of order near page {p0:g} ({t0}s > {t1}s)")

    def time_at(pos):
        for (p0, t0), (p1, t1) in zip(anchors, anchors[1:]):
            if p0 <= pos <= p1:
                return t0 if p1 == p0 else t0 + (pos - p0) / (p1 - p0) * (t1 - t0)
        return end

    parts = score["parts"]
    out = []
    for _, page in turns:
        segs = parts.get(page)
        if segs is None:
            err(f"parts: no entry for page {page}")
            continue
        for j, (frac, seats) in enumerate(segs):
            names = set(seats.split())
            for s in names - SEATS:
                err(f"parts: page {page}: unknown seat {s!r}")
            nxt = segs[j + 1][0] if j + 1 < len(segs) else 1.0
            if not 0 <= frac < nxt <= 1:
                err(f"parts: page {page}: fractions must rise from 0 to below 1")
            out.append((time_at(int(page) + frac), time_at(int(page) + nxt), names))
    return out


def check_seats(timeline, cid, c, start, end, err):
    """Compare a cue's lit seats with what the score says is playing."""
    if end <= start:
        return
    share = dict.fromkeys(SEAT_ORDER, 0.0)
    for t0, t1, seats in timeline:
        overlap = min(end, t1) - max(start, t0)
        if overlap > 0:
            for s in seats & SEATS:
                share[s] += overlap / (end - start)
    lit = {s for ins in c.get("instruments", []) for s in ins.get("seats", [])}
    unlit_ok = set(c.get("unlit", []))
    if "all" in lit:
        resting = [s for s in SEAT_ORDER if share[s] < 0.2]
        if resting:
            err(f"{cid}: seat 'all' but the score has {', '.join(resting)} resting; list the seats that play")
        return
    missing = [s for s in SEAT_ORDER if s not in lit and s not in unlit_ok and share[s] >= PLAYING]
    if missing:
        err(f"{cid}: score has {', '.join(f'{s} ({share[s]:.0%})' for s in missing)} playing but not lit; "
            f"add them (prominence 1 if they accompany) or list them in 'unlit'")
    if end - start >= SILENT_MIN:
        silent = [s for s in SEAT_ORDER if s in lit and share[s] < SILENT_SHARE]
        if silent:
            err(f"{cid}: {', '.join(silent)} lit but (almost) silent in the score for this cue")


def compile_movement(work, mvt, errors):
    folder = PIECES / work["slug"] / mvt["dir"]
    where = f"{work['slug']}/{mvt['dir']}"
    score = load(folder / "score-map.json")
    marks = score["marks"]

    def err(msg):
        errors.append(f"{where}: {msg}")

    def t(mark, offset=0.0):
        if mark not in marks:
            err(f"unknown mark {mark!r}")
            return 0.0
        return round(marks[mark]["t"] + offset, 1)

    # --- score map sanity ---
    if "start" not in marks or "end" not in marks:
        err("score-map marks need 'start' and 'end'")
        return None
    prev = None
    for name, m in marks.items():
        if prev is not None and m["t"] < marks[prev]["t"]:
            err(f"mark {name} ({m['t']}) is earlier than {prev} ({marks[prev]['t']}); list marks in time order")
        prev = name
    turns = sorted((v, k) for k, v in score.get("pageTurns", {}).items())
    for name, m in marks.items():
        on = [k for v, k in turns if v <= m["t"]]
        if on and on[-1] not in (str(m.get("page")), "end") and name != "end":
            print(f"  warning: {where}: mark {name} at {m['t']}s says page {m.get('page')}, page turns say {on[-1]}")

    tacet = [(set(r["seats"]), t(r["from"]), r["from"]) for r in mvt.get("tacet", [])]
    if not (folder / "cues.json").exists():
        print(f"  note: {where}: score map checked; no cues.json yet, movement left out of the page")
        return None
    src = load(folder / "cues.json")

    source_urls = {s["url"] for s in work.get("sources", [])}
    if "parts" in score:
        timeline = parts_timeline(score, err)
    else:
        timeline = None
        print(f"  warning: {where}: score map has no 'parts'; seat check skipped")

    # --- cues ---
    cues = []
    for i, c in enumerate(src["cues"], 1):
        cid = f"c{i:02d}"
        start, end = t(c["from"], c.get("fromOffset", 0)), t(c["to"], c.get("toOffset", 0))
        if end <= start:
            err(f"{cid}: end {end} <= start {start}")
        if cues and start < cues[-1]["end"]:
            err(f"{cid}: starts at {start}, before {cues[-1]['id']} ends ({cues[-1]['end']})")
        elif cues and start > cues[-1]["end"]:
            print(f"  warning: {where}: gap {cues[-1]['end']}–{start} before {cid}")
        if c.get("kind") not in KINDS:
            err(f"{cid}: kind {c.get('kind')!r} not in {sorted(KINDS)}")
        if not c.get("caption"):
            err(f"{cid}: empty caption")
        if c.get("kind") == "context" and not c.get("source"):
            err(f"{cid}: context cues need a 'source' (a url from work.json sources)")
        if c.get("source") and c["source"] not in source_urls:
            err(f"{cid}: source {c['source']!r} is not in work.json sources")
        replay = None
        if c.get("replay"):
            r = c["replay"]
            replay = {"from": t(r["from"], r.get("fromOffset", 0)), "to": t(r["to"], r.get("toOffset", 0))}
        for ins in c.get("instruments", []):
            if ins.get("role") not in ROLES:
                err(f"{cid}: {ins.get('name')}: role {ins.get('role')!r} not in {sorted(ROLES)}")
            for s in ins.get("seats", []):
                if s != "all" and s not in SEATS:
                    err(f"{cid}: unknown seat {s!r} (seats: {', '.join(sorted(SEATS))})")
                for seats, from_t, from_mark in tacet:
                    if s in seats and start >= from_t:
                        err(f"{cid}: {s} named after they go tacet at {from_mark}")
        for s in c.get("unlit", []):
            if s not in SEATS:
                err(f"{cid}: unlit: unknown seat {s!r}")
        if timeline is not None:
            check_seats(timeline, cid, c, start, end, err)
        cues.append({
            "id": cid,
            "start": start,
            "end": end,
            "score": {"mark": c["from"], "page": marks.get(c["from"], {}).get("page")},
            "kind": c.get("kind"),
            "caption": c.get("caption"),
            "note": c.get("note", ""),
            "replay": replay,
            "interpretation": bool(c.get("interpretation")),
            "instruments": c.get("instruments", []),
        })
        if c.get("source"):
            cues[-1]["source"] = c["source"]

    # --- story ---
    story = src.get("story", {})
    chapters = [dict(ch, id=f"ch{i}", start=t(ch["from"]), end=t(ch["to"]),
                     score={"mark": ch["from"], "page": marks.get(ch["from"], {}).get("page")})
                for i, ch in enumerate(story.get("chapters", []), 1)]
    for a, b in zip(chapters, chapters[1:]):
        if a["end"] != b["start"]:
            err(f"chapter gap/overlap: {a['title']!r} ends {a['end']}, {b['title']!r} starts {b['start']}")

    start_s = score["video"]["movementStartSeconds"]
    label = mvt["label"]
    perf = work["video"].get("performers", "")
    name = f"{work['composerShort']} — {work['shortTitle']}" + (f", {label}" if label else "")
    return {
        "schema": SCHEMA,
        "work": work["work"],
        "composer": work["composer"],
        "movement": mvt["movement"],
        "movementTitle": mvt["title"],
        "reference": {
            "videoId": mvt.get("videoId", work["video"]["videoId"]),
            "label": work["video"]["label"],
            "movementStartSeconds": start_s,
            "movementStartLabel": f"{int(start_s // 60)}:{start_s % 60:04.1f}",
            "movementDurationSeconds": marks["end"]["t"],
            "note": "Timings derived from score page turns in the video and rehearsal letters (±2 s). " + score["edition"],
        },
        "themes": work["themes"],
        "cues": cues,
        "replayPrompts": [
            {"label": r["label"], "from": t(r["from"], r.get("fromOffset", 0)), "to": t(r["to"], r.get("toOffset", 0))}
            for r in src.get("replayPrompts", [])
        ],
        "sources": work["sources"],
        "story": {"intro": story.get("intro"), "chapters": chapters},
        "page": {
            "label": label,
            "heading": (f'<span class="composer">{html.escape(work["composerShort"])}'
                        f'<span class="separator"> — </span></span><cite>{html.escape(work["shortTitle"])}</cite>'
                        + (f', <span class="movement-label">{html.escape(label)}</span>' if label else "")),
            "sub": f"“{mvt['title']}.” A listener’s guide, timed to the music.",
            "frameTitle": name + (f" · {perf}" if perf else ""),
            "iframeTitle": name + (f" ({perf.replace(' · ', ' / ')})" if perf else ""),
            "loadingNote": f"{label or 'The piece'} begins at {mmss(start_s)} in the video.",
            "startNote": f"{label or 'The piece'} starts at {mmss(start_s)}",
        },
    }


def render_page(work, movements):
    first = movements[0]
    page = work["page"]
    dur = first["reference"]["movementDurationSeconds"]
    fill = {
        "slug": work["slug"],
        "title": page["title"],
        "description": page["description"],
        "url": page["url"],
        "ogTitle": page["ogTitle"],
        "ogImage": page.get("ogImage", ""),
        "ogImageAlt": page.get("ogImageAlt", ""),
        "heading": first["page"]["heading"],
        "sub": first["page"]["sub"],
        "frameTitle": first["page"]["frameTitle"],
        "iframeTitle": first["page"]["iframeTitle"],
        "loadingNote": first["page"]["loadingNote"],
        "startNote": first["page"]["startNote"],
        "duration": mmss(dur),
        "durationMax": str(round(dur)),
        "credit": work["video"].get("credit", ""),
        "footer": page["footer"],
    }
    raw = {"heading", "credit", "footer"}  # trusted HTML from work.json
    text = TEMPLATE.read_text()
    for key, val in fill.items():
        text = text.replace("{{" + key + "}}", val if key in raw else html.escape(val, quote=True))
    left = re.findall(r"{{\w+}}", text)
    if left:
        sys.exit(f"template placeholders not filled: {sorted(set(left))}")
    return text


def build(slug, check):
    work = load(PIECES / slug / "work.json")
    if work.get("slug") != slug:
        sys.exit(f"pieces/{slug}/work.json: slug is {work.get('slug')!r}, expected {slug!r}")
    errors = []
    movements = [compile_movement(work, m, errors) for m in work["movements"]]
    if errors:
        sys.exit(f"{slug}: validation failed:\n  " + "\n  ".join(errors))
    movements = [m for m in movements if m]
    if not movements:
        print(f"{slug}: valid so far; nothing to publish until a movement has cues.json")
        return

    data = {"slug": slug, "movements": movements}
    outputs = {
        ROOT / slug / "data.js": "/* Generated by tools/build.py from pieces/" + slug + "/ — do not edit. */\n"
                                 "window.PIECE = " + json.dumps(data, ensure_ascii=False, indent=2) + ";\n",
        ROOT / slug / "index.html": render_page(work, movements),
    }
    n = sum(len(m["cues"]) for m in movements)
    stale = [p for p, txt in outputs.items() if not p.exists() or p.read_text() != txt]
    if check:
        if stale:
            sys.exit(f"{slug}: stale output, run tools/build.py: " + ", ".join(str(p.relative_to(ROOT)) for p in stale))
        print(f"{slug}: up to date ({len(movements)} movement(s), {n} cues)")
        return
    for p, txt in outputs.items():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(txt)
    print(f"{slug}: built {len(movements)} movement(s), {n} cues")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slugs", nargs="*", help="pieces to build (default: all)")
    ap.add_argument("--check", action="store_true", help="validate and compare, write nothing")
    args = ap.parse_args()
    slugs = args.slugs or sorted(p.parent.name for p in PIECES.glob("*/work.json"))
    template_seats = set(re.findall(r'data-seat="([a-z0-9]+)"', TEMPLATE.read_text()))
    if template_seats != SEATS:
        sys.exit(f"player/template.html seats {sorted(template_seats)} != SEATS {sorted(SEATS)}")
    for slug in slugs:
        build(slug, args.check)


if __name__ == "__main__":
    main()
