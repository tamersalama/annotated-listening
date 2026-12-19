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
TUNE_MIN = 0.10   # a seat marked melody must carry the tune for this share of a cue


def point_timeline(score, key, err, every_page=True):
    """score-map "parts" or "melody" -> [(t0, t1, seats)] in movement seconds.

    Both are lists of ["<point>", "seat seat ..."] in score order. A point is a mark name,
    or "p<page>" for the top of a page (its time comes from pageTurns). From that point until
    the next one, those seats apply; the last entry runs to the "end" mark.
    parts: the seats that have notes. Every page in pageTurns needs its own "p<page>" entry,
    so each page is logged. When the players change mid-page, add a mark there.
    melody: the seats carrying the tune (a subset of parts); "" means no tune."""
    marks, turns = score["marks"], score.get("pageTurns", {})

    def time_of(point):
        if point in marks:
            return marks[point]["t"]
        if point.startswith("p") and point[1:] in turns and point[1:] != "end":
            return turns[point[1:]]
        err(f"{key}: {point!r} is neither a mark nor a page turn (p<page>)")
        return None

    entries = score[key]
    if not isinstance(entries, list):
        err(f'{key} must be a list of ["<mark or p<page>>", "<seats>"]')
        return []
    if every_page:
        logged = {pt for pt, _ in entries}
        for page in turns:
            if page != "end" and f"p{page}" not in logged:
                err(f"{key}: no entry for page {page} (add [\"p{page}\", \"<seats>\"])")
    out = []
    times = [time_of(pt) for pt, _ in entries] + [marks["end"]["t"]]
    for j, (pt, seats) in enumerate(entries):
        t0, t1 = times[j], times[j + 1]
        if t0 is None or t1 is None:
            continue
        names = set(seats.split())
        for s in names - SEATS:
            err(f"{key}: {pt}: unknown seat {s!r}")
        if t1 < t0:
            err(f"{key}: {pt} ({t0}s) comes after {entries[j + 1][0] if j + 1 < len(entries) else 'end'} ({t1}s); "
                "list points in time order")
            continue
        out.append((t0, t1, names))
    return out


def parts_timeline(score, err):
    return point_timeline(score, "parts", err)


def shares(timeline, start, end):
    """Share of [start, end) during which each seat is in the timeline."""
    share = dict.fromkeys(SEAT_ORDER, 0.0)
    if end <= start:
        return share
    for t0, t1, seats in timeline:
        overlap = min(end, t1) - max(start, t0)
        if overlap > 0:
            for s in seats & SEATS:
                share[s] += overlap / (end - start)
    return share


def melody_timeline(score, parts, err):
    """The melody record, checked against parts: the tune is only given to sections that play."""
    tune = point_timeline(score, "melody", err, every_page=False)
    if parts is not None:
        for (t0, t1, seats), (pt, _) in zip(tune, score["melody"]):
            playing = shares(parts, t0, t1)
            idle = [s for s in SEAT_ORDER if s in seats and playing[s] < PLAYING]
            if idle and t1 > t0:
                err(f"melody: {pt}: {', '.join(idle)} carry the tune but parts has them resting")
    return tune


def check_melody(tune, cid, c, start, end, err):
    """Compare a cue's melody roles with the melody record.

    A section carrying the tune for half the cue or more must have role melody; a section
    given role melody must carry the tune for at least a tenth of the cue."""
    if end <= start:
        return
    share = shares(tune, start, end)
    melody = {s for ins in c.get("instruments", []) if ins.get("role") == "melody" for s in ins.get("seats", [])}
    if "all" in melody:
        melody = set(SEAT_ORDER)
    unlit_ok = set(c.get("unlit", []))
    missing = [s for s in SEAT_ORDER if share[s] >= PLAYING and s not in melody and s not in unlit_ok]
    if missing:
        err(f"{cid}: the melody record gives {', '.join(f'{s} ({share[s]:.0%})' for s in missing)} the tune "
            "but the cue does not mark them melody")
    if end - start >= SILENT_MIN:
        idle = [s for s in SEAT_ORDER if s in melody and share[s] < TUNE_MIN]
        if idle:
            err(f"{cid}: {', '.join(f'{s} ({share[s]:.0%})' for s in idle)} marked melody but the melody record "
                "barely gives them the tune; use accompaniment, colour, bass or accent")


def check_seats(timeline, cid, c, start, end, err):
    """Compare a cue's lit seats with what the score says is playing."""
    if end <= start:
        return
    share = shares(timeline, start, end)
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
            f"add them (role accompaniment if they accompany) or list them in 'unlit'")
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
        if on and on[-1] != str(m.get("page")) and name != "end":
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
    if "melody" in score:
        tune = melody_timeline(score, timeline, err)
    else:
        tune = None
        print(f"  warning: {where}: score map has no 'melody'; melody check skipped")

    # --- cues: each runs from its own start to the next cue's start (the last to "end") ---
    src_cues = src["cues"]
    starts = [t(c["from"], c.get("fromOffset", 0)) for c in src_cues] + [t("end")]
    cues = []
    for i, c in enumerate(src_cues, 1):
        cid = f"c{i:02d}"
        start, end = starts[i - 1], starts[i]
        if end <= start:
            err(f"{cid}: starts at {start}, not before the next cue ({end}); list cues in time order")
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
        if tune is not None:
            check_melody(tune, cid, c, start, end, err)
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

    # --- story: chapters, like cues, run to the next one's start ---
    story = src.get("story", {})
    src_ch = story.get("chapters", [])
    ch_starts = [t(ch["from"]) for ch in src_ch] + [t("end")]
    chapters = []
    for i, ch in enumerate(src_ch, 1):
        if ch_starts[i] <= ch_starts[i - 1]:
            err(f"chapter {ch['title']!r} starts at {ch_starts[i - 1]}, not before the next one; list chapters in time order")
        chapters.append({"id": f"ch{i}", "title": ch["title"], "text": ch["text"],
                         "start": ch_starts[i - 1], "end": ch_starts[i],
                         "score": {"mark": ch["from"], "page": marks.get(ch["from"], {}).get("page")}})

    start_s = score["video"]["movementStartSeconds"]
    label = mvt["label"]
    perf = work["video"].get("performers", "")
    name = f"{work['composerShort']} — {work['shortTitle']}" + (f", {label}" if label else "")
    return {
        "movement": mvt["movement"],
        "movementTitle": mvt["title"],
        "reference": {
            "videoId": mvt.get("videoId", work["video"]["videoId"]),
            "movementStartSeconds": start_s,
            "movementDurationSeconds": marks["end"]["t"],
        },
        "cues": cues,
        "replayPrompts": [
            {"label": r["label"], "from": t(r["from"], r.get("fromOffset", 0)), "to": t(r["to"], r.get("toOffset", 0))}
            for r in src.get("replayPrompts", [])
        ],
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
    alt = work.get("alternate")
    if alt:
        alt_link = (f'<span class="rec-switch" id="rec-switch">Also: '
                    f'<a href="../{html.escape(alt["slug"], quote=True)}/" rel="alternate">'
                    f'{html.escape(alt.get("label", "another recording"))}</a></span>')
    else:
        alt_link = ""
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
        "alternate": alt_link,
    }
    raw = {"heading", "credit", "footer", "alternate"}  # trusted HTML from work.json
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

    data = {"slug": slug, "themes": work["themes"], "sources": work["sources"], "movements": movements}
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
