#!/usr/bin/env python3
"""GoAgency Clip Kit: one long video in, finished vertical clips out, in your own brand. Free, offline, no API keys.

Runs on a Mac with Claude Code, ffmpeg and Python 3.9 or newer. Everything the kit writes stays inside
one folder, ./clip-kit (or $CLIP_KIT_HOME): its Python environment, the free Whisper and text-finder models, the brand
and every project. Nothing is installed anywhere else and nothing is uploaded.

    clipkit.py doctor                      what is ready and what is missing (never installs system tools)
    clipkit.py setup                       the kit's own Python environment + the free models, in clip-kit/
    clipkit.py ingest <file-or-url> <slug> a project folder with a copy of the video (the original is never touched)
    clipkit.py transcribe <slug>           free local Whisper: word timings + a readable transcript for choosing clips
    clipkit.py render <slug> [--bigger]    picks.json -> finished clips
    clipkit.py qc <slug>                   the quality checks; a clip that fails any check is not done
    clipkit.py sheet <slug>                keyframe strips and a cover frame per clip, for review

How a clip is built:
  * Dead air and retakes inside the clip are cut (the pause-length rule follows the HyperFrames Student Kit's
    cut-silences, MIT; see THIRD_PARTY_NOTICES.md). After a pause the clip starts again 0.2 s before the next word's
    sound really starts, read from the audio, because Whisper often times that word late. A filler (um, uh) is cut
    only between phrases: a pause on either
    side of it, or right after a full stop. Inside a phrase it stays, because cutting it clips the words around it.
  * Shots are found per scene, faces and on-screen text per look. The picture is never stretched: every layout shows
    the source at its own pixel size or smaller. A medium shot from a source at least 1920 pixels tall fills the
    screen head and shoulders; otherwise, and for every close-up, the speaker is a 4:5 card, so the face never fills
    the screen.
  * A shot without a usable face (screen recording, text card, b-roll), and every stretch where a title or a held-up
    object would run past the slice, keeps the whole picture as a card on the brand background with the clip's title
    above it. Nothing is refused and nothing is sliced.
  * Captions are big, in the brand font and colours, in the lower third and always below the speaker's chin. They
    are drawn with Pillow and laid over with ffmpeg's overlay filter, so a stock ffmpeg works. The accent colour
    marks positive words only.
  * The brand logo sits on every clip on a liquid-glass chip, top left.
  * Every clip keeps at least 0.3 s after the last word, and the audio fades out before any next word starts.
  * Every word whole: qc transcribes each finished clip again with the same free Whisper and compares it with the words
    the cut kept. A word missing or clipped next to a cut fails the clip, unless the source audio shows its sound
    whole and the cut in quiet (then Whisper only heard it differently, "we're" as "where", and it is a note). (Both rules follow lessons in Nate Herk's
    editing playbook, MIT; see THIRD_PARTY_NOTICES.md.)
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
HOME = Path(os.environ.get("CLIP_KIT_HOME", "clip-kit")).resolve()
VENV = HOME / ".venv"
MODELS = HOME / "models"
VENV_PY = VENV / "bin" / "python3"
OUT_W, OUT_H = 1080, 1920
MAX_ENLARGE = 1.0          # never stretch: a layout shows the source at its own pixel size or smaller
ROUNDING = 0.005           # the only give: even-pixel rounding of a card or frame
MIN_TAIL = 0.30            # seconds of picture after the last word
SHARP_FLOOR = 0.70         # detail kept vs the source; a 2.8x blow-up alone lands near 0.65, codec losses come on top
TAIL_PAD = 0.45            # what the cut keeps after the last word
HEAD_PAD = 0.12
PAUSE_GAP = 0.6            # pauses longer than this are trimmed to a natural breath
# After a trimmed pause the clip starts playing again LEAD_IN before the real start of the next word's sound, found in
# the source audio, never inside a sound. Whisper often times the first word after a pause late: in a 7-minute test
# recording it put "Exploring" 0.62 s after its sound began, so the old lead-in (45 percent of the breath, 0.06 s)
# cut "Ex" away and the clip said "wearing". 0.20 s also keeps a soft start (an h, an s, a breath) that is quieter
# than the quiet level levels() measures.
LEAD_IN = 0.20
FRAME = 0.02               # seconds per loudness step when reading the source audio
FACE_MIN_H = 0.12          # a face smaller than this share of the frame height is not a speaker shot
FACE_MAX_H = 0.36          # a face taller than this is a close-up: a 4:5 card instead of a full-screen slice
SPEAKER_SHARE = 0.6        # share of samples with a face for a shot to count as a speaker shot
FILLERS = {"um", "uh", "erm", "uhm", "hmm"}
# A filler is cut only at a phrase break: a silence of at least FILLER_PAUSE on either side of it, or right after a full
# stop. 0.14 s is the shortest breath the pause rule in plan_cut keeps between phrases, and more than the HEAD_PAD of
# silence the cut already trusts in front of a word. It cannot be timing noise: Whisper's word timings make the words
# of one phrase touch (in a 7-minute test recording, 845 of 967 gaps were zero or less) and every gap shorter than
# 0.5 s came after a comma, full stop or question mark, so a gap this long is a real pause between phrases.
FILLER_PAUSE = 0.14
# Every word whole: qc hears each finished clip again and needs at least WORDS_AGREE of the planned words. Two Whisper
# runs on the same, undamaged speech disagree a little ("5" and "five", "this" and "the", British spelling; a word
# only spaced differently, "game changer" and "gamechanger", counts as heard); clean clips agreed 95 to 100 percent
# (Whisper base and small, on this Mac and on GitHub's). 0.90 leaves twice the worst clean disagreement as margin,
# and a clip that lost one word in ten falls below it. Words next to a cut get no margin: each one must be heard.
WORDS_AGREE = 0.90
HINTS = {"ffmpeg": "brew install ffmpeg", "python": "brew install python"}   # the kit never installs these itself

os.environ.setdefault("HF_HOME", str(MODELS / "hf"))          # keep every download inside the kit folder
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")


# ----------------------------------------------------------------------------------------------- small helpers
def run(cmd, **kw):
    """Run a command; stop with its stderr tail on failure."""
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)
    if r.returncode != 0:
        raise SystemExit(f"command failed ({r.returncode}): {' '.join(map(str, cmd))[:300]}\n{r.stderr[-1500:]}")
    return r


def tool(name):
    return shutil.which(name)


def filter_file_option():
    """ffmpeg 7 and later read a filter graph from a file with "-/filter_complex"; 9 dropped the old spelling."""
    m = re.search(r"version n?(\d+)\.", run(["ffmpeg", "-hide_banner", "-version"]).stdout)
    return "-filter_complex_script" if m and int(m.group(1)) < 7 else "-/filter_complex"


def ffprobe_json(path):
    return json.loads(run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", path]).stdout)


def media_info(path):
    d = ffprobe_json(path)
    v = next(s for s in d["streams"] if s["codec_type"] == "video")
    num, den = (int(x) for x in v.get("r_frame_rate", "30/1").split("/"))
    return {"w": int(v["width"]), "h": int(v["height"]), "fps": round(num / den, 3) if den else 30.0,
            "fps_str": v.get("r_frame_rate", "30/1"), "duration": float(d["format"]["duration"])}


def project_dir(slug):
    p = HOME / "projects" / slug
    if not p.exists():
        raise SystemExit(f"no project '{slug}' in {HOME / 'projects'}; run ingest first")
    return p


def load_brand():
    p = HOME / "brand" / "brand.json"
    if not p.exists():
        raise SystemExit(f"no brand yet: run the brand interview (it writes {p})")
    b = json.loads(p.read_text(encoding="utf-8"))
    for key in ("logo", "caption_font"):
        if b.get(key) and not Path(b[key]).is_absolute():
            b[key] = str((p.parent / b[key]).resolve())
    return b


def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def norm_word(t):
    return re.sub(r"[^\w'’]", "", t).lower()


def in_venv():
    return Path(sys.prefix).resolve() == VENV.resolve()


def ensure_venv():
    """Run this command inside the kit's own Python environment (all packages live only there)."""
    if in_venv():
        return
    if not VENV_PY.exists():
        raise SystemExit("the kit's Python environment is missing: run  clipkit.py setup")
    sys.exit(subprocess.call([str(VENV_PY), str(Path(__file__).resolve()), *sys.argv[1:]]))


def brand_is_set():
    """A brand.json that is still the template, or points at files that are not there, is not a brand yet."""
    p = HOME / "brand" / "brand.json"
    try:
        b = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return b.get("name") != "Your Brand" and all((p.parent / b.get(k, "")).is_file() for k in ("logo", "caption_font"))


def model_ready(size):
    whisper = any((MODELS / "hf").glob(f"hub/models--Systran--faster-whisper-{size}/snapshots/*/model.bin"))
    return whisper and any(VENV.glob("lib/python*/site-packages/rapidocr/models/*.onnx"))


# ----------------------------------------------------------------------------------------------- doctor / setup
def cmd_doctor(args):
    size = getattr(args, "model", None) or "small"
    checks = [
        ("a Mac (Apple Silicon or Intel)", platform.system() == "Darwin", "the kit runs on macOS only"),
        ("ffmpeg", bool(tool("ffmpeg")), HINTS["ffmpeg"]),
        ("ffprobe", bool(tool("ffprobe")), "comes with ffmpeg"),
        ("Python 3.9 or newer", sys.version_info >= (3, 9), HINTS["python"]),
        ("kit Python environment", VENV_PY.exists(), "clipkit.py setup"),
        (f"free models (Whisper {size}, text finder)", model_ready(size),
         "clipkit.py setup  (downloads into clip-kit/models only)"),
        ("brand", brand_is_set(), "the brand interview (logo, font, colours)"),
    ]
    width = max(len(c[0]) for c in checks)
    missing = 0
    for name, ok, fix in checks:
        print(f"  {name.ljust(width)}  {'OK' if ok else 'MISSING  -> ' + fix}")
        missing += not ok
    print("\n  READY" if not missing else f"\n  NOT READY: {missing} item(s) above. The kit never installs system tools itself.")
    return 0 if not missing else 1


def cmd_setup(args):
    if platform.system() != "Darwin":
        raise SystemExit("the kit runs on macOS only")
    if not tool("ffmpeg") or not tool("ffprobe"):
        raise SystemExit(f"ffmpeg is not installed. Install it with:  {HINTS['ffmpeg']}")
    for sub in ("brand", "projects", "models"):
        (HOME / sub).mkdir(parents=True, exist_ok=True)
    if not VENV_PY.exists():
        run([sys.executable, "-m", "venv", VENV])
    run([VENV_PY, "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", PLUGIN / "requirements.txt"])
    if not model_ready(args.model):
        run([VENV_PY, Path(__file__).resolve(), "fetch-model", "--model", args.model])
    if not (HOME / "brand" / "brand.json").exists():
        shutil.copy(PLUGIN / "brand-template" / "brand.json", HOME / "brand" / "brand.json")
        print("brand template copied: run the brand interview to make it yours")
    print(f"setup done in {HOME}")
    cmd_doctor(args)                     # shows what is left (usually only the brand interview)
    return 0 if VENV_PY.exists() and model_ready(args.model) else 1


def cmd_fetch_model(args):
    """Download the free Whisper model and the text finder's models once, into clip-kit/models (called by setup)."""
    ensure_venv()
    from faster_whisper import WhisperModel
    WhisperModel(args.model, device="cpu", compute_type="int8")
    ocr_engine()
    return 0


# ----------------------------------------------------------------------------------------------- ingest / transcribe
def cmd_ingest(args):
    proj = HOME / "projects" / args.slug
    proj.mkdir(parents=True, exist_ok=True)
    dst = proj / "source.mp4"
    if re.match(r"^https?://", args.source):
        ytdlp = tool("yt-dlp")
        if not ytdlp:
            raise SystemExit("this is a link and yt-dlp is not installed: download the video and give the kit the file")
        run([ytdlp, "-f", "bv*[height<=2160]+ba/b", "--merge-output-format", "mp4", "-o", dst, args.source])
    else:
        src = Path(args.source).expanduser().resolve()
        if not src.exists():
            raise SystemExit(f"no such file: {src}")
        if not dst.exists():
            shutil.copy2(src, dst)
    info = media_info(dst)
    (proj / "meta.json").write_text(encoding="utf-8", data=json.dumps(info, indent=1))
    print(json.dumps({"project": str(proj), **info}))
    return 0


def apply_fixes(words, fixes):
    """Brand 'spoken_fixes' (e.g. "chat gpt" -> "ChatGPT"): merge 1-3 misheard words into the right one."""
    if not fixes:
        return words
    table = {tuple(k.lower().split()): v for k, v in fixes.items()}
    out, i = [], 0
    while i < len(words):
        for n in (3, 2, 1):
            seq = tuple(norm_word(w["text"]) for w in words[i:i + n])
            if len(seq) == n and seq in table:
                tail = re.sub(r"^.*?([,.?!]*)$", r"\1", words[i + n - 1]["text"])
                out.append({"text": table[seq] + tail, "start": words[i]["start"], "end": words[i + n - 1]["end"]})
                i += n
                break
        else:
            out.append(words[i])
            i += 1
    return out


_WHISPER = {}


def hear(path, size, language=None):
    """Free local Whisper on a file's audio: word timings, hyphenated words joined, the brand's spoken fixes applied.
    transcribe uses it on the source and qc on every finished clip, so both are read the same way."""
    from faster_whisper import WhisperModel
    import numpy as np
    pcm = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path), "-vn", "-ac", "1",
                          "-ar", "16000", "-f", "f32le", "-"], capture_output=True, check=True).stdout
    audio = np.frombuffer(pcm, dtype=np.float32)      # decoded by ffmpeg, so no audio library version can break it
    if size not in _WHISPER:
        _WHISPER[size] = WhisperModel(size, device="cpu", compute_type="int8")
    segs, info = _WHISPER[size].transcribe(audio, word_timestamps=True, language=language,
                                           condition_on_previous_text=False)
    words = [{"text": w.word.strip(), "start": round(w.start, 3), "end": round(max(w.end, w.start + 0.05), 3)}
             for s in segs for w in (s.words or []) if w.word.strip()]
    joined = []    # Whisper splits hyphenated words ("pre", "-shoot"): put them back together
    for w in words:
        if joined and w["text"].startswith("-") and w["start"] - joined[-1]["end"] < 0.15:
            joined[-1] = {**joined[-1], "text": joined[-1]["text"] + w["text"], "end": w["end"]}
        else:
            joined.append(w)
    bpath = HOME / "brand" / "brand.json"
    fixes = json.loads(bpath.read_text(encoding="utf-8")).get("spoken_fixes", {}) if bpath.exists() else {}
    return apply_fixes(joined, fixes), info.language


def cmd_transcribe(args):
    ensure_venv()
    proj = project_dir(args.slug)
    words, language = hear(proj / "source.mp4", args.model, args.language)
    (proj / "words.json").write_text(encoding="utf-8", data=json.dumps(
        {"language": language, "model": args.model, "words": words}, indent=0))    # qc hears the clips with this size
    lines, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        gap = words[i + 1]["start"] - w["end"] if i + 1 < len(words) else 9
        if w["text"].endswith((".", "?", "!")) or gap > 0.5 or len(cur) >= 24:
            lines.append(f"[{cur[0]['start']:7.2f} - {cur[-1]['end']:7.2f}] " + " ".join(x["text"] for x in cur))
            cur = []
    (proj / "transcript.txt").write_text(encoding="utf-8", data="\n".join(lines) + "\n")
    print(f"{len(words)} words ({language}) -> {proj / 'transcript.txt'}")
    return 0


# ----------------------------------------------------------------------------------------------- the cut
def plan_cut(words, t_in, t_out, limit=None, audio=None):
    """Keep-ranges (source seconds) and caption words (clip seconds) for one window.

    1. Retakes: a 1-3 word phrase said twice in a row keeps only the second take. Fillers (um, uh) go only between
       phrases: a pause of FILLER_PAUSE or more on either side, or right after a full stop. A filler inside a phrase
       stays: cutting it clips the words around it (a lesson in Nate Herk's editing playbook, MIT).
    2. Pauses longer than PAUSE_GAP keep a natural breath after the phrase (55 percent of 0.14 s, 0.20 s after a
       sentence, 0.24 s after 2 s+; from the HyperFrames Student Kit's cut-silences, MIT) and LEAD_IN before the next
       one, measured from where its sound really starts in `audio` (levels(), resume_at()), and always in quiet.
       Without audio, LEAD_IN before Whisper's start.
    3. HEAD_PAD before the first word, TAIL_PAD after the last."""
    win = [dict(w) for w in words if w["start"] >= t_in - 0.05 and w["end"] <= t_out + 0.05]
    if not win:
        raise SystemExit(f"no words between {t_in} and {t_out}")
    toks = [norm_word(w["text"]) for w in win]
    drop = set()
    for i, t in enumerate(toks):         # a run of fillers ("um, uh") is one hesitation: it goes or stays whole
        if t not in FILLERS or (i and toks[i - 1] in FILLERS):
            continue
        j = i
        while j + 1 < len(win) and toks[j + 1] in FILLERS:
            j += 1
        before = win[i]["start"] - win[i - 1]["end"] if i else FILLER_PAUSE    # the clip's own edge is a cut already
        after = win[j + 1]["start"] - win[j]["end"] if j + 1 < len(win) else FILLER_PAUSE
        if max(before, after) >= FILLER_PAUSE or (i and win[i - 1]["text"].endswith((".", "!", "?"))):
            drop.update(range(i, j + 1))
    for n in (3, 2, 1):                  # retakes never involve a filler, kept or cut
        for i in range(len(win) - 2 * n + 1):
            if any(j in drop or toks[j] in FILLERS for j in range(i, i + 2 * n)) or not all(toks[i:i + n]):
                continue
            if toks[i:i + n] == toks[i + n:i + 2 * n] and win[i + n]["start"] - win[i + n - 1]["end"] < 1.5:
                drop.update(range(i, i + n))
    kept = [w for i, w in enumerate(win) if i not in drop]
    deletes = []
    for i, w in enumerate(win):          # remove each dropped word up to the next kept word
        if i in drop:
            nxt = next((x for x in win[i + 1:] if x in kept), None)
            deletes.append((w["start"], nxt["start"] - 0.02 if nxt else w["end"]))
    for prev, nxt in zip(kept, kept[1:]):
        gap = nxt["start"] - prev["end"]
        if gap < PAUSE_GAP:
            continue
        keep = 0.24 if gap >= 2 else 0.20 if prev["text"].endswith((".", "!", "?")) else 0.14
        a = prev["end"] + keep * 0.55
        b = resume_at(audio, a, nxt["start"]) if audio else nxt["start"] - LEAD_IN
        if b > a:                        # never back into the breath after the previous word
            deletes.append((a, b))
    start, end = max(0.0, kept[0]["start"] - HEAD_PAD), kept[-1]["end"] + TAIL_PAD
    end = min(end, limit) if limit else end      # never past the end of the source
    deletes = sorted((max(a, start), min(b, end)) for a, b in deletes if b > start and a < end)
    ranges, cursor = [], start
    for a, b in deletes:
        if a > cursor:
            ranges.append([cursor, a])
        cursor = max(cursor, b)
    if cursor < end:
        ranges.append([cursor, end])
    ranges = [(round(a, 3), round(b, 3)) for a, b in ranges if b - a >= 0.04]

    def to_clip(t):
        out = 0.0
        for a, b in ranges:
            if t >= b:
                out += b - a
            elif t > a:
                return out + (t - a)
            else:
                return out
        return out
    cap = [{"text": w["text"], "start": round(to_clip(w["start"]), 3), "end": round(to_clip(w["end"]), 3),
            "src": [w["start"], w["end"]]} for w in kept]
    return ranges, cap, kept, sorted(win[i]["text"] for i in drop)


def levels(path, t0, t1):
    """The source audio's loudness from t0 to t1 in FRAME steps (dBFS) and its quiet level: 30 dB under its loud
    speech (95th percentile), or 6 dB over its noise floor (10th percentile) in a noisy room. ffmpeg decodes it."""
    import array
    import math
    t0 = max(0.0, t0)
    raw = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{t0:.3f}", "-to", f"{t1:.3f}",
                          "-i", str(path), "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    x, n = array.array("f", raw[: len(raw) // 4 * 4]), int(16000 * FRAME)
    db = [10 * math.log10(max(sum(v * v for v in x[i:i + n]) / n, 1e-12)) for i in range(0, len(x) - n + 1, n)]
    s = sorted(db) or [-120.0]
    return {"t0": t0, "db": db, "quiet": max(s[int(len(s) * 0.95)] - 30, s[int(len(s) * 0.10)] + 6)}


def sound_edge(audio, t, step, limit):
    """Where the sound at t really begins (step -1) or ends (step +1) in the source: walk over loud frames, and over
    dips shorter than 0.1 s (inside a word, like the closure in "ex-ploring"), to 0.1 s of quiet; never past limit."""
    db, quiet, t0 = audio["db"], audio["quiet"], audio["t0"]
    k = round((t - t0) / FRAME)
    edge, hush = k, 0
    while hush < round(0.1 / FRAME):
        j = k - 1 if step < 0 else k              # the frame looked at next
        if not 0 <= j < len(db) or (t0 + j * FRAME < limit if step < 0 else t0 + (j + 1) * FRAME > limit):
            break
        k += step
        edge, hush = (k, 0) if db[j] >= quiet else (edge, hush + 1)
    return t0 + edge * FRAME


def quiet_at(audio, t, side):
    """Whether the source is quiet just after (side "after") or just before (side "before") the moment t."""
    k = round((t - audio["t0"]) / FRAME) - (side == "before")
    return not (0 <= k < len(audio["db"]) and audio["db"][k] >= audio["quiet"])


def resume_at(audio, lo, t):
    """Where the clip starts playing again before a word Whisper put at t: where its sound really begins
    (sound_edge), then LEAD_IN earlier; if that lands in an earlier sound (a breath, the ringing end of the last
    phrase), move to the quiet right after it, so the cut is always in quiet. Never before lo."""
    db, quiet, t0 = audio["db"], audio["quiet"], audio["t0"]
    first = round((sound_edge(audio, t, -1, lo) - t0) / FRAME)
    k = first - round(LEAD_IN / FRAME)
    while k < first and 0 <= k < len(db) and db[k] >= quiet:
        k += 1
    return max(lo, t0 + k * FRAME)


def cut_times(ranges):
    """Where the keep-ranges join in the finished clip (clip seconds): every place the cut took something out."""
    out, t = [], 0.0
    for a, b in ranges[:-1]:
        t += b - a
        out.append(round(t, 3))
    return out


# ----------------------------------------------------------------------------------------------- frame analysis
def sample_frames(src, t0, t1, fps, outdir, width=640):
    outdir.mkdir(parents=True, exist_ok=True)
    for old in outdir.glob("*.jpg"):
        old.unlink()
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{t0:.3f}", "-to", f"{t1:.3f}", "-i", src,
         "-vf", f"fps={fps},scale={width}:-2", "-q:v", "3", outdir / "%05d.jpg"])
    return [(t0 + (i + 0.5) / fps, f) for i, f in enumerate(sorted(outdir.glob("*.jpg")))]


_CASCADES = {}


def face_and_smile(img_path):
    """Largest frontal face as (x, y, w, h) fractions of the frame, plus a 0..1 smile score; (None, 0) if no face."""
    import cv2
    if not _CASCADES:
        _CASCADES["face"] = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        _CASCADES["smile"] = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_smile.xml")
    img = cv2.imread(str(img_path))
    if img is None:
        return None, 0.0
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    faces = _CASCADES["face"].detectMultiScale(gray, 1.1, 6, minSize=(int(h * FACE_MIN_H), int(h * FACE_MIN_H)))
    if len(faces) == 0:
        return None, 0.0
    x, y, fw, fh = max(faces, key=lambda f: f[2] * f[3])
    mouth = gray[y + fh // 2: y + fh, x: x + fw]
    smiles = _CASCADES["smile"].detectMultiScale(mouth, 1.7, 22, minSize=(fw // 4, fh // 10))
    smile = min(1.0, sum(sw for _, _, sw, _ in smiles) / max(1, fw) * 1.5) if len(smiles) else 0.0
    return (x / w, y / h, fw / w, fh / h), smile


_OCR = []


def ocr_engine():
    """The free text finder (RapidOCR on ONNX Runtime), offline after
    setup; its models live in the kit's own environment."""
    if not _OCR:
        from rapidocr import RapidOCR
        _OCR.append(RapidOCR(params={"Global.log_level": "critical"}))
    return _OCR[0]


def ocr_boxes(paths):
    """On-screen text per image. Boxes are fractions of the image, top-left origin."""
    import cv2
    engine, out = ocr_engine(), {}
    for p in paths:
        img = cv2.imread(str(p))
        boxes = []
        if img is not None:
            h, w = img.shape[:2]
            r = engine(img)
            for quad, txt, score in zip(r.boxes if r.boxes is not None else [], r.txts or (), r.scores or ()):
                xs, ys = [float(q[0]) for q in quad], [float(q[1]) for q in quad]
                boxes.append({"text": str(txt), "conf": float(score), "x": min(xs) / w, "y": min(ys) / h,
                              "w": (max(xs) - min(xs)) / w, "h": (max(ys) - min(ys)) / h})
        out[str(p)] = [b for b in boxes if b["h"] >= 0.012 and len(b["text"].strip()) >= 2]
    return out


def scene_cuts(src, t0, t1):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-ss", f"{t0:.3f}", "-to", f"{t1:.3f}", "-i", str(src),
                        "-vf", "select='gt(scene,0.30)',showinfo", "-an", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return sorted(t0 + float(m) for m in re.findall(r"pts_time:([\d.]+)", r.stderr))


def even(v):
    return int(round(v / 2) * 2)


def geometry(info, brand):
    """Where each layout puts the picture on the 1080x1920 screen and how wide a slice of the source it shows.

    Every slice uses the full source height; nothing is ever cropped tighter than that, and nothing is stretched.
    speaker: a 9:16 slice filling the screen. It needs a source at least 1920 pixels tall (a 1080p source would have to
             be stretched 1.78x, so it never gets this layout).
    card:    a 4:5 slice as a rounded card under the logo, shown at its own pixel size or smaller.
    framed:  the whole picture as a rounded card on the brand background, shrunk to fit between the logo and the
             captions (at most 62 percent of the screen height), for everything else."""
    W, H = info["w"], info["h"]
    chip = logo_chip_box(brand)
    top = even(chip["y"] + chip["h"] + OUT_H * 0.02)          # first row below the logo chip
    pw = min(even(OUT_W * 0.94), even(W))
    ph = even(pw * H / W)
    if ph > min(OUT_H * 0.62, H):                              # a tall source: fit the height, work out the width
        ph = even(min(OUT_H * 0.62, H))
        pw = even(ph * W / H)
    kw = min(even(OUT_W * 0.88), even(H * 4 / 5))
    return {
        "speaker": {"crop_w": even(H * 9 / 16), "dest": {"x": 0, "y": 0, "w": OUT_W, "h": OUT_H}},
        "card": {"crop_w": even(H * 4 / 5), "dest": {"x": (OUT_W - kw) // 2, "y": top, "w": kw, "h": even(kw * 5 / 4)}},
        "framed": {"crop_w": W, "dest": {"x": (OUT_W - pw) // 2,
                                         "y": max(top, even(OUT_H * brand.get("framed_center", 0.40) - ph / 2)),
                                         "w": pw, "h": ph}},
    }


def slice_unfit(kind, g, W, H, face):
    """Why a speaker or card slice cannot be used for this shot, or None when it can."""
    if g["crop_w"] > W:
        return "the source is too narrow for a vertical slice"
    if g["dest"]["h"] / H > MAX_ENLARGE + ROUNDING:
        return f"a {kind} slice of this {H}p source would be stretched {g['dest']['h'] / H:.2f}x"
    if face[2] * W > g["crop_w"] * 0.8:
        return "the face is wider than the vertical slice"
    return None


def plan_pieces(src, info, brand, ranges, work):
    """Split keep-ranges at scene cuts and choose a layout for every stretch of picture.

    A shot with a face in most samples gets the speaker layout, or the card layout when the face is a close-up or the
    speaker layout would stretch the picture. Inside such a shot, every stretch where on-screen
    text (a name title, a held-up book) would run past the slice switches to the framed layout, padded by one look on
    each side. Everything else is framed."""
    W, H = info["w"], info["h"]
    geo = geometry(info, brand)
    framed_geo = {"layout": "framed", "crop": [0, 0, W, H], "dest": geo["framed"]["dest"],
                  "enlarge": round(geo["framed"]["dest"]["h"] / H, 3)}
    shots = []
    for a, b in ranges:
        cuts = [c for c in scene_cuts(src, a, b) if a + 0.2 < c < b - 0.2]
        bounds = [a, *cuts, b]
        shots += list(zip(bounds, bounds[1:]))
    pieces = []
    for i, (a, b) in enumerate(shots):
        d = b - a
        fps = 4 if d >= 1 else min(24, 4 / max(d, 0.1))   # a short shot still gets at least four looks
        frames = sample_frames(src, a, b, fps, work / f"samples_{i:02d}")
        found = [(t, *face_and_smile(f)) for t, f in frames]
        faces = [(t, fb, sm) for t, fb, sm in found if fb]
        share = len(faces) / max(1, len(found))
        face = [sorted(fb[k] for _, fb, _ in faces)[len(faces) // 2] for k in range(4)] if faces else None
        base = {"face_share": round(share, 2), "smile_best": max([sm for _, _, sm in faces], default=0.0),
                "poster_t": max(faces, key=lambda x: x[2])[0] if faces else None,
                "face": [round(v, 4) for v in face] if face else None}
        framed = {**base, **framed_geo}
        kind, reason = None, "no speaker in this shot"
        if share >= SPEAKER_SHARE:
            for k in (["speaker", "card"] if face[3] <= FACE_MAX_H else ["card"]):
                g = geo[k]
                reason = slice_unfit(k, g, W, H, face)
                if not reason:
                    kind = k
                    break
        if not kind:
            pieces.append({"src_a": round(a, 3), "src_b": round(b, 3), **framed, "reason": reason})
            continue
        g = geo[kind]
        crop_w = g["crop_w"]
        why = ("head and shoulders, full source height" if kind == "speaker" else
               f"{'close-up source' if face[3] > FACE_MAX_H else 'smaller source'}: head and shoulders as a 4:5 card")
        xs = sorted(fb[0] + fb[2] / 2 for _, fb, _ in faces)
        x0 = int(min(max(xs[len(xs) // 2] * W - crop_w / 2, 0), W - crop_w)) // 2 * 2
        lo, hi = x0 / W, (x0 + crop_w) / W
        looks = frames[::2]
        text = ocr_boxes([f for _, f in looks])
        cut = [sorted({bx["text"] for bx in text.get(str(f), [])
                       if bx["x"] < lo + 0.005 or bx["x"] + bx["w"] > hi - 0.005}) for _, f in looks]
        bad = [bool(c) for c in cut]
        for k in [k for k, v in enumerate(list(bad)) if v]:    # pad every flagged look by one look on each side
            for j in (k - 1, k + 1):
                if 0 <= j < len(bad):
                    bad[j] = True
        edges = [a] + [(looks[k][0] + looks[k + 1][0]) / 2 for k in range(len(looks) - 1)] + [b]
        runs = []
        for k, flag in enumerate(bad):
            if runs and runs[-1][2] == flag:
                runs[-1][1] = edges[k + 1]
                runs[-1][3] |= set(cut[k])
            else:
                runs.append([edges[k], edges[k + 1], flag, set(cut[k])])
        for r in runs:                                          # a clean stretch under 1.5 s is not worth a switch
            if not r[2] and r[1] - r[0] < 1.5 and len(runs) > 1:
                r[2] = True
        merged = []
        for r in runs:
            if merged and merged[-1][2] == r[2]:
                merged[-1][1] = r[1]
                merged[-1][3] |= r[3]
            else:
                merged.append(list(r))
        for s, e, flagged, texts in merged:
            piece = {"src_a": round(s, 3), "src_b": round(e, 3)}
            if flagged:
                piece.update(framed, reason="on-screen text the vertical crop would cut: "
                             + (", ".join(sorted(texts)[:4]) or "next to a title"))
            else:
                piece.update(base, layout=kind, reason=why, crop=[x0, 0, crop_w, H], dest=g["dest"],
                             enlarge=round(g["dest"]["h"] / H, 3))
            pieces.append(piece)
    return pieces


# ----------------------------------------------------------------------------------------------- graphics
def key_background(img, hex_bg):
    """Turn a logo's solid background colour transparent (pixel-exact keying of the real file, no redraw)."""
    import numpy as np
    from PIL import Image
    a = np.asarray(img.convert("RGB")).astype("float32")
    bg = np.array(hex_rgb(hex_bg), dtype="float32")
    alpha = np.clip(np.abs(a - bg).max(axis=2) / 60.0, 0, 1)
    rgb = np.clip((a - (1 - alpha[..., None]) * bg) / np.maximum(alpha, 1e-3)[..., None], 0, 255)
    im = Image.fromarray(np.dstack([rgb, alpha * 255]).astype("uint8"), "RGBA")
    return im.crop(im.getbbox() or (0, 0, im.width, im.height))


def make_logo_chip(brand, work):
    """A liquid-glass chip with the real logo: translucent tint, soft top sheen, faint light border (no edge bar)."""
    from PIL import Image, ImageDraw
    logo = Image.open(brand["logo"]).convert("RGBA")
    logo = key_background(logo, brand["logo_key_background"]) if brand.get("logo_key_background") else \
        logo.crop(logo.getbbox() or (0, 0, logo.width, logo.height))
    box = logo_chip_box(brand)
    ch = box["h"]
    lh = int(ch * 0.62)
    logo = logo.resize((max(1, int(logo.width * lh / logo.height)), lh), Image.LANCZOS)
    pad = int(ch * 0.42)
    cw = (logo.width + 2 * pad + 1) // 2 * 2
    mask = Image.new("L", (cw, ch), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, cw - 1, ch - 1], radius=ch // 2, fill=255)
    tint = hex_rgb(brand.get("glass_tint", brand.get("background", "#000000")))
    body = Image.new("RGBA", (cw, ch), (*tint, 105))
    sheen = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sheen)
    for yy in range(ch // 2):
        sd.line([(0, yy), (cw, yy)], fill=(255, 255, 255, int(28 * (1 - yy / (ch / 2)))))
    chip = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    chip.paste(Image.alpha_composite(body, sheen), (0, 0), mask)
    ImageDraw.Draw(chip).rounded_rectangle([0, 0, cw - 1, ch - 1], radius=ch // 2, outline=(255, 255, 255, 64), width=2)
    chip.alpha_composite(logo, (pad, (ch - lh) // 2))
    chip.save(work / "logo_chip.png")
    mask.save(work / "logo_chip_mask.png")
    return {**box, "w": cw}


def logo_chip_box(brand):
    """Top-left place of the logo chip (even numbers: the video is 4:2:0)."""
    return {"x": even(OUT_W * 0.045), "y": even(OUT_H * 0.055), "h": even(OUT_H * brand.get("logo_chip_height", 0.044))}


def caption_font(brand, size):
    from PIL import ImageFont
    f = ImageFont.truetype(brand["caption_font"], size)
    if brand.get("caption_font_variation"):
        try:
            f.set_variation_by_name(brand["caption_font_variation"])
        except Exception:
            pass
    return f


def build_cues(words, brand):
    """Short caption cues (<= 3 words, <= caption_max_chars), breaking at punctuation and pauses."""
    proper = {p.lower(): p for p in brand.get("proper_words", [])}
    maxc = brand.get("caption_max_chars", 14)
    cues, cur = [], []

    def flush():
        if cur:
            cues.append({"words": list(cur), "start": cur[0]["start"], "end": cur[-1]["end"]})
            cur.clear()
    for i, w in enumerate(words):
        txt = re.sub(r"[,.;:]+$", "", w["text"].strip())
        txt = proper.get(norm_word(txt), txt)
        if cur and (len(" ".join(x["disp"] for x in cur)) + 1 + len(txt) > maxc or len(cur) >= 3):
            flush()
        cur.append({**w, "disp": txt})
        nxt = words[i + 1]["start"] - w["end"] if i + 1 < len(words) else 9
        if w["text"].strip().endswith((".", "?", "!", ",")) or nxt > 0.35:
            flush()
    flush()
    for i, c in enumerate(cues):
        nxt = cues[i + 1]["start"] if i + 1 < len(cues) else c["end"] + 0.4
        c["end"] = nxt if nxt - c["end"] < 0.5 else c["end"] + 0.15
    return cues


def render_cue_png(cue, brand, size, positive, path):
    from PIL import Image, ImageDraw, ImageFilter

    def measure(sz):
        f = caption_font(brand, sz)
        sp = f.getlength(" ")
        ws = [f.getlength(w["disp"]) for w in cue["words"]]
        return f, sp, ws, sum(ws) + sp * (len(ws) - 1)
    font, space, widths, total = measure(size)
    while total > OUT_W * 0.88 and size > 40:            # never wider than the safe area
        size = int(size * 0.92)
        font, space, widths, total = measure(size)
    text_rgb, acc_rgb = hex_rgb(brand.get("caption_color", "#FFFFFF")), hex_rgb(brand.get("accent", "#FFD400"))
    stroke_rgb = hex_rgb(brand.get("caption_outline", "#000000"))
    stroke, h = max(3, size // 14), int(size * 1.55)
    canvas = Image.new("RGBA", (OUT_W, h), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (OUT_W, h), (0, 0, 0, 0))
    d, sd = ImageDraw.Draw(canvas), ImageDraw.Draw(shadow)
    x, y = (OUT_W - total) / 2, (h - size) / 2 - size * 0.12
    for w, wd in zip(cue["words"], widths):
        col = acc_rgb if norm_word(w["disp"]) in positive else text_rgb
        sd.text((x + size * 0.04, y + size * 0.07), w["disp"], font=font, fill=(0, 0, 0, 170),
                stroke_width=stroke, stroke_fill=(0, 0, 0, 170))
        d.text((x, y), w["disp"], font=font, fill=(*col, 255), stroke_width=stroke, stroke_fill=(*stroke_rgb, 255))
        x += wd + space
    Image.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(size * 0.09)), canvas).save(path)
    return {"h": h, "size": size}


def make_mask(brand, dest, path):
    """Brand background with a rounded window where the picture shows (card and framed layouts)."""
    from PIL import Image, ImageDraw
    m = Image.new("RGBA", (OUT_W, OUT_H), (*hex_rgb(brand.get("background", "#000000")), 255))
    hole = Image.new("L", (OUT_W, OUT_H), 0)
    x, y, w, h = dest["x"], dest["y"], dest["w"], dest["h"]
    ImageDraw.Draw(hole).rounded_rectangle([x, y, x + w - 1, y + h - 1], radius=int(OUT_W * 0.028), fill=255)
    m.putalpha(hole.point(lambda v: 255 - v))
    m.save(path)


def render_headline_png(text, brand, path):
    """The clip's title above the framed picture: brand font and caption colour, at most two centred lines."""
    from PIL import Image, ImageDraw
    size = int(OUT_H * 0.034)
    while True:
        font = caption_font(brand, size)
        lines, cur = [], ""
        for w in text.split():
            trial = f"{cur} {w}".strip()
            if cur and font.getlength(trial) > OUT_W * 0.84:
                lines.append(cur)
                cur = w
            else:
                cur = trial
        lines.append(cur)
        if len(lines) <= 2 or size <= 40:
            break
        size = int(size * 0.9)
    lh = int(size * 1.22)
    img = Image.new("RGBA", (OUT_W, lh * len(lines) + int(size * 0.3)), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for k, line in enumerate(lines[:2]):
        d.text(((OUT_W - font.getlength(line)) / 2, k * lh), line, font=font,
               fill=(*hex_rgb(brand.get("caption_color", "#FFFFFF")), 255))
    img.save(path)
    return img.height


# ----------------------------------------------------------------------------------------------- render
def cmd_render(args):
    ensure_venv()
    proj = project_dir(args.slug)
    brand = load_brand()
    info = json.loads((proj / "meta.json").read_text(encoding="utf-8"))
    picks = json.loads((proj / "picks.json").read_text(encoding="utf-8"))["clips"]
    words = json.loads((proj / "words.json").read_text(encoding="utf-8"))["words"]
    src = proj / "source.mp4"
    size = int(brand.get("caption_size", 84) * (1.25 if args.bigger else 1.0))
    (proj / "out").mkdir(exist_ok=True)
    only = set(args.only or [])
    for n, pick in enumerate(picks, 1):
        cid = pick.get("id") or f"{n:02d}"
        if only and cid not in only:
            continue
        plan = render_clip(proj, brand, info, words, size, pick, cid)
        pieces, duration, out = plan["pieces"], plan["duration"], Path(plan["out"])
        print(f"{cid}: {duration:.1f}s, " + ", ".join(f"{p['layout']} {p['out_b'] - p['out_a']:.1f}s" for p in pieces)
              + f" -> {out.name}")
    return 0


def audio_chain(audio_end):
    """Stereo FIRST (a mono recording goes to both sides), then -16 LUFS measured on that stereo signal: normalising a
    mono track and playing it on two speakers would come out about 3 dB too loud. Then fade before the next word and
    silence to the end of the picture."""
    return (f"aformat=channel_layouts=stereo,loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000,"
            f"afade=t=out:st={max(0.0, audio_end - 0.12):.3f}:d=0.12,apad")


def render_clip(proj, brand, info, words, size, pick, cid):
    """Cut, lay out, caption and encode one clip; returns its plan (also kept in work/<id>/plan.json)."""
    src = proj / "source.mp4"
    work = proj / "work" / cid
    work.mkdir(parents=True, exist_ok=True)
    t_in, t_out = float(pick["in"]), float(pick["out"])
    ranges, cap_words, kept, dropped = plan_cut(words, t_in, t_out, info["duration"], levels(src, t_in - 1, t_out + 1))
    nxt = next((w for w in words if w["start"] >= kept[-1]["end"] + 0.01), None)   # first word after the clip
    pieces = plan_pieces(src, info, brand, ranges, work)
    t = 0.0
    for p in pieces:
        p["out_a"] = round(t, 3)
        t += p["src_b"] - p["src_a"]
        p["out_b"] = round(t, 3)
    duration = t
    positive = {norm_word(x) for x in pick.get("positive_words", [])}
    cues = build_cues(cap_words, brand)
    chip = make_logo_chip(brand, work)
    geo = geometry(info, brand)
    y_bottom = OUT_H * brand.get("caption_bottom", 0.84)
    for i, c in enumerate(cues):
        meta = render_cue_png(c, brand, size, positive, work / f"cue_{i:03d}.png")
        c.update(png=str(work / f"cue_{i:03d}.png"), h=meta["h"], size=meta["size"])
        mid = (c["start"] + c["end"]) / 2
        piece = next((p for p in pieces if p["out_a"] <= mid < p["out_b"]), pieces[-1])
        y_top = y_bottom - c["h"]
        c["chin_y"] = None
        if piece["layout"] in ("speaker", "card"):     # always below the chin, with room to breathe
            dy, dh = piece["dest"]["y"], piece["dest"]["h"]
            chin = dy + (piece["face"][1] + piece["face"][3]) * dh
            y_top = min(max(y_top, chin + piece["face"][3] * dh * 0.30), OUT_H * 0.92 - c["h"])
            c["chin_y"] = int(chin)
        c.update(y=int(y_top), layout=piece["layout"])
    last_word_end = cap_words[-1]["end"] if cap_words else duration
    audio_end = duration
    if nxt:   # fade the audio out before the next sentence can start, while the picture keeps its tail
        audio_end = min(duration, last_word_end + max(0.08, nxt["start"] - kept[-1]["end"] - 0.03))
    fps = info["fps_str"]
    inputs = []

    def add_input(path, loop=True):
        inputs.extend((["-loop", "1"] if loop else []) + ["-i", path])
        return inputs.count("-i") - 1
    add_input(src, loop=False)
    masks = {}
    for kind in ("card", "framed"):
        if any(p["layout"] == kind for p in pieces):
            make_mask(brand, geo[kind]["dest"], work / f"mask_{kind}.png")
            masks[kind] = work / f"mask_{kind}.png"
    i_chip, i_chip_mask = add_input(work / "logo_chip.png"), add_input(work / "logo_chip_mask.png")
    framed = [p for p in pieces if p["layout"] == "framed"]
    headline = None
    if framed and pick.get("title"):     # the framed picture leaves room above it: say what the clip is about
        hh = render_headline_png(pick["title"], brand, work / "headline.png")
        hy = geo["framed"]["dest"]["y"] - int(OUT_H * 0.025) - hh
        if hy > chip["y"] + chip["h"] + int(OUT_H * 0.02):
            headline = {"y": hy, "h": hh, "text": pick["title"]}
    bg = brand.get("background", "#000000").lstrip("#")
    fc = []
    for i, p in enumerate(pieces):
        a, b = p["src_a"], p["src_b"]
        d = b - a
        x0, y0, cw, chh = p["crop"]
        dst = p["dest"]
        chain = (f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS,crop={cw}:{chh}:{x0}:{y0},"
                 f"scale={dst['w']}:{dst['h']}:flags=lanczos,setsar=1,fps={fps}")
        if (dst["w"], dst["h"]) == (OUT_W, OUT_H):
            fc.append(f"{chain},format=yuv420p[v{i}]")
        else:
            im = add_input(masks[p["layout"]])
            fc.append(f"{chain}[p{i}]")
            fc.append(f"color=c=0x{bg}:s={OUT_W}x{OUT_H}:r={fps}:d={d:.3f}[bg{i}]")
            fc.append(f"[bg{i}][p{i}]overlay={dst['x']}:{dst['y']}:shortest=1[pb{i}]")
            fc.append(f"[pb{i}][{im}:v]overlay=0:0:shortest=1,format=yuv420p[v{i}]")
        fc.append(f"[0:a]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS,"
                  f"afade=t=in:d=0.012,afade=t=out:st={max(0, d - 0.012):.3f}:d=0.012[a{i}]")
    fc.append("".join(f"[v{i}][a{i}]" for i in range(len(pieces))) + f"concat=n={len(pieces)}:v=1:a=1[vc][ac]")
    cx, cy, cw_, ch_ = chip["x"], chip["y"], chip["w"], chip["h"]
    fc += ["[vc]split[vbase][vfrost]", f"[vfrost]crop={cw_}:{ch_}:{cx}:{cy},boxblur=20:2[blr]",
           f"[{i_chip_mask}:v]scale={cw_}:{ch_},format=gray[chm]", "[blr][chm]alphamerge[glass]",
           f"[vbase][glass]overlay={cx}:{cy}[vg]", f"[vg][{i_chip}:v]overlay={cx}:{cy}:shortest=1[l0]"]
    last = "l0"
    for i, c in enumerate(cues):
        ic = add_input(c["png"])
        fc.append(f"[{last}][{ic}:v]overlay=0:{c['y']}:enable='between(t,{c['start']:.3f},{c['end']:.3f})'"
                  f":shortest=1[o{i}]")
        last = f"o{i}"
    if headline:
        ih = add_input(work / "headline.png")
        when = "+".join(f"between(t,{p['out_a']:.3f},{p['out_b']:.3f})" for p in framed)
        fc.append(f"[{last}][{ih}:v]overlay=0:{headline['y']}:enable='{when}':shortest=1[hl]")
        last = "hl"
    fc.append(f"[{last}]format=yuv420p[vout]")
    fc.append(f"[ac]{audio_chain(audio_end)}[aout]")
    out = proj / "out" / f"{re.sub(r'[^A-Za-z0-9]+', '', brand.get('name', 'brand'))}_{cid}.mp4"
    (work / "filter.txt").write_text(encoding="utf-8", data=";\n".join(fc))
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *inputs, filter_file_option(), work / "filter.txt",
         "-map", "[vout]", "-map", "[aout]", "-t", f"{duration:.3f}", "-c:v", "libx264", "-preset", "medium",
         "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out])
    plan = {"id": cid, "title": pick.get("title", ""), "source_in": pick["in"], "source_out": pick["out"],
            "out": str(out), "duration": round(duration, 3), "last_word_end": round(last_word_end, 3),
            "audio_end": round(audio_end, 3), "caption_size": size, "logo": chip, "dropped_words": dropped,
            "words": cap_words, "cuts": cut_times(ranges), "ranges": ranges,
            "geometry": geo, "headline": headline, "pieces": pieces,
            "cues": [{**{k2: c[k2] for k2 in ("start", "end", "y", "h", "size", "layout", "chin_y")},
                      "text": " ".join(w["disp"] for w in c["words"])} for c in cues]}
    (work / "plan.json").write_text(encoding="utf-8", data=json.dumps(plan, indent=1))
    return plan


# ----------------------------------------------------------------------------------------------- quality checks
def lap_var(img):
    import cv2
    return float(cv2.Laplacian(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var())


def grab(path, t, scale=None):
    import cv2
    import numpy as np
    vf = ["-vf", f"scale={scale}"] if scale else []
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(path),
                        "-frames:v", "1", *vf, "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True)
    return cv2.imdecode(np.frombuffer(r.stdout, "uint8"), cv2.IMREAD_COLOR) if r.stdout else None


def loudness(path):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128=peak=true:framelog=quiet",
                        "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    i = re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)
    tp = re.findall(r"Peak:\s+(-?[\d.]+) dBFS", r.stderr)
    return (float(i[-1]) if i else None), (float(tp[-1]) if tp else None)


def sharpness(plan, src):
    """Detail kept vs the source (1.0 = all of it), worst piece of the clip: the delivered picture and the same
    source pixels, compared at the smaller of the two sizes with sensor grain smoothed out."""
    import cv2
    out = Path(plan["out"])
    ratios = []
    for p in plan["pieces"]:
        tm = (p["out_a"] + p["out_b"]) / 2
        o, s = grab(out, tm), grab(src, p["src_a"] + (tm - p["out_a"]))
        if o is None or s is None:
            continue
        x0, y0, cw, chh = p["crop"]
        dst = p["dest"]
        s = s[y0:y0 + chh, x0:x0 + cw]
        o = o[dst["y"]: dst["y"] + dst["h"], dst["x"]: dst["x"] + dst["w"]]
        size = (min(cw, dst["w"]), min(chh, dst["h"]))
        s = cv2.resize(s, size, interpolation=cv2.INTER_AREA)
        o = cv2.resize(o, size, interpolation=cv2.INTER_AREA)
        if p["layout"] == "speaker":    # the band below the logo and above the captions
            band = slice(int(size[1] * 0.15), int(size[1] * 0.60))
            s, o = s[band], o[band]
        else:                           # leave out the rounded corners
            s, o = s[8:-8, 8:-8], o[8:-8, 8:-8]
        s, o = cv2.GaussianBlur(s, (0, 0), 1.0), cv2.GaussianBlur(o, (0, 0), 1.0)   # detail, not sensor grain
        if lap_var(s) > 0.5:                     # skip only a flat frame (a fade or a black card)
            ratios.append(lap_var(o) / lap_var(s))
    return min(ratios) if ratios else 1.0


def words_whole(plan, heard, audio=None):
    """Every word whole (a lesson in Nate Herk's editing playbook, MIT): what the finished clip is heard saying against
    the words the cut planned to keep, both normalised like norm_word. A word next to a cut, or the clip's first or
    last word, that is missing or heard as something else (a clipped word comes back as another word: "exploring" as
    "wearing") fails the clip unless the source `audio` shows its sound whole: where its sound really begins (after a
    cut) or ends (before one) lies inside the kept audio, and the cut lands in quiet. Then Whisper only heard it
    differently ("we're" as "where"), and it is a note. Fewer than WORDS_AGREE of the planned words heard fails.
    Returns (ok, detail)."""
    planned = plan.get("words") or []
    if not planned:
        return False, "the plan has no word list: render this clip again"
    a, b = [norm_word(w["text"]) for w in planned], [norm_word(w["text"]) for w in heard]
    got, heard_as = set(), {}
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal" or "".join(a[i1:i2]) == "".join(b[j1:j2]):    # "game changer" heard as "gamechanger"
            got.update(range(i1, i2))
        elif tag == "replace":
            heard_as.update({i: " ".join(b[j1:j2]) for i in range(i1, i2)})
    n, ranges = len(planned), plan.get("ranges") or []
    sides = {}                                    # word -> the sides of kept ranges that are cuts next to it
    sides.setdefault(0, []).append(("after", 0))
    sides.setdefault(n - 1, []).append(("before", len(ranges) - 1))
    for j, c in enumerate(plan.get("cuts", [])):  # the last word before each cut and the first one after it
        k = next((i for i, w in enumerate(planned) if w["start"] >= c), n)
        if k - 1 >= 0:
            sides.setdefault(k - 1, []).append(("before", j))
        if k < n:
            sides.setdefault(k, []).append(("after", j + 1))

    def sound_whole(i):
        if not (audio and ranges and "src" in planned[i]):
            return False
        s, e = planned[i]["src"]
        for side, j in sides[i]:
            a, b = ranges[j]
            if side == "after":
                lo = planned[i - 1]["src"][1] if i else s - 1.0
                ok = a <= sound_edge(audio, s, -1, lo) and quiet_at(audio, a, "after")
            else:
                hi = planned[i + 1]["src"][0] if i + 1 < n else e + 1.0
                ok = sound_edge(audio, e, 1, hi) <= b and quiet_at(audio, b, "before")
            if not ok:
                return False
        return True
    lost = [i for i in range(n) if i not in got]
    whole = [i for i in lost if i in sides and sound_whole(i)]
    at_cut = [i for i in lost if i in sides and i not in whole]
    share = len(got) / n

    def named(ids):
        return ", ".join(f"'{planned[i]['text']}' at {planned[i]['start']:.1f}s"
                         + (f" (heard '{heard_as[i]}')" if heard_as.get(i) else "") for i in ids[:3])
    heard_share = f"{share:.0%} of {len(planned)} words heard (floor {WORDS_AGREE:.0%})"
    if at_cut:
        return False, f"missing or clipped at a cut: {named(at_cut)}; {heard_share}"
    if share < WORDS_AGREE:
        return False, f"{heard_share}; first missing: {named(lost)}"
    notes = [f"'{planned[i]['text']}' " + (f"heard as '{heard_as[i]}'" if heard_as.get(i) else "not heard")
             + f" at {planned[i]['start']:.1f}s: sound intact at the cut" for i in whole]
    rest = [i for i in lost if i not in whole]
    return True, (f"{heard_share}, every word at the {len(plan.get('cuts', []))} cut(s) and both ends whole"
                  + "".join(f"; {x}" for x in notes) + (f"; heard differently: {named(rest)}" if rest else ""))


def qc_clip(plan, src, work, whisper="small", language=None):
    """Every check runs locally; none needs a key. A clip that fails any check is not done."""
    import cv2
    out = Path(plan["out"])
    info = media_info(out)
    res = {}

    def check(name, ok, detail):
        res[name] = {"pass": bool(ok), "detail": detail}

    streams = ffprobe_json(out)["streams"]
    durs = {s["codec_type"]: float(s.get("duration", 0)) for s in streams}
    chans = next((int(s.get("channels", 0)) for s in streams if s["codec_type"] == "audio"), 0)
    check("size", (info["w"], info["h"]) == (OUT_W, OUT_H) and abs(durs.get("video", 0) - durs.get("audio", 0)) < 0.08
          and chans == 2, f"{info['w']}x{info['h']} at {info['fps']} fps, video {durs.get('video', 0):.2f}s, "
          f"audio {durs.get('audio', 0):.2f}s, {chans} audio channels (stereo needed)")
    worst = max(p["enlarge"] for p in plan["pieces"])
    check("no_upscale", worst <= MAX_ENLARGE + ROUNDING, f"largest enlargement {worst:.2f}x (never stretched: limit 1.00x)")
    sharp = sharpness(plan, src)
    check("sharpness", sharp >= SHARP_FLOOR, f"detail kept vs the source: {sharp:.0%} (floor {SHARP_FLOOR:.0%})")
    bad = []      # framing: head and shoulders, headroom, the face never at an edge
    for p in [p for p in plan["pieces"] if p["layout"] in ("speaker", "card")]:
        dst = p["dest"]
        for f in (0.25, 0.5, 0.75):
            tm = p["out_a"] + (p["out_b"] - p["out_a"]) * f
            fr = grab(out, tm, "540:960")
            if fr is None:
                continue
            cv2.imwrite(str(work / "qc_face.jpg"), fr)
            fb, _ = face_and_smile(work / "qc_face.jpg")
            if not fb:
                continue
            top = (fb[1] * OUT_H - dst["y"]) / dst["h"]
            if not 0.12 <= fb[3] <= 0.40:
                bad.append(f"{tm:.1f}s face is {fb[3]:.0%} of the screen height")
            if top < 0.05:
                bad.append(f"{tm:.1f}s no headroom")
            if fb[0] * OUT_W < dst["x"] + 0.01 * OUT_W or (fb[0] + fb[2]) * OUT_W > dst["x"] + dst["w"] - 0.01 * OUT_W:
                bad.append(f"{tm:.1f}s face touches the edge")
    check("framing", not bad, "; ".join(bad) or "head and shoulders, headroom kept")
    shots, t = {}, 0.4    # nothing cut off: no on-screen text runs past the edge of a vertical slice
    while t < plan["duration"] - 0.1:
        p = next((q for q in plan["pieces"] if q["out_a"] <= t < q["out_b"]), None)
        fr = grab(out, t)
        if fr is not None and p:
            fp = work / f"qc_{t:06.2f}.jpg"
            cv2.imwrite(str(fp), fr)
            shots[str(fp)] = (t, p)
        t += 1.0
    found = ocr_boxes(list(shots))
    lg = plan["logo"]
    cap_top = min([c["y"] for c in plan["cues"]], default=OUT_H) / OUT_H
    cut = []
    for f, boxes in found.items():
        t, p = shots[f]
        if p["layout"] == "framed":     # the whole source picture is shown; nothing of it is cut
            continue
        dst = p["dest"]
        lo, hi = dst["x"] / OUT_W, (dst["x"] + dst["w"]) / OUT_W
        for bx in boxes:
            in_logo = bx["y"] * OUT_H < lg["y"] + lg["h"] + 10 and bx["x"] * OUT_W < lg["x"] + lg["w"] + 10
            in_caption = bx["y"] + bx["h"] / 2 >= cap_top - 0.01
            if not in_logo and not in_caption and (bx["x"] < lo + 0.012 or bx["x"] + bx["w"] > hi - 0.012):
                cut.append(f"'{bx['text'][:30]}' at {t:.1f}s")
    looked = len(found)
    check("nothing_cut_off", looked and not cut, "; ".join(sorted(set(cut))[:5]) or
          f"no on-screen text runs past the edge of the picture ({looked} frames read)")
    cap_bad = []  # captions: big, lower third, never on the mouth or chin
    for c in plan["cues"]:
        mid = c["y"] + c["h"] / 2
        if not 0.66 * OUT_H <= mid <= 0.92 * OUT_H:
            cap_bad.append(f"'{c['text']}' sits at {mid / OUT_H:.0%} of the height")
        if c["size"] < 0.035 * OUT_H:
            cap_bad.append(f"'{c['text']}' is only {c['size']}px")
        if c["chin_y"] and c["y"] < c["chin_y"]:
            cap_bad.append(f"'{c['text']}' overlaps the chin")
    sizes = sorted({c["size"] for c in plan["cues"]}) or [0]
    check("captions", not cap_bad, "; ".join(cap_bad[:4]) or f"{sizes[0]}-{sizes[-1]}px, lower third, below the chin")
    fr = grab(out, plan["duration"] / 2)
    roi = fr[lg["y"]: lg["y"] + lg["h"], lg["x"]: lg["x"] + lg["w"]] if fr is not None else None
    ok_logo = roi is not None and float(roi.std()) > 12
    check("logo", ok_logo, f"logo chip top left, {lg['w']}x{lg['h']}px" if ok_logo else "logo region is empty")
    tail = plan["duration"] - plan["last_word_end"]
    check("tail", tail >= MIN_TAIL, f"{tail:.2f}s after the last word (floor {MIN_TAIL}s)")
    check("words", *words_whole(plan, hear(out, whisper, language)[0],
                                levels(src, float(plan["source_in"]) - 1, float(plan["source_out"]) + 1)))
    i_lufs, tp = loudness(out)
    check("loudness", i_lufs is not None and -17.5 <= i_lufs <= -14.5 and (tp is None or tp <= -1.0),
          f"{i_lufs} LUFS, true peak {tp} dBFS")
    return res


def cmd_qc(args):
    ensure_venv()
    proj = project_dir(args.slug)
    meta = json.loads((proj / "words.json").read_text(encoding="utf-8"))
    report, failed = {}, 0
    for plan_file in sorted((proj / "work").glob("*/plan.json")):
        plan = json.loads(plan_file.read_text(encoding="utf-8"))
        res = qc_clip(plan, proj / "source.mp4", plan_file.parent, meta.get("model", "small"), meta.get("language"))
        report[plan["id"]] = res
        bad = [k for k, v in res.items() if not v["pass"]]
        failed += bool(bad)
        print(f"{plan['id']}: {'PASS' if not bad else 'FAIL ' + ', '.join(bad)}")
        for k, v in res.items():
            print(f"    {'ok ' if v['pass'] else 'BAD'} {k:16} {v['detail']}")
    (proj / "qc.json").write_text(encoding="utf-8", data=json.dumps(report, indent=1))
    return 1 if failed else 0


def cmd_sheet(args):
    ensure_venv()
    import cv2
    import numpy as np
    proj = project_dir(args.slug)
    rev = proj / "review"
    rev.mkdir(exist_ok=True)
    for plan_file in sorted((proj / "work").glob("*/plan.json")):
        plan = json.loads(plan_file.read_text(encoding="utf-8"))
        out, n = Path(plan["out"]), 6
        tiles = [grab(out, plan["duration"] * (i + 0.5) / n, "360:640") for i in range(n)]
        strip = np.full((640, 368 * n - 8, 3), 255, "uint8")
        for i, t in enumerate(tiles):
            if t is not None:
                strip[:, i * 368: i * 368 + 360] = t
        cv2.imwrite(str(rev / f"{plan['id']}.jpg"), strip)
        speakers = [p for p in plan["pieces"] if p["layout"] in ("speaker", "card") and p.get("poster_t") is not None
                    and p["src_a"] <= p["poster_t"] < p["src_b"]]
        if speakers:   # cover frame: the speaker moment with the warmest expression
            p = max(speakers, key=lambda q: q.get("smile_best", 0))
            fr = grab(out, p["out_a"] + (p["poster_t"] - p["src_a"]))
            if fr is not None:
                cv2.imwrite(str(rev / f"{plan['id']}_cover.jpg"), fr)
        print(rev / f"{plan['id']}.jpg")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("doctor", "setup", "fetch-model"):
        s = sub.add_parser(name)
        s.add_argument("--model", default="small", help="faster-whisper model size (default small)")
    s = sub.add_parser("ingest")
    s.add_argument("source")
    s.add_argument("slug")
    s = sub.add_parser("transcribe")
    s.add_argument("slug")
    s.add_argument("--model", default="small")
    s.add_argument("--language", default=None, help="e.g. en; default: detect")
    s = sub.add_parser("render")
    s.add_argument("slug")
    s.add_argument("--bigger", action="store_true", help="captions 25 percent bigger than the brand default")
    s.add_argument("--only", nargs="*")
    for name in ("qc", "sheet"):
        sub.add_parser(name).add_argument("slug")
    a = ap.parse_args()
    return {"doctor": cmd_doctor, "setup": cmd_setup, "fetch-model": cmd_fetch_model, "ingest": cmd_ingest,
            "transcribe": cmd_transcribe, "render": cmd_render, "qc": cmd_qc, "sheet": cmd_sheet}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
