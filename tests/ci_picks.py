"""Write picks.json for the CI sample: two clips, split at the longest pause in the middle of the sample.

In real use Claude chooses the moments (skills/make-clips/SKILL.md, step 3). CI needs the same picks on every run,
so this picks them by rule from the kit's own words.json.
"""
import json
import os
import sys
from pathlib import Path

home = Path(os.environ.get("CLIP_KIT_HOME", "clip-kit")).resolve()     # same default as clipkit.py
proj = home / "projects" / (sys.argv[1] if len(sys.argv) > 1 else "sample")
words = json.loads((proj / "words.json").read_text(encoding="utf-8"))["words"]
HEAD_PAD = 0.12      # same as clipkit.py HEAD_PAD: the quiet the cut keeps before a clip's first word
# A clip has to open on a whole word with quiet before it: the cut keeps HEAD_PAD of quiet, and the words check hears
# the clip's first word in full (SKILL.md: never open on a half sentence). The sample is already speaking at 0.00 s
# ("crossroads."), so a clip picked from there has no quiet before its first word, and current installs hear
# "across roads" there: on Dec 18 2026 the words check failed clip 01 on every run (Python 3.11 and 3.14). Whisper may
# also split that clipped word ("across" 0.00, "roads." 0.31), so the rule measures the quiet before each word, not its
# start time: the first CI clip opens on the first word with HEAD_PAD or more of quiet before it.
first = next((i for i, w in enumerate(words) if w["start"] - (words[i - 1]["end"] if i else 0.0) >= HEAD_PAD), None)
if first is None:
    raise SystemExit(f"none of the {len(words)} transcribed words has {HEAD_PAD} s of quiet before it")
if len(words) - first < 12:
    raise SystemExit(f"only {len(words) - first} words after the first quiet start ({len(words)} transcribed); "
                     "the sample needs at least 12")
words = words[first:]
middle = range(len(words) // 3, 2 * len(words) // 3)
split = max(middle, key=lambda i: words[i + 1]["start"] - words[i]["end"])
halves = [words[: split + 1], words[split + 1:]]
clips = [{"id": f"0{n}_sample", "title": "Sample clip", "in": h[0]["start"], "out": h[-1]["end"],
          "positive_words": ["game", "changer", "freedom", "richer"]} for n, h in enumerate(halves, 1)]
(proj / "picks.json").write_text(json.dumps({"clips": clips}, indent=1), encoding="utf-8")
for c in clips:
    print(c["id"], c["in"], c["out"])
