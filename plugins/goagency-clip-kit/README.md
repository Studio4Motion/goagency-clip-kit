# GoAgency Clip Kit

Free video editing for agencies, coaches and creators who record long videos and need short clips. Give Claude Code one
recording (a podcast, webinar, YouTube video or sales call) and one sentence, for example *"Make five clips from this.
My branding. Captions bigger."*, and you get finished vertical clips for Instagram Reels, YouTube Shorts and TikTok.

It runs on your own Mac. It is free, works offline after setup and needs no API keys or paid accounts.

## What every clip gets

* **The best moments, chosen for you.** Claude reads the transcript and picks complete thoughts that open on a hook and
  end on a payoff, at least five per video when the footage has them.
* **Tight editing.** Dead air and retakes inside each clip are cut out, and so is an "um" between two phrases.
  An "um" in the middle of a phrase stays: cutting it would clip the words around it.
* **Framing that respects people.** Head and shoulders, never just a face. Close-ups become a 4:5 card, and screen
  recordings, slides and anything with text on it keep the whole picture, so no title, product or book is ever cut off.
* **Sharp picture.** The picture is never stretched: every clip shows your footage at its own size or smaller, and a
  sharpness check compares every clip with the original.
* **Big captions you can read on a phone,** in your brand's font and colours, in the lower third, never over a face.
  Your accent colour marks only the positive words.
* **Your logo on every clip,** on a clean glass chip.
* **A clean ending.** At least 0.3 seconds after the last word; the next sentence never leaks in.
* **Quality checks on every clip** (sharpness, framing, nothing cut off, captions, logo, ending, loudness, and every
  word whole: each finished clip is transcribed again and must say every word next to a cut, or the audio must show
  that word was not cut). A clip that fails a
  check is fixed before you get it.

## What you need

* Claude Code on a Mac (Apple Silicon or Intel; both are tested on every change)
* ffmpeg (free): `brew install ffmpeg`
* Python 3.9 or newer (`brew install python` if your Mac does not have it)

The first setup downloads about 850 MB (the free Whisper speech model and a text finder) into one folder, `clip-kit/`,
next to your project. Nothing is installed anywhere else, and nothing you record leaves your computer.

## Install

In Claude Code:

```
/plugin install goagency-clip-kit --marketplace Studio4Motion/goagency-clip-kit
```

On an older Claude Code, use two lines instead: `/plugin marketplace add Studio4Motion/goagency-clip-kit`, then
`/plugin install goagency-clip-kit@goagency-clip-kit`.

## Use it

```
/make-clips my-webinar.mp4 Make five clips from this. My branding. Captions bigger.
```

The first time, Claude asks seven short questions about your brand (logo, caption font, colours, names to spell right).
Your clips land in `clip-kit/projects/<name>/out/`. The kit never uploads, posts or schedules anything.

## License

MIT. See `LICENSE` and `THIRD_PARTY_NOTICES.md`.
