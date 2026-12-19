# Annotated Listening

Static site: a YouTube performance with timed captions, story chapters and an
orchestra map that lights the sections playing. One page per piece, served from
the repo root by GitHub Pages (`/annotated-listening/<slug>/`).

These instructions are for any coding agent (Codex, OpenCode, Claude Code, …).
Role prompts live in `roles/`; to do a role, read that file and follow it.

## Layout

```
pieces/<slug>/work.json            title, video, page text, themes, sources, movements list
pieces/<slug>/<mvt>/score-map.json page turns + rehearsal-letter times and textures
pieces/<slug>/<mvt>/cues.json      cues, story chapters, replay prompts
pieces/<slug>/score/               IMSLP PDF (provided by the owner, not committed)
.work/<slug>/                      downloaded video, frames, scenes.json (not committed)

tools/fetch_video.sh               download the reference video (480p) into .work/
tools/page_turns.py                scene + silence detection → frames and draft times
tools/listen.py                    audio around each mark → snap marks to what you hear
tools/read_score.py                numbered score pages → one vision model → draft melody record
tools/audio_check.py               cross-check the melody record against the recording (listening model)
tools/build.py                     validate + compile → <slug>/data.js, <slug>/index.html

player/                            shared page: template.html, app.js, styles.css, feedback.js
<slug>/                            generated page + data.js (do not edit by hand) + og image
roles/score-mapper.md              role: video + score → score-map.json
roles/cue-writer.md                role: score-map → cues.json
```

`pieces/antar/` is the finished reference example. Read it before writing a new piece.

## Workflow for a new piece

| # | Step | Who |
|---|---|---|
| 0 | Choose the video; put the IMSLP full-score PDF in `pieces/<slug>/score/` | Owner |
| 1 | Write `work.json` (copy Antar's, fill in; `themes` may start empty) | Agent |
| 2 | `roles/score-mapper.md` for each movement | Agent |
| 3 | `roles/cue-writer.md` for each movement (the first one also drafts `themes`) | Agent |
| 4 | `tools/audio_check.py` cross-checks the melody record against the recording; fix disagreements | Agent |
| 5 | `python3 tools/build.py <slug>` until it passes | Agent |
| 6 | Watch it in the player and list fixes | Owner |

Movements are independent after step 1 and can be done in any order or in parallel.
Add the piece to the landing page (`index.html`) when the owner says it is ready.

## Commands

```bash
tools/fetch_video.sh <slug> <videoId>                     # → .work/<slug>/video.mkv
python3 tools/page_turns.py .work/<slug>/video.mkv --from 0:00 --to 45:00
pdftoppm -r 50 -png score/<file>.pdf .work/<slug>/pages/p # page images for matching
uv run --with librosa python3 tools/listen.py .work/<slug>/video.mkv --marks pieces/<slug>/<mvt>/score-map.json
uv run --with numpy --with pillow python3 tools/read_score.py read <slug> <mvt> --offset -1
python3 tools/read_score.py draft <slug> <mvt> [--write]
python3 tools/audio_check.py --points M,F.calm [--env-file ~/.config/opencode/orkey.env]
python3 tools/build.py [<slug>] [--check]
python3 -m unittest discover -s tests
python3 -m http.server 8000                               # then /<slug>/  (?mvt=2 for movement 2)
```

Needs ffmpeg, poppler (`pdftoppm`), Python 3.9+, and uv (or yt-dlp and librosa installed).

## Rules

- **Seats** are fixed for every piece: `flutes oboes clarinets bassoons horns trumpets
  trombones timpani percussion harp violins1 violins2 violas cellos basses`, or `all`.
  Doublings share a seat: piccolo → flutes, cor anglais → oboes, bass clarinet → clarinets,
  contrabassoon → bassoons, tuba → trombones, solo violin → violins1, any other
  percussion → percussion.
- Every time comes from the score map. Cues and story chapters name the mark they start at
  (`"from": "C"`), never raw seconds, and run until the next one starts; a small
  `fromOffset` (seconds) is allowed. Replays name both ends (`from`/`to`, optional offsets).
- Say only what the score or a cited source supports. Story readings get
  `"interpretation": true`. Background cues (`"kind": "context"`) must carry a `source`
  that is listed in `work.json` `sources`; `build.py` enforces it.
- Never edit `<slug>/data.js` or `<slug>/index.html`; edit the sources and rebuild.
- Never commit the video, frames or the PDF (`.work/` and `pieces/*/score/` are ignored).
- The video is downloaded only to time the score. It is not redistributed.
- Lit seats must match the score. Each score map has `parts`: who plays from each page turn
  (`"p<page>"`) and from each mark where the players change; `build.py` fails when a cue
  leaves a playing section unlit or lights a silent one. Each score map also has `melody`:
  who carries the tune, in the same format; cues mark those seats with role `melody`.
- The melody record is checked against the recording: `tools/audio_check.py` plays a clip at
  each test mark and compares the model's "who carries the tune" with the record. Run it
  after writing the score map (default model: `qwen/qwen3.8-omni-flash`; needs
  `OPENROUTER_API_KEY` or `--env-file`). Fix genuine record errors, not unison runs or
  doublings the ear cannot separate. Then re-run the build check so melody and cues agree.
- Run `python3 tools/build.py --check` and the tests before saying you are done.
