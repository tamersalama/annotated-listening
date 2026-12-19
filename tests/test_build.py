"""Tests for tools/build.py. Run: python3 -m unittest discover -s tests"""
import copy
import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("build", REPO / "tools" / "build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)

WORK = {
    "slug": "mini", "composer": "A Composer", "composerShort": "Composer",
    "work": "Mini Work", "shortTitle": "Mini",
    "video": {"videoId": "vid", "label": "Band · score video", "performers": "Band", "credit": "Video"},
    "page": {"title": "Mini", "description": "d", "url": "u", "ogTitle": "o", "footer": "f"},
    "themes": [{"name": "T", "color": "#fff", "description": "x"}],
    "sources": [],
    "movements": [{"dir": "mvt1", "label": "Movement I", "movement": "I. Allegro", "title": "Fast",
                   "tacet": [{"seats": ["basses"], "from": "B"}]}],
}
SCORE = {
    "edition": "Ed.", "video": {"videoId": "vid", "movementStartSeconds": 10.0},
    "pageTurns": {"1": 0.0, "2": 20.0},
    "marks": {"start": {"t": 0.0, "page": 1}, "A": {"t": 10.0, "page": 1},
              "B": {"t": 20.0, "page": 2}, "end": {"t": 40.0, "page": 2}},
}
INS = [{"name": "Flutes", "role": "melody", "seats": ["flutes"]}]
CUES = {
    "replayPrompts": [{"label": "r", "from": "A", "to": "B"}],
    "cues": [
        {"from": "start", "kind": "story", "caption": "one", "instruments": INS, "interpretation": True},
        {"from": "A", "kind": "theme", "caption": "two", "instruments": INS},
        {"from": "B", "kind": "tip", "caption": "three", "instruments": INS},
    ],
    "story": {"intro": None, "chapters": [{"title": "x", "from": "start", "text": "t"},
                                         {"title": "y", "from": "B", "text": "t"}]},
}


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        saved = (build.ROOT, build.PIECES)
        build.ROOT, build.PIECES = self.tmp, self.tmp / "pieces"

        def restore():
            build.ROOT, build.PIECES = saved
        self.addCleanup(restore)
        self.write(WORK, SCORE, CUES)

    def write(self, work, score, cues):
        d = self.tmp / "pieces" / "mini" / "mvt1"
        d.mkdir(parents=True, exist_ok=True)
        (d.parent / "work.json").write_text(json.dumps(work))
        (d / "score-map.json").write_text(json.dumps(score))
        (d / "cues.json").write_text(json.dumps(cues))

    def compiled(self):
        js = (self.tmp / "mini" / "data.js").read_text()
        return json.loads(js[js.index("=") + 1:].rstrip().rstrip(";"))

    def assert_fails(self, cues, text):
        self.write(WORK, SCORE, cues)
        with self.assertRaises(SystemExit) as cm:
            build.build("mini", check=False)
        self.assertIn(text, str(cm.exception))

    def test_builds_and_check_is_clean(self):
        build.build("mini", check=False)
        m = self.compiled()["movements"][0]
        self.assertEqual([(c["start"], c["end"]) for c in m["cues"]], [(0.0, 10.0), (10.0, 20.0), (20.0, 40.0)])
        self.assertEqual([(ch["start"], ch["end"]) for ch in m["story"]["chapters"]], [(0.0, 20.0), (20.0, 40.0)])
        self.assertEqual([c["interpretation"] for c in m["cues"]], [True, False, False])
        self.assertEqual(self.compiled()["themes"][0]["name"], "T")
        self.assertEqual(m["reference"]["movementStartSeconds"], 10.0)
        self.assertEqual(m["cues"][1]["score"], {"mark": "A", "page": 1})
        page = (self.tmp / "mini" / "index.html").read_text()
        self.assertNotIn("{{", page)
        build.build("mini", check=True)  # no SystemExit

    def test_unknown_seat(self):
        cues = copy.deepcopy(CUES)
        cues["cues"][0]["instruments"][0]["seats"] = ["piccolo"]
        self.assert_fails(cues, "unknown seat 'piccolo'")

    def test_cues_in_time_order(self):
        cues = copy.deepcopy(CUES)
        cues["cues"][1]["from"] = "start"
        self.assert_fails(cues, "c01: starts at 0.0, not before the next cue")

    def test_tacet(self):
        cues = copy.deepcopy(CUES)
        cues["cues"][2]["instruments"] = [{"name": "Basses", "role": "bass", "seats": ["basses"]}]
        self.assert_fails(cues, "basses named after they go tacet at B")

    def test_context_needs_listed_source(self):
        cues = copy.deepcopy(CUES)
        cues["cues"][1]["kind"] = "context"
        self.assert_fails(cues, "context cues need a 'source'")
        cues["cues"][1]["source"] = "https://not-listed.example"
        self.assert_fails(cues, "is not in work.json sources")

    def test_context_with_source_builds(self):
        work = copy.deepcopy(WORK)
        work["sources"] = [{"label": "Note", "url": "https://ok.example"}]
        cues = copy.deepcopy(CUES)
        cues["cues"][1].update(kind="context", source="https://ok.example")
        self.write(work, SCORE, cues)
        build.build("mini", check=False)
        c = self.compiled()["movements"][0]["cues"]
        self.assertEqual(c[1]["source"], "https://ok.example")
        self.assertNotIn("source", c[0])

    def score_with_parts(self, parts):
        score = copy.deepcopy(SCORE)
        score["parts"] = parts
        return score

    def test_seat_check_missing_section(self):
        score = self.score_with_parts([["p1", "flutes oboes"], ["p2", "flutes"]])
        self.write(WORK, score, CUES)
        with self.assertRaises(SystemExit) as cm:
            build.build("mini", check=False)
        self.assertIn("c01: score has oboes (100%) playing but not lit", str(cm.exception))
        cues = copy.deepcopy(CUES)
        for c in cues["cues"][:2]:
            c["unlit"] = ["oboes"]
        self.write(WORK, score, cues)
        build.build("mini", check=False)  # 'unlit' accepts it

    def test_seat_check_silent_section(self):
        score = self.score_with_parts([["p1", "flutes"], ["p2", "oboes"]])
        self.write(WORK, score, CUES)
        with self.assertRaises(SystemExit) as cm:
            build.build("mini", check=False)
        self.assertIn("c03: flutes lit but (almost) silent in the score", str(cm.exception))

    def test_seat_check_all_with_resting(self):
        score = self.score_with_parts([["p1", "flutes"], ["p2", "flutes"]])
        cues = copy.deepcopy(CUES)
        cues["cues"][0]["instruments"] = [{"name": "Tutti", "role": "melody", "seats": ["all"]}]
        self.write(WORK, score, cues)
        with self.assertRaises(SystemExit) as cm:
            build.build("mini", check=False)
        self.assertIn("c01: seat 'all' but the score has oboes", str(cm.exception))

    def test_seat_check_change_at_mark(self):
        # flutes stop at mark A (t=10, mid page 1): cue A->B must not light them
        score = self.score_with_parts([["p1", "flutes"], ["A", "oboes"], ["p2", "flutes"]])
        cues = copy.deepcopy(CUES)
        cues["cues"][1]["instruments"] = [{"name": "Oboes", "role": "melody", "seats": ["oboes"]}]
        self.write(WORK, score, cues)
        build.build("mini", check=False)

    def test_parts_need_known_points_every_page_and_order(self):
        cues = copy.deepcopy(CUES)
        for c in cues["cues"][1:]:
            c["instruments"] = [{"name": "Oboes", "role": "melody", "seats": ["oboes"]}]
        for parts, text in [
            ([["p1", "flutes"], ["Q", "oboes"], ["p2", "oboes"]], "'Q' is neither a mark nor a page turn"),
            ([["p1", "flutes"], ["A", "oboes"]], "no entry for page 2"),
            ([["p1", "flutes"], ["p2", "oboes"], ["A", "oboes"]], "list points in time order"),
        ]:
            self.write(WORK, self.score_with_parts(parts), cues)
            with self.assertRaises(SystemExit) as cm:
                build.build("mini", check=False)
            self.assertIn(text, str(cm.exception))

    def melody_score(self, melody):
        score = self.score_with_parts([["p1", "flutes oboes"], ["p2", "flutes oboes"]])
        score["melody"] = melody
        return score

    def cues_with(self, *instrument_lists):
        cues = copy.deepcopy(CUES)
        for c, ins in zip(cues["cues"], instrument_lists):
            c["instruments"] = ins
        return cues

    def test_melody_matches_cues(self):
        acc = {"name": "Oboes", "role": "accompaniment", "seats": ["oboes"]}
        mel = {"name": "Oboes", "role": "melody", "seats": ["oboes"]}
        cues = self.cues_with([INS[0], acc], [INS[0], acc], [INS[0], acc])
        self.write(WORK, self.melody_score([["p1", "flutes"]]), cues)
        build.build("mini", check=False)
        # the tune moves to the oboes at B, but cue 3 still calls them accompaniment
        self.write(WORK, self.melody_score([["p1", "flutes"], ["B", "oboes"]]), cues)
        with self.assertRaises(SystemExit) as cm:
            build.build("mini", check=False)
        self.assertIn("c03: the melody record gives oboes (100%) the tune", str(cm.exception))
        self.assertIn("c03: flutes (0%) marked melody", str(cm.exception))
        cues = self.cues_with([INS[0], acc], [INS[0], acc], [dict(INS[0], role="colour"), mel])
        self.write(WORK, self.melody_score([["p1", "flutes"], ["B", "oboes"]]), cues)
        build.build("mini", check=False)

    def test_melody_none_and_resting(self):
        acc = {"name": "Flutes", "role": "accompaniment", "seats": ["flutes"]}
        both = {"name": "Oboes", "role": "accompaniment", "seats": ["oboes"]}
        self.write(WORK, self.melody_score([["p1", ""]]), self.cues_with([acc, both], [acc, both], [acc, both]))
        build.build("mini", check=False)  # no tune anywhere: nothing marked melody is fine
        score = self.melody_score([["p1", "flutes"], ["A", "basses"]])
        self.write(WORK, score, CUES)
        with self.assertRaises(SystemExit) as cm:
            build.build("mini", check=False)
        self.assertIn("melody: A: basses carry the tune but parts has them resting", str(cm.exception))

    def test_chapters_in_time_order(self):
        cues = copy.deepcopy(CUES)
        cues["story"]["chapters"][1]["from"] = "start"
        self.assert_fails(cues, "chapter 'x' starts at 0.0, not before the next one")

    def test_movement_without_cues_is_skipped(self):
        (self.tmp / "pieces" / "mini" / "mvt1" / "cues.json").unlink()
        build.build("mini", check=False)
        self.assertFalse((self.tmp / "mini" / "data.js").exists())


class RepoTests(unittest.TestCase):
    def test_template_seats_match(self):
        import re
        seats = set(re.findall(r'data-seat="([a-z0-9]+)"', (REPO / "player" / "template.html").read_text()))
        self.assertEqual(seats, build.SEATS)

    def test_published_pieces_are_current(self):
        for work in sorted((REPO / "pieces").glob("*/work.json")):
            build.build(work.parent.name, check=True)


if __name__ == "__main__":
    unittest.main()
