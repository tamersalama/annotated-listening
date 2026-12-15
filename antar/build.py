"""Build antar-mvt4.annotations.json + annotations.js from score-map.json and cues.source.json.

Run:  uv run --no-project --python 3.12 build.py
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).parent
score = json.loads((ROOT / "score-map.json").read_text())
src = json.loads((ROOT / "cues.source.json").read_text())
out_path = ROOT / "antar-mvt4.annotations.json"
base = json.loads(out_path.read_text())

marks = score["marks"]
KNOWN_SEATS = set(re.findall(r'data-seat="([a-z0-9]+)"', (ROOT / "index.html").read_text())) | {"all"}
LOW_STRINGS_TACET_FROM = marks["N2"]["t"]  # score: cellos & basses "tacet al fine"


def t(mark, offset=0.0):
    if mark not in marks:
        sys.exit(f"unknown mark {mark!r}")
    return round(marks[mark]["t"] + offset, 1)


errors = []
cues = []
for i, c in enumerate(src["cues"], 1):
    start, end = t(c["from"], c.get("fromOffset", 0)), t(c["to"], c.get("toOffset", 0))
    if end <= start:
        errors.append(f"c{i:02d}: end {end} <= start {start}")
    replay = None
    if c.get("replay"):
        r = c["replay"]
        replay = {"from": t(r["from"], r.get("fromOffset", 0)), "to": t(r["to"], r.get("toOffset", 0))}
    for ins in c["instruments"]:
        for s in ins["seats"]:
            if s not in KNOWN_SEATS:
                errors.append(f"c{i:02d}: unknown seat {s!r}")
            if s in ("cellos", "basses") and start >= LOW_STRINGS_TACET_FROM:
                errors.append(f"c{i:02d}: {s} named after 'tacet al fine'")
    m = marks[c["from"]]
    cues.append({
        "id": f"c{i:02d}",
        "start": start,
        "end": end,
        "score": {"mark": c["from"], "page": m["page"]},
        "kind": c["kind"],
        "caption": c["caption"],
        "note": c["note"],
        "replay": replay,
        "interpretation": bool(c.get("interpretation")),
        "instruments": c["instruments"],
    })

if errors:
    sys.exit("Validation failed:\n  " + "\n  ".join(errors))

v = score["video"]
start_s = v["movementStartSeconds"]
base["reference"].update({
    "movementStartSeconds": start_s,
    "movementStartLabel": f"{int(start_s // 60)}:{start_s % 60:04.1f}",
    "movementDurationSeconds": marks["end"]["t"],
    "note": "Timings derived from score page turns in the video and rehearsal letters (±2 s). " + score["edition"],
})
base["cues"] = cues
story = src["story"]
base["story"] = {
    "intro": story["intro"],
    "chapters": [dict(ch, id=f"ch{i}", start=t(ch["from"]), end=t(ch["to"]),
                      score={"mark": ch["from"], "page": marks[ch["from"]]["page"]})
                 for i, ch in enumerate(story["chapters"], 1)],
}
for a, b in zip(base["story"]["chapters"], base["story"]["chapters"][1:]):
    if a["end"] != b["start"]:
        sys.exit(f"chapter gap/overlap: {a['title']} -> {b['title']}")
base["replayPrompts"] = [
    {"label": r["label"], "from": t(r["from"], r.get("fromOffset", 0)), "to": t(r["to"], r.get("toOffset", 0))}
    for r in src["replayPrompts"]
]
imslp = {"label": "IMSLP: Symphony No.2, Op.9 — full score (1875 revision)",
         "url": "https://imslp.org/wiki/Symphony_No.2,_Op.9_(Rimsky-Korsakov,_Nikolay)"}
if imslp["url"] not in {s["url"] for s in base["sources"]}:
    base["sources"].insert(0, imslp)

text = json.dumps(base, ensure_ascii=False, indent=2)
out_path.write_text(text + "\n")
(ROOT / "annotations.js").write_text(
    "/* Auto-generated from antar-mvt4.annotations.json by build.py */\nwindow.ANTAR_MVP = " + text + ";\n")
print(f"OK: {len(cues)} cues, movement {start_s}s + {marks['end']['t']}s")
