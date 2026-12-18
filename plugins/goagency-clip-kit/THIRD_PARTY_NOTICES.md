# Third-party notices

Clip Kit is MIT licensed (see `LICENSE` at the repository root). It ships no third-party code, fonts, logos or brand
assets. Three small rules are adapted from other MIT-licensed work by Nate Herk, and its notice follows:

* How long a pause may stay and where the cut lands inside it (`plan_cut` in `scripts/clipkit.py`: 0.14 s, 0.20 s after
  a sentence, 0.24 s after a pause of two seconds or more, cut biased toward the end of the phrase) follows the rule in
  `cut-silences.mjs` from the HyperFrames Student Kit by Nate Herk. Clip Kit does not include or need HyperFrames.
  Clip Kit adds its own lead-in: at least 0.20 s before the next word's sound, read from the audio.
* Fillers only between phrases (`plan_cut`: an "um" is cut only beside a pause of 0.14 s or more, or right after a
  full stop) and every word whole (`words_whole` and the `words` check in `qc_clip`: each finished clip is
  transcribed again and compared with the planned words at every cut) follow two lessons in
  `docs/EDITING-PLAYBOOK.md` of the same kit, now called the Herk Edit Kit.

```
MIT License

Copyright (c) 2026 Nate Herk

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
