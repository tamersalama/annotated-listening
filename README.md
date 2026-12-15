# Antar · Movement IV — Annotated Listening MVP

A static, single-page concept for timed annotations over a YouTube performance:

- **YouTube IFrame player** (official embed) in a frame, with the caption band docked below it. Nothing is drawn over the player, per YouTube's Required Minimum Functionality ("Overlays and frames"). On narrow screens the frame sticks to the top while the page scrolls
- **Full JSON annotation data** (20 cues, themes, replay prompts, sources)
- **Cue sheet** sidebar synced to playback
- **Timeline** with clickable kind-coloured cue markers
- **Orchestra map** — a compact stylised orchestra seating map that lights the sections playing (melody in gold), sitting beside the video at the same height, with a `Melody: … · With: …` line under it. The caption band shows the chapter, the chapter's story line, the cue caption and its note. The band keeps one height for the whole movement (the tallest any cue needs at the current width, re-measured on resize and when Notes or Score details is toggled), so cue changes never shift the page
- **Per-cue instrumentation metadata** (`instruments` with `name`, `role`, `prominence`, `seats`)
- **Replay snippets** (auto-pause at the end of the replay window)
- **Autoplay** — starts muted (required by browser autoplay policies) and shows a **Tap to unmute** button; any click on the page tries to unmute too. The button follows the player's reported mute state. Where the browser refuses an unmute from outside the video (iOS Safari), the player reloads unmuted at the same spot and asks for one tap on YouTube's play button
- **Demo clock fallback** so the concept works even without the video

## Files

| File | Purpose |
|---|---|
| `index.html` | Page markup |
| `styles.css` | Styling |
| `app.js` | Player sync, timeline, cue list, replay logic |
| `antar-mvt4.annotations.json` | Full annotation script (source of truth) |
| `annotations.js` | Same JSON wrapped as `window.ANTAR_MVP` so `file://` works without fetch |

## How to open

**Quick look (no server):** double-click `index.html`.  
Because YouTube embeds reject `file://`, the page automatically runs its **demo clock** — captions advance on a local 8:16 timeline, and the cue sheet / timeline / replay still work.

**With the YouTube video:** serve over HTTP so the official embed can load:

```bash
cd annotated-listening/antar
python3 -m http.server 8000
# open http://localhost:8000
```

If the embed is unavailable for any reason, the page falls back to the demo clock automatically.

## Notes

- **Reference video:** `RauemJWOicI` — Rotterdam Philharmonic / David Zinman score video; Movement IV starts at **22:15** (offset `1335s`) and runs ~495 s.
- **Cues follow the score** (Belaieff 1875-revision full score, IMSLP48364, pp. 119–150). `score-map.json` holds page-turn times (from scene detection on the score video) and every rehearsal letter A–P with its time, tempo, key and texture. `cues.source.json` defines cues by score mark (`from`/`to` + optional offsets). Build:

```bash
uv run --no-project --python 3.12 antar/build.py
```

  This writes `antar-mvt4.annotations.json` and `annotations.js`, and fails if a cue names an unknown seat or uses cellos/basses after their *tacet al fine*.
- Cue kinds: `story`, `theme`, `tip`, `instrument`, `form`, `craft`. Seats: `flutes`, `oboes` (incl. cor anglais), `clarinets`, `bassoons`, `horns`, `trumpets`, `trombones`, `timpani`, `harp`, `violins1`, `violins2`, `violas`, `cellos`, `basses`, or `all`.
- **Story layer:** `cues.source.json` → `story` holds the intro card text and six chapters (each `from`/`to` score marks). Chapters show as a band over the timeline, a chapter list, and a chapter line in the caption band. Story cues carry `interpretation: true`; the page labels them simply "Story", and the chapter list notes that story readings are one way to hear it.
- **Score details** (rehearsal letter / page) are hidden by default; the "Score details" button shows them (remembered per browser).
