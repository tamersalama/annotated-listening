# Role: score-mapper

Turn a score video and the full-score PDF into `pieces/<slug>/<mvt>/score-map.json`
for one movement. Every later time in the piece comes from this file, so accuracy
here matters more than anywhere else.

**You are given:** a slug and a movement folder (e.g. `scheherazade mvt2`).
**You need:** `pieces/<slug>/work.json`, the PDF in `pieces/<slug>/score/`,
ffmpeg, pdftoppm and uv (for `tools/listen.py`). Look at `pieces/antar/mvt4/score-map.json` for the finished format.

## Steps

1. **Get the video and the scenes** (skip what already exists in `.work/<slug>/`):
   ```bash
   tools/fetch_video.sh <slug> <videoId>
   python3 tools/page_turns.py .work/<slug>/video.mkv            # whole video, or --from/--to
   ```
   `scenes.json` lists each scene change (`t`, seconds in the full video) with a frame image,
   and each silence (gaps between movements).

2. **Find the movement in the video.** Use silences and frames: the movement starts at the
   frame showing its first page and first sound. Record `movementStartSeconds`; the
   movement ends at its `end` mark (the last sound, before applause or silence).

3. **Render the score pages** for this movement and note the PDF page range:
   ```bash
   pdftoppm -r 50 -png -f <first> -l <last> pieces/<slug>/score/<file>.pdf .work/<slug>/pages/p
   ```
   Use the page numbers **printed on the score**, not PDF page indexes, if they differ, and
   say which you used in `edition`.

4. **Match frames to pages.** Look at each scene frame and find its page. Build `pageTurns`:
   `{ "<page>": seconds from movement start, …, "end": duration }`. Expect:
   - false hits (title cards, camera cuts, the previous movement's last page): drop them;
   - missed turns (two similar pages): a gap much longer than its neighbours usually hides
     one. Extract a frame in the middle of the gap and check:
     `ffmpeg -v error -ss <t> -i .work/<slug>/video.mkv -frames:v 1 -vf scale=640:-1 x.png`.
   Every page in the range must appear once, in order.

5. **Place the marks.** For each rehearsal letter (and any important event between letters:
   a tempo change, a solo, a climax), find its page and its bar position on that page, and
   interpolate: `t = turn(page) + (bars before it on the page / bars on the page) × page length`.
   Round to 0.1 s. Name marks by the letter (`"C"`); name events between letters
   `<letter>.<short>` (`"D.f"`, `"A.fl"`). Always include `"start"` (t = 0) and `"end"`.
   List marks in time order.

6. **Describe each mark from the score:** `page`, and when they change `tempo`, `metre`, `key`;
   always `texture`: who has the melody, what accompanies, dynamics, anything notable
   (solos, mutes, pizzicato, sections resting). Write it plainly; cue-writers rely on it.
   Note where sections stop for good (e.g. "Cellos and basses tacet al fine"), and add a
   `tacet` rule for the movement in `work.json` if so.

7. **Listen to each mark.** Bar-position times can be several seconds off (a held chord,
   a cadenza or a ritardando is not evenly spread over the page). Check every mark against the
   audio:
   ```bash
   uv run --with librosa python3 tools/listen.py .work/<slug>/video.mkv --marks pieces/<slug>/<mvt>/score-map.json
   ```
   For each mark it prints the three strongest changes in a window around it and a strip of
   loudness, low and high register and attack. Pick the candidate that matches the mark's
   texture: "forte, tutti" = a big rise; "sudden pianissimo" = a big drop; a low brass call =
   low register up; a solo violin or flute = high register up after a breath. Add `--pitch`
   to follow a solo line, and `--from/--to` for any stretch you want to hear in detail.
   Snap the mark to that time. If nothing audible matches (the music flows straight
   through), keep the bar-position time. In `video.method`, list which marks were snapped
   and which were left as estimates. A candidate is only a suggestion: the loudest change
   near a mark is often the event before it (e.g. a swelling chord just before a solo).
   Also add a mark for any event worth its own cue that has no rehearsal letter: a solo
   entry, a cadenza, a crescendo starting, a new chord after a pause. Read every bar of the
   page between two marks for these, including short answers between pauses: cue-writers
   may only start a cue on an event at a mark.

8. **Log who plays on every page (`parts`).** Render the movement's pages at 100 dpi or more
   (`pdftoppm -r 100`) and go down every staff of every page. `parts` is a list, in score
   order, of points and the seats that have notes (not rests) from that point on:
   `["p154", "flutes oboes violins1"]` means from the top of page 154 (its page turn), and
   `["p154.50", "flutes oboes horns violins1"]` from a mark halfway down it. Every page in
   `pageTurns` needs its own `"p<page>"` entry. Where the players change mid-page, name a
   mark: an existing one if it sits there (`["Andantino", "bassoons basses"]`), otherwise
   add one called `p<page>.<nn>`, where `nn` is how far down the page's bars it sits in
   hundredths, e.g. `"p154.50": {"t": 0.0, "page": 154}` halfway down, and time it like
   any mark (by ear where you can). Use the seat names from `AGENTS.md` (doublings share
   a seat). A section holding one long note still counts; a single short stroke at a
   page's edge may be left out. `build.py` uses this to check every cue's lit seats, so it
   must be complete and honest: this is the one place the score's scoring is recorded.

8b. **Log who carries the tune (`melody`).** Same format as `parts`, a list of
   `["<point>", "<seats>"]` in score order, but only the seats carrying the tune, and only
   where it changes; `""` means no tune (held chords, a pause, pure accompaniment). The tune
   is the line a listener follows: include every section doubling it in unison or octaves,
   a unison run shared by several sections, and a passage marked solo that is the only
   moving line. Melody seats must be playing in `parts`.
   `tools/read_score.py` drafts it: `pages` renders the movement's pages with every staff
   numbered; `read` has one vision model read each page (OpenRouter, about $0.05 a page);
   `draft --write` turns the readings into the `melody` list and adds the `p<page>.<nn>`
   marks it needs, timed between the page turns by bar position. A reading can also be
   written by any agent that looks at the numbered pages itself (format in the script's
   docstring). `draft` also lists pages where the reading disagrees with `parts`: look at
   those staves and fix whichever is wrong. Then skim the draft against the pages: an
   accompaniment figure called melody, or a missed doubling, is worth a fix; don't chase
   every bar.

8c. **Cross-check the tune against the recording (`audio_check`).** The melody record is read
   from the score, but a listening model can catch a seat that is really accompaniment or a
   doubled line the reader missed. Run it on the movement's test marks (start, the solos,
   the tutti surges, and any spot where you are unsure):
   ```bash
   python3 tools/audio_check.py --points start,Lento,Cadenza,B.hn,D,M,F.calm,K \
     --env-file <your key file>
   ```
   It cuts a short clip at each mark's time from the recording (the `points.json` file names
   the media; put `media_hint` or `media` there) and asks `qwen/qwen3.8-omni-flash`
   (OpenRouter, ~$0.0002 a clip) which seats carry the tune. Treat a disagreement with the
   record as a question, not a verdict: an ear cannot separate a unison run or a doubling,
   so the model naming only the loudest of those seats is expected. Where the model names a
   different single seat and the score backs it up, fix the record. Then re-run
   `python3 tools/build.py <slug>` so `melody` and the cues still agree.

9. **Check.** `python3 tools/build.py <slug>` validates the score map even before cues exist
   (marks in order, each mark's page agrees with the page turns, `parts` covers every page
   and names only marks and page turns, in time order, and `melody` names only seats that
   `parts` has playing).

## Output

```json
{
  "edition": "<publisher, year, IMSLP number>, Movement <n>, pp. <a>–<b>",
  "video": {
    "videoId": "<id>",
    "movementStartSeconds": 0.0,
    "method": "Page turns from the score video; marks by bar position, then checked by ear (tools/listen.py). Snapped: <marks>. Estimates only (±2 s): <marks>."
  },
  "pageTurns": { "<page>": 0.0 },
  "parts": [
    ["p<page>", "<seats playing from the top of the page>"],
    ["p<page>.50", "<from the mark halfway down>"]
  ],
  "melody": [
    ["p<page>", "<seats carrying the tune>"],
    ["p<page>.40", ""]
  ],
  "marks": {
    "start": { "t": 0.0, "page": 0, "tempo": "", "metre": "", "key": "", "texture": "" },
    "A":     { "t": 0.0, "page": 0, "texture": "" },
    "Recit": { "t": 0.0, "page": 0, "texture": "" },
    "p0.50": { "t": 0.0, "page": 0 },
    "end":   { "t": 0.0, "page": 0 }
  }
}
```

Finish by reporting: the page range, the number of marks, any page turns you inferred
rather than detected, and which marks were snapped by ear and which are still estimates.
