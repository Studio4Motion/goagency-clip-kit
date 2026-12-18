# GoAgency Clip Kit

Free video editing in Claude Code: one long video in, finished vertical clips out, in your own brand. Big captions
below the face, your logo, head-and-shoulders framing, nothing sliced, nothing blurry, and quality checks on every clip.
Free and offline on your Mac, no API keys. Made by [Studio4Motion](https://studio4motion.com).

## Install (one line in Claude Code)

```
/plugin install goagency-clip-kit --marketplace Studio4Motion/goagency-clip-kit
```

On an older Claude Code, use two lines: `/plugin marketplace add Studio4Motion/goagency-clip-kit`, then
`/plugin install goagency-clip-kit@goagency-clip-kit`.

Then, in the folder with your video:

```
/make-clips my-webinar.mp4 Make five clips from this. My branding. Captions bigger.
```

Claude checks your computer, sets up the kit's own folder (`clip-kit/`, about 850 MB of free models), asks seven short
questions about your brand the first time, and hands you the clips. You need a Mac (Apple Silicon or Intel) with
Claude Code, ffmpeg (`brew install ffmpeg`) and Python 3.9 or newer.

Measured on a Mac, from an empty folder with no download cache: setup took 2 minutes 2 seconds (about 865 MB of
free models and Python packages). A 7-minute video then took about a minute to transcribe and about three minutes to
cut, render and check five clips.

What the kit does, step by step: [plugins/goagency-clip-kit/README.md](plugins/goagency-clip-kit/README.md).

## Tested on every push

Every push runs the whole kit on a 24-second sample of our own footage on an Apple Silicon Mac and an Intel Mac
([.github/workflows/pipeline.yml](.github/workflows/pipeline.yml)): setup, transcription, rendering with bigger
captions, every quality check and the review sheet. A failed check fails the run.

## License

MIT, see [LICENSE](LICENSE). The test sample and the GoAgency OS logo in `tests/fixtures/` are Studio4Motion's own;
the test font is Bricolage Grotesque under the SIL Open Font License (`tests/fixtures/brand/OFL.txt`).
