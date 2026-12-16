# Role: score-mapper

Turn a score video and the full-score PDF into `pieces/<slug>/<mvt>/score-map.json`
for one movement. Every later time in the piece comes from this file, so accuracy
here matters more than anywhere else.

**You are given:** a slug and a movement folder (e.g. `scheherazade mvt2`).
**You need:** `pieces/<slug>/work.json`, the PDF in `pieces/<slug>/score/`,
ffmpeg and pdftoppm. Look at `pieces/antar/mvt4/score-map.json` for the finished format.

## Steps

1. **Get the video and the scenes** (skip what already exists in `.work/<slug>/`):
   ```bash
   tools/fetch_video.sh <slug> <videoId>
   python3 tools/page_turns.py .work/<slug>/video.mkv            # whole video, or --from/--to
   ```
   `scenes.json` lists each scene change (`t`, seconds in the full video) with a frame image,
   and each silence (gaps between movements).

2. **Find the movement in the video.** Use silences and frames: the movement starts at the
   frame showing its first page and first sound. Record `movementStartSeconds` and
   `movementEndSeconds` (the last sound, before applause or silence).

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

7. **Check.** `python3 tools/build.py <slug>` validates the score map even before cues exist
   (marks in order, each mark's page agrees with the page turns). Then spot-check about
   five marks against the video and fix any that are more than ~2 s off.

## Output

```json
{
  "schema": "antar-score-map/v1",
  "edition": "<publisher, year, IMSLP number>, Movement <n>, pp. <a>–<b>",
  "video": {
    "videoId": "<id>",
    "movementStartSeconds": 0.0,
    "movementEndSeconds": 0.0,
    "method": "Page turns detected in the score video (ffmpeg scene detection). Letter times are interpolated by bar position inside the page, so expect ±2 s."
  },
  "pageTurns": { "<page>": 0.0, "end": 0.0 },
  "marks": {
    "start": { "t": 0.0, "page": 0, "tempo": "", "metre": "", "key": "", "texture": "" },
    "A":     { "t": 0.0, "page": 0, "texture": "" },
    "end":   { "t": 0.0, "page": 0 }
  }
}
```

Finish by reporting: the page range, the number of marks, any page turns you inferred
rather than detected, and any marks you are unsure of.
