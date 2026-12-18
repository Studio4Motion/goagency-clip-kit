---
name: make-clips
description: Turns one long talking video into finished vertical clips (9:16) in the user's own brand, for Reels, Shorts and TikTok. Use when the user asks to make clips, shorts, reels or vertical videos from a recording, podcast, webinar or YouTube video, for example "Make five clips from this. My branding. Captions bigger." Free and offline on a Mac; no API keys.
---

# Make clips

One long video in, finished vertical clips out. Free, offline, no keys, on a Mac. The program does the editing; your
job is to choose the moments well, run the steps, and look at the result before you call it done.

The program is `${CLAUDE_PLUGIN_ROOT}/scripts/clipkit.py` (called KIT below). Run it with `python3`, from the folder the
user works in.

Everything the kit writes lives in `clip-kit/` inside that folder (its Python environment, the free models, the brand,
every project). Never install anything outside it, never use administrator rights, never upload, post or schedule.

## 1. Ready?

Run KIT with `doctor`.

* `ffmpeg` missing: tell the user the one install line `doctor` prints (`brew install ffmpeg`) and wait until it is
  there. Never install system tools yourself.
* Environment or models missing: run KIT with `setup` (a few minutes the first time; it only writes into `clip-kit/`).
* Brand missing, or the user says "my branding" and the brand is still the template: run the `brand-interview` skill
  first.

## 2. Bring the video in and transcribe it

Run KIT with `ingest <file or link> <short-slug>`, then `transcribe <short-slug>` (add `--language en` when the
language is known). `ingest` copies the file; the original is never touched. A link needs `yt-dlp`; if it is missing,
ask the user for the downloaded file instead. Then read `clip-kit/projects/<slug>/transcript.txt` (one line per
sentence, with times).

## 3. Choose the moments

Make **at least five clips** whenever the video has five good moments (a week of posts), more if the user asks and
the footage allows. Each clip is one complete thought:

* **Opens on the hook.** The first sentence alone makes a stranger want the next one: a claim, a number, a question,
  a strong opinion. Never open on "so", "and", "um" or a half sentence.
* **Pays off.** It ends on the full stop of a finished idea, never mid-list or mid-sentence.
* **Stands alone.** No "as I said earlier", no "this" pointing at something outside the clip.
* **15 to 60 seconds.** Shorter beats longer when both work.
* **Different.** The clips cover different ideas from across the whole video, not slices of one minute.

If the video is too short or has fewer good moments, make fewer and say why.

Write `clip-kit/projects/<slug>/picks.json`:

```json
{"clips": [
  {"id": "01_short-name", "title": "What the clip is about, in a few words",
   "in": 41.88, "out": 58.86,
   "positive_words": ["revolutionizing", "tips"]}
]}
```

* `in` is the start time of the first word, `out` the end time of the last word, both from `words.json` (read the exact
  word times there; transcript lines are rounded).
* `title` shows above the picture whenever the whole frame is shown, so write it as a short headline.
* `positive_words`: 2 to 6 words in the clip that carry a good outcome (save, grow, love, ten times). Only these get the
  brand's accent colour. Never mark a negative word.

## 4. Render, check, look

Run KIT with `render <slug>` (add `--bigger` when the user asks for bigger captions), then `qc <slug>`, then
`sheet <slug>`.

`render` cuts dead air and repeated words (retakes) inside each clip, and a filler (um, uh) only where it sits
between phrases; a filler inside a phrase stays, because cutting it clips the words around it. The picture is never
stretched: a medium shot fills the screen head and shoulders only from a source at least 1920 pixels tall (4K); otherwise, and for
every close-up, the speaker is a 4:5 card so the face never fills the screen. Screen recordings, b-roll, title cards and every moment where a title or a held-up object would
be cut keep the whole picture as a card on the brand background, with the clip's title above it. Captions sit big in
the lower third below the chin, the logo top left, and every clip keeps at least 0.3 s after the last word.

`qc` checks every clip: size and sync, no upscaling, sharpness against the source, framing (head and shoulders,
headroom), on-screen text not cut off, captions big and below the face, logo present, tail, loudness, and every
word whole (`words`: the clip is transcribed again; a word missing or clipped next to a cut fails it, unless the
source audio shows that word's sound whole and the cut in quiet, which is then only a note).
**A clip with any failed check is not done.** Fix the cause and render only that clip again with `--only <id>`:

* `tail` or a clipped last word: move `out` to the end of the last word in `words.json`.
* A clip that starts or ends mid-thought: move `in` or `out` to a sentence boundary.
* `nothing_cut_off`, `framing`, `sharpness`, `words`: report what the check found (`words` names the word and its
  time); never weaken a check to make a clip pass.

Then **look**: open every `clip-kit/projects/<slug>/review/<id>.jpg` strip (six frames per clip) and the cover frame.
Check with your own eyes that no caption sits on a face, nothing important is cut at the edge, and the logo shows.

## 5. Hand over

Tell the user where the clips are (`clip-kit/projects/<slug>/out/`), one line per clip (title, length, what it says),
and the result of the checks. Mention anything you could not fix. Do not upload or post them.
