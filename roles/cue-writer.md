# Role: cue-writer

Write `pieces/<slug>/<mvt>/cues.json` for one movement: the captions a listener reads
while the music plays, the story chapters, and a few replay prompts.

**You are given:** a slug and a movement folder.
**You need:** `pieces/<slug>/<mvt>/score-map.json` (done by the score-mapper),
`pieces/<slug>/work.json`, and the PDF in `pieces/<slug>/score/` to check details.
Read `pieces/antar/mvt4/cues.json` first: it is the model for tone, length and density.

## The reader

Someone who likes the music but can't read a score. Plain words, present tense, what to
listen for **now**. Explain any musical term you use in the same sentence or in the note.

## What the cues should cover

Aim for roughly this mix across a movement (from studying good broadcast annotations):

- **~70% what's happening now:** a theme arriving or returning, who plays it, roles swapping
  between soloist and orchestra, a change of mood, key or texture, a build-up, a link to the
  next section. Name the instruments.
- **~25% background (`context`):** how the piece came about, who it was written for, the
  composer's life and influences, how it was received. Every `context` cue needs a source.
  Put these where the music is repeating or developing, **never** on a moment where
  something new arrives: the listener should not have to choose between reading and hearing.
- **A few "what's unusual" points:** when the piece breaks a convention of its time, say what
  was normal and then what this piece does instead ("Concertos usually open with the
  orchestra alone; here the soloist comes in at once."). Use `form` (or `craft` if it is about
  how a sound is made).
- **Story** where the piece has a programme (Scheherazade, Antar). It replaces some of the
  background share, not the listening share.

A connection can carry from one cue to the next: a passage that sounds like Bach, then a
`context` cue on why that composer cared about Bach.

## Steps

1. **Read the sources first.** Before writing, read the composer's own notes or preface
   (often in the IMSLP score itself), and 2–3 reliable sources: a programme note from an
   orchestra or festival, a reference work, a published analysis. Add each one you use to
   `sources` in `work.json` (`label`, `url`). Background and story text must come from these,
   not from memory. If a claim is only "often said", say so or leave it out.

2. **Themes.** If `work.json` has no `themes` yet, you are first: add 2–5 recurring themes
   (`name`, `color` as a hex value that reads on a dark background, `description` of one or two
   plain sentences: what it sounds like, which instrument first plays it). If themes exist,
   use those names exactly and add one only if this movement introduces a new one.

3. **Cues.** Walk through the marks in order and write cues that cover the whole movement
   from `start` to `end`. A cue has only a `from`: it runs until the next cue starts, and the
   last cue runs to `end`, so cues never leave gaps or overlap.
   - Aim for one cue every 15–30 s (Antar: 21 cues in 8 min); don't make cues shorter than ~5 s.
   - **A cue that starts with something you can hear (an entry, a solo, a crescendo, a new
     chord) must start at a mark.** If the score map has no mark there, add one to
     `score-map.json` (`<letter>.<short>`, with page and texture), place it from the score and
     check it with `tools/listen.py`, as in `roles/score-mapper.md` step 7. Never guess a
     `fromOffset` for a musical event: offsets are not checked by ear and are often seconds off.
   - Offsets are only for splitting a passage that keeps going (e.g. a `context` cue in the
     second half of a long tutti). Before using one, check the score: nothing new may start there.
   - `kind`: `story` (programme/narrative), `theme` (a theme appears or returns),
     `instrument` (a sound or solo worth noticing), `form` (structure: return, climax,
     transition, a broken convention), `craft` (how an effect is made), `tip` (a listening
     suggestion), `context` (background: history, biography, reception).
   - `caption`: one or two sentences, under ~25 words. What is happening and what to notice.
   - `note`: optional, one sentence of detail (a score marking, why it sounds that way).
   - `source`: required on `context` cues, optional elsewhere: the `url` of the entry in
     `work.json` `sources` that supports the cue. The page links to it.
   - Never name a source in `caption` or `note` ("MusicWeb hears…", "as Runyan puts it"),
     and don't quote a source's words: it breaks the listening. Say it in your own words and
     put the url in `source`. A reading stays a reading: "perhaps", "as if", "may".
   - Explain a technical term the first time it appears ("double stopping: two notes at
     once"; "pizzicato: plucked").
   - `instruments`: who is playing for the whole cue. Start from the score map's `parts`
     for the pages the cue spans, and look at the pages themselves for who leads: every
     section with notes gets a seat, accompaniment and held chords included.
     If the texture changes a lot inside the cue (a soft start that ends in a tutti), split
     it at a mark. Use `all` only when every section plays. `build.py` checks each cue
     against `parts` and fails if a section plays for half the cue or more but isn't lit,
     if a lit section plays under 5% of the cue (cues of 6 s or more), or if `all` covers
     resting sections. If the check looks wrong because a change in `parts` is timed
     badly, fix that mark's `t` in the score map (see `score-mapper.md` step 8). If the check is
     still wrong for a reason you can name, list those
     seats in `"unlit": [...]`; don't use it to skip work. Each entry is
     `{ "name", "role", "seats" }`: `role` is `melody`, `accompaniment`, `bass`, `colour`
     or `accent` (the map highlights `melody` seats); `seats` from the fixed list in `AGENTS.md`.
     Put the melody first. Role `melody` goes to the seats the score map's `melody` record
     gives the tune: `build.py` fails if a section carries the tune for half the cue or more
     but isn't marked melody, or is marked melody but carries it for under a tenth of the cue.
     If the tune passes from one section to another inside a cue, mark both melody. Don't name a section the score says is resting. `context` cues
     list instruments too: the map keeps showing who is playing while the reader reads.
   - `interpretation: true` on story cues that read meaning into the music; the page marks
     them "a reading".
   - `replay` (optional, on 2–4 cues): `{ "from": "<mark>", "to": "<mark>", "toOffset": 20 }`,
     a short passage worth hearing again.

4. **Story.** `story.intro` (`title`, `paragraphs` as 2–3 short paragraphs, `credit` naming the
   source of the programme) for the first movement you write; later movements can say what
   happens next. `story.chapters`: 4–7 chapters that cover the movement end to end, each
   `{ "title", "from", "text" }` with one or two sentences. A chapter runs until the next one
   starts; the last runs to `end`.
   The story (intro and chapters) is about what happens, not who plays: name no instruments
   or sections there. Cues and notes already say who is playing. The one exception is an
   instrument the composer tied to the story (Scheherazade's solo violin).

5. **Replay prompts.** 2–4 entries, `{ "label", "from", "to" }`: the passages to replay
   (usually each theme's clearest statement).

6. **Build** until it passes, then read your captions once in order, as a listener would:
   ```bash
   python3 tools/build.py <slug>
   ```

## Output shape

```json
{
  "replayPrompts": [ { "label": "", "from": "A", "to": "B" } ],
  "cues": [
    { "from": "start", "kind": "story", "caption": "", "note": "",
      "instruments": [ { "name": "Flutes", "role": "melody", "seats": ["flutes"] } ],
      "interpretation": true },
    { "from": "B", "kind": "context", "caption": "", "source": "https://…",
      "instruments": [ { "name": "Strings", "role": "accompaniment", "seats": ["violins1", "violins2", "violas"] } ] }
  ],
  "story": {
    "intro": { "title": "", "paragraphs": [""], "credit": "" },
    "chapters": [ { "title": "", "from": "start", "text": "" } ]
  }
}
```

Finish by reporting the number of cues and the mix (listening / context / unusual / story),
the themes you used or added, the sources you read, and anything you weren't sure of.
