"""The kit's promises that need no video: never stretched, the framed picture fits between the logo and the captions,
fillers are cut only between phrases, the word after a pause keeps its start, every word stays whole at a cut (and
the audio, not Whisper's spelling, decides whether it was cut), setup refuses anything but a Mac, the CI picks helper
finds the kit folder the same way the kit does.

    python3 -m unittest discover tests

Run with the kit's own Python (clip-kit/.venv/bin/python3, CLIP_KIT_HOME set) and the words test also hears real
speech through the kit's Whisper; without it that one test is skipped.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "plugins/goagency-clip-kit/scripts/clipkit.py"
spec = importlib.util.spec_from_file_location("clipkit", KIT)
ck = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ck)

BRAND = json.loads((ROOT / "plugins/goagency-clip-kit/brand-template/brand.json").read_text(encoding="utf-8"))
TOL = 0.005                                  # the most rounding the kit may allow; anything above is a stretch
SOURCES = [(1920, 1080), (1280, 720), (854, 480), (3840, 2160), (1080, 1920), (720, 1280), (1440, 1079), (1080, 1080)]
MEDIUM_SHOT = [0.42, 0.25, 0.16, 0.30]      # face box (x, y, w, h) as fractions of the frame
WHISPER = (next((s for s in ("base", "small") if ck.model_ready(s)), None)
           if importlib.util.find_spec("faster_whisper") else None)      # the kit's own Whisper, when it is set up


def words_at(spec):
    """Word timings like words.json: (text, start, end)."""
    return [{"text": t, "start": a, "end": b} for t, a, b in spec]


def plan_for(words, ranges):
    """The part of plan.json the words check reads, for words (source times) and the kept ranges (source seconds)."""
    def to_clip(t):
        out = 0.0
        for a, b in ranges:
            if t >= b:
                out += b - a
            elif t > a:
                return out + t - a
            else:
                return out
        return out
    return {"words": [dict(w, start=round(to_clip(w["start"]), 3), end=round(to_clip(w["end"]), 3),
                           src=[w["start"], w["end"]]) for w in words], "cuts": ck.cut_times(ranges), "ranges": ranges}


def caption_top(brand, bigger=True):
    """Where the highest caption starts, the way render places it (render_cue_png makes a cue 1.55x its size tall)."""
    size = int(brand.get("caption_size", 84) * (1.25 if bigger else 1.0))
    return ck.OUT_H * brand.get("caption_bottom", 0.84) - int(size * 1.55)


class NeverStretched(unittest.TestCase):
    def test_the_kit_allows_rounding_only(self):
        self.assertEqual(ck.MAX_ENLARGE, 1.0)
        self.assertLessEqual(ck.ROUNDING, TOL)

    def test_every_usable_layout_is_at_most_its_own_pixel_size(self):
        for w, h in SOURCES:
            geo = ck.geometry({"w": w, "h": h}, BRAND)
            for kind in ("speaker", "card"):
                if ck.slice_unfit(kind, geo[kind], w, h, MEDIUM_SHOT) is None:
                    self.assertLessEqual(geo[kind]["dest"]["h"] / h, 1.0 + TOL, (w, h, kind))
            self.assertLessEqual(geo["framed"]["dest"]["h"] / h, 1.0 + TOL, (w, h, "framed"))
            self.assertLessEqual(geo["framed"]["dest"]["w"] / w, 1.0 + TOL, (w, h, "framed"))

    def test_a_1080p_speaker_becomes_a_card_not_a_stretched_full_screen(self):
        geo = ck.geometry({"w": 1920, "h": 1080}, BRAND)
        reason = ck.slice_unfit("speaker", geo["speaker"], 1920, 1080, MEDIUM_SHOT)
        self.assertIsNotNone(reason)
        self.assertIn("stretched", reason)
        self.assertIsNone(ck.slice_unfit("card", geo["card"], 1920, 1080, MEDIUM_SHOT))

    def test_a_4k_speaker_may_fill_the_screen(self):
        geo = ck.geometry({"w": 3840, "h": 2160}, BRAND)
        self.assertIsNone(ck.slice_unfit("speaker", geo["speaker"], 3840, 2160, MEDIUM_SHOT))


class FramedFits(unittest.TestCase):
    def test_framed_picture_sits_below_the_logo_and_above_the_captions(self):
        chip = ck.logo_chip_box(BRAND)
        bottom_limit = caption_top(BRAND)
        for w, h in SOURCES:
            d = ck.geometry({"w": w, "h": h}, BRAND)["framed"]["dest"]
            self.assertGreaterEqual(d["y"], chip["y"] + chip["h"], (w, h))
            self.assertLessEqual(d["y"] + d["h"], bottom_limit, (w, h))
            self.assertLessEqual(d["x"] + d["w"], ck.OUT_W, (w, h))
            self.assertGreaterEqual(d["x"], 0, (w, h))


class StereoLoudness(unittest.TestCase):
    def test_a_mono_recording_is_delivered_as_stereo_at_minus_16_lufs(self):
        # a mono track normalised as mono plays about 3 dB too loud on two speakers; the kit makes it stereo first
        with tempfile.TemporaryDirectory() as tmp:
            mono, out = Path(tmp) / "mono.wav", Path(tmp) / "out.m4a"
            ck.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "anoisesrc=color=pink:amplitude=0.2:sample_rate=48000:duration=6", "-ac", "1", mono])
            self.assertEqual(ck.ffprobe_json(mono)["streams"][0]["channels"], 1)
            ck.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", mono, "-af", ck.audio_chain(6.0),
                    "-t", "6", "-c:a", "aac", "-b:a", "192k", out])
            self.assertEqual(ck.ffprobe_json(out)["streams"][0]["channels"], 2)
            lufs, _ = ck.loudness(out)                     # measured on the delivered file
            self.assertIsNotNone(lufs)
            self.assertTrue(-17.5 <= lufs <= -14.5, lufs)


class FillersBetweenPhrases(unittest.TestCase):
    def test_a_filler_inside_a_phrase_stays(self):
        # Whisper's words inside one phrase touch; cutting "um" out of it would clip "is" and "really"
        touching = words_at([("This", 0.0, 0.2), ("is", 0.2, 0.4), ("um", 0.4, 0.7), ("really", 0.7, 1.0),
                             ("good.", 1.0, 1.4)])
        short_gap = words_at([("This", 0.0, 0.2), ("is", 0.2, 0.4), ("um", 0.4 + ck.FILLER_PAUSE - 0.04, 0.7),
                              ("really", 0.7, 1.0), ("good.", 1.0, 1.4)])     # a gap shorter than a breath is no pause
        double = words_at([("It", 0.0, 0.2), ("um", 0.2, 0.4), ("um", 0.4, 0.6), ("works.", 0.6, 1.0)])
        for words in (touching, short_gap, double):
            ranges, _, kept, dropped = ck.plan_cut(words, 0.0, words[-1]["end"])
            self.assertEqual(dropped, [], words)
            self.assertEqual([w["text"] for w in kept], [w["text"] for w in words])
            self.assertEqual(len(ranges), 1, ranges)        # one piece: nothing was cut out of the phrase

    def test_a_filler_after_a_full_stop_or_beside_a_pause_is_cut(self):
        after_stop = words_at([("Done.", 0.0, 0.4), ("Um", 0.4, 0.7), ("next", 0.7, 1.0), ("step.", 1.0, 1.4)])
        pause_before = words_at([("and", 0.0, 0.3), ("then", 0.3, 0.6), ("um", 0.9, 1.1), ("we", 1.1, 1.3),
                                 ("start.", 1.3, 1.7)])
        pause_after = words_at([("so", 0.0, 0.3), ("um", 0.3, 0.6), ("we", 0.9, 1.1), ("start.", 1.1, 1.5)])
        for words in (after_stop, pause_before, pause_after):
            _, cap, kept, dropped = ck.plan_cut(words, 0.0, words[-1]["end"])
            self.assertEqual([d.lower() for d in dropped], ["um"], words)
            self.assertNotIn("um", [ck.norm_word(w["text"]) for w in kept])
            self.assertLess(cap[-1]["end"], words[-1]["end"])   # the clip got shorter by the filler

    def test_a_retake_inside_a_phrase_still_goes(self):
        words = words_at([("I", 0.0, 0.1), ("think", 0.1, 0.4), ("I", 0.4, 0.5), ("think", 0.5, 0.8), ("so.", 0.8, 1.1)])
        self.assertEqual(ck.plan_cut(words, 0.0, 1.1)[3], ["I", "think"])


class LeadInAfterAPause(unittest.TestCase):
    def test_a_word_after_a_long_pause_keeps_a_lead_in(self):
        # without the audio: at least 0.20 s before Whisper's start; the breath after the last phrase is unchanged
        words = words_at([("Ready.", 0.0, 0.5), ("Now", 1.5, 1.8), ("go.", 1.8, 2.1)])      # a 1.0 s pause
        ranges = ck.plan_cut(words, 0.0, 2.1)[0]
        self.assertEqual(len(ranges), 2, ranges)                     # the pause is still trimmed
        self.assertLessEqual(ranges[1][0], 1.5 - 0.20 + 1e-6, ranges)
        self.assertEqual(ranges[0][1], round(0.5 + 0.20 * 0.55, 3))

    def test_the_audio_decides_where_the_word_after_a_pause_starts(self):
        # Whisper puts "Now" at 2.0 s, its sound starts at 1.54 s (Whisper is often late after a pause), and a soft
        # breath sits at 1.24 to 1.38 s: the clip must start again in the quiet between the two
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "source.wav"
            tone = ("0.3*sin(2*PI*220*t)*(between(t,0,0.5)+between(t,1.54,2.3))"
                    "+0.02*sin(2*PI*150*t)*between(t,1.24,1.38)+0.0005*(random(0)-0.5)")
            ck.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    f"aevalsrc='{tone}':s=48000:d=2.6", src])
            words = words_at([("Ready.", 0.0, 0.5), ("Now", 2.0, 2.15), ("go.", 2.15, 2.3)])
            ranges = ck.plan_cut(words, 0.0, 2.3, 2.6, ck.levels(src, -1.0, 3.3))[0]
            self.assertEqual(len(ranges), 2, ranges)                 # the pause is still trimmed
            self.assertLessEqual(ranges[1][0], 1.54 - 0.10, ranges)  # the word's whole sound, quiet before it
            self.assertGreaterEqual(ranges[1][0], 1.38 - 1e-6, ranges)   # and the cut is not inside the breath


class WordsAtACutAskTheAudio(unittest.TestCase):
    """A word next to a cut that Whisper hears differently fails only when the source audio shows its sound was cut."""
    # "Ready." 0.2-0.5 s; a soft breath 1.24-1.38 s; "Now" from 1.54 s with a 60 ms dip inside it; ten more words
    WORDS = words_at([("Ready.", 0.2, 0.5), ("Now", 1.54, 1.9)] + [(w, 1.9 + 0.1 * i, 2.0 + 0.1 * i) for i, w in
                     enumerate("we go on and on and on to the end.".split())])
    KEPT = [(0.0, 0.61), (1.40, 3.35)]              # both cuts in quiet: after "Ready." and before "Now"

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        src = Path(cls.tmp.name) / "source.wav"
        tone = ("0.3*sin(2*PI*220*t)*(between(t,0.2,0.5)+between(t,1.54,1.66)+between(t,1.72,2.9))"
                "+0.02*sin(2*PI*150*t)*between(t,1.24,1.38)+0.0005*(random(0)-0.5)")
        ck.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                f"aevalsrc='{tone}':s=48000:d=3.4", src])
        cls.audio = ck.levels(src, -1.0, 4.4)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def heard(self, swap):                          # what Whisper heard: every word, one of them as another word
        return [dict(w, text=swap.get(w["text"], w["text"].lower().strip("."))) for w in self.WORDS]

    def test_a_word_heard_differently_with_its_sound_kept_passes_with_a_note(self):
        for word, heard_as in (("Now", "how"), ("Ready.", "steady")):        # after a cut, and before one
            ok, detail = ck.words_whole(plan_for(self.WORDS, self.KEPT), self.heard({word: heard_as}), self.audio)
            self.assertTrue(ok, detail)
            self.assertIn(f"'{word}' heard as '{heard_as}'", detail)
            self.assertIn("sound intact at the cut", detail)

    def test_the_same_word_with_its_sound_cut_fails(self):
        for ranges, word, heard_as in (([(0.0, 0.61), (1.68, 3.35)], "Now", "how"),     # resumes inside "Now"
                                       ([(0.0, 0.61), (1.30, 3.35)], "Now", "how"),     # resumes inside the breath
                                       ([(0.0, 0.40), (1.40, 3.35)], "Ready.", "steady")):   # stops inside "Ready."
            ok, detail = ck.words_whole(plan_for(self.WORDS, ranges), self.heard({word: heard_as}), self.audio)
            self.assertFalse(ok, (ranges, detail))
            self.assertIn(f"missing or clipped at a cut: '{word}'", detail)


class EveryWordWhole(unittest.TestCase):
    # eleven planned words, one cut at 1.11 s between "easy." and "Hearing": losing one word still leaves 91 percent,
    # so only the rule for the words at a cut can catch it
    PLAN = {"words": words_at([("Cutting", 0.12, 0.5), ("is", 0.5, 0.62), ("easy.", 0.62, 1.0), ("Hearing", 1.2, 1.6),
                               ("every", 1.6, 1.85), ("word", 1.85, 2.1), ("whole", 2.1, 2.4), ("matters", 2.4, 2.8),
                               ("most", 2.8, 3.0), ("of", 3.0, 3.1), ("all.", 3.1, 3.5)]), "cuts": [1.11]}

    def test_a_word_dropped_at_a_cut_fails_and_a_whole_clip_passes(self):
        heard = [dict(w, text=w["text"].lower().strip(".")) for w in self.PLAN["words"]]   # Whisper's own spelling
        ok, detail = ck.words_whole(self.PLAN, heard)
        self.assertTrue(ok, detail)
        ok, detail = ck.words_whole(self.PLAN, [w for w in heard if w["text"] != "hearing"])
        self.assertFalse(ok, detail)
        self.assertIn("'Hearing'", detail)
        clipped = [dict(w, text="earring") if w["text"] == "hearing" else w for w in heard]   # heard as another word
        ok, detail = ck.words_whole(self.PLAN, clipped)
        self.assertFalse(ok, detail)
        self.assertIn("heard 'earring'", detail)

    def test_a_word_only_spaced_differently_is_heard(self):
        heard = [w for w in self.PLAN["words"] if w["text"] != "word"]
        heard[heard.index(next(w for w in heard if w["text"] == "every"))] = {"text": "everyword", "start": 1.6, "end": 2.1}
        ok, detail = ck.words_whole(self.PLAN, heard)
        self.assertTrue(ok, detail)
        self.assertTrue(detail.startswith("100% of 11 words heard"), detail)

    def test_too_few_words_heard_fails_even_away_from_the_cuts(self):
        heard = [w for w in self.PLAN["words"] if w["text"] not in ("word", "most")]     # 9 of 11, none at the cut
        ok, detail = ck.words_whole(self.PLAN, heard)
        self.assertFalse(ok, detail)
        self.assertIn("first missing: 'word'", detail)
        ok, detail = ck.words_whole(self.PLAN, [w for w in self.PLAN["words"] if w["text"] != "most"])   # 10 of 11
        self.assertTrue(ok, detail)

    @unittest.skipUnless(WHISPER and shutil.which("say"), "needs the kit's Whisper (clip-kit/.venv) and the Mac's say")
    def test_on_real_speech_a_word_cut_away_at_the_cut_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            loudest = {}
            for name, text in (("a", "The first part is ready."), ("b", "Now the second part begins.")):
                for _ in range(3):                    # the Mac's own voice, offline; on a fresh Mac it can come back silent
                    ck.run(["say", "-o", tmp / f"{name}.aiff", text])
                    loudest[name] = round(max(ck.levels(tmp / f"{name}.aiff", 0, 9)["db"], default=-120.0), 1)
                    if loudest[name] > -50:
                        break
            src = tmp / "source.wav"                                     # two phrases with 0.9 s of silence between
            ck.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", tmp / "a.aiff", "-i", tmp / "b.aiff",
                    "-filter_complex", "[0:a]apad=pad_dur=0.9[a];[a][1:a]concat=n=2:v=0:a=1", "-ar", "48000", src])
            words, _ = ck.hear(src, WHISPER, "en")
            self.assertGreaterEqual(len(words), 8, f"Whisper {WHISPER} heard {[w['text'] for w in words]}; "
                                    f"loudest moment of each recording (dBFS): {loudest}")
            length = float(ck.ffprobe_json(src)["format"]["duration"])
            audio = ck.levels(src, -1.0, length + 1)                     # the source audio, as render and qc read it
            ranges, cap, kept, _ = ck.plan_cut(words, words[0]["start"], words[-1]["end"], length, audio)
            plan = {"words": cap, "cuts": ck.cut_times(ranges), "ranges": ranges}
            self.assertEqual(len(plan["cuts"]), 1, (ranges, words))      # the pause between the phrases was cut

            def render(rs, out):                                         # the way render joins the pieces
                parts = [f"[0:a]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS,afade=t=in:d=0.012,"
                         f"afade=t=out:st={max(0, b - a - 0.012):.3f}:d=0.012[a{i}]" for i, (a, b) in enumerate(rs)]
                ck.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", src, "-filter_complex",
                        ";".join(parts) + ";" + "".join(f"[a{i}]" for i in range(len(rs)))
                        + f"concat=n={len(rs)}:v=0:a=1", out])
                return ck.hear(out, WHISPER, "en")[0]
            heard = render(ranges, tmp / "clean.wav")
            ok, detail = ck.words_whole(plan, heard, audio)
            self.assertTrue(ok, f"{detail}; heard {[w['text'] for w in heard]}")
            k = next(i for i, w in enumerate(kept) if w["start"] >= ranges[1][0])    # "Now", the first word after it
            # broken: the clip resumes just before the word after next, so "Now" is gone whatever the voice and
            # however Whisper times the words ("the" goes too: Whisper's word edges move with the voice)
            broken = [ranges[0], (kept[k + 2]["start"] - 0.02, ranges[1][1])]
            heard = render(broken, tmp / "broken.wav")
            ok, detail = ck.words_whole(dict(plan, ranges=broken, cuts=ck.cut_times(broken)), heard, audio)
            self.assertFalse(ok, f"{detail}; heard {[w['text'] for w in heard]}")
            self.assertIn(f"'{kept[k]['text']}'", detail)


class MacOnly(unittest.TestCase):
    def test_setup_stops_on_anything_but_a_mac(self):
        # tool and run are stubbed so a missing Mac check fails here at once and installs or writes nothing
        with mock.patch.object(ck.platform, "system", return_value="Linux"), \
                mock.patch.object(ck, "tool", return_value=None), \
                mock.patch.object(ck, "run", side_effect=AssertionError("setup went past the Mac check")):
            with self.assertRaises(SystemExit) as stop:
                ck.cmd_setup(mock.Mock(model="base"))
        self.assertIn("macOS only", str(stop.exception))


class CiPicks(unittest.TestCase):
    def test_finds_the_kit_folder_the_way_the_kit_does_and_splits_at_the_pause(self):
        env = {k: v for k, v in os.environ.items() if k != "CLIP_KIT_HOME"}
        with tempfile.TemporaryDirectory() as tmp:
            probe = ("import importlib.util, sys; s = importlib.util.spec_from_file_location('ck', sys.argv[1]); "
                     "m = importlib.util.module_from_spec(s); s.loader.exec_module(m); print(m.HOME)")
            home = Path(subprocess.run([sys.executable, "-c", probe, str(KIT)], cwd=tmp, env=env, capture_output=True,
                                       text=True, check=True).stdout.strip())
            proj = home / "projects" / "sample"
            proj.mkdir(parents=True)
            # 24 words, 0.5 s apart, and a real 1.2 s pause after word 10 (the later words start 1 s later)
            words = [{"text": f"w{i}", "start": i * 0.5 + (1.0 if i > 10 else 0), "end": i * 0.5 + 0.3 + (1.0 if i > 10 else 0)}
                     for i in range(24)]
            (proj / "words.json").write_text(json.dumps({"words": words}), encoding="utf-8")
            r = subprocess.run([sys.executable, str(ROOT / "tests/ci_picks.py"), "sample"], cwd=tmp, env=env,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            clips = json.loads((proj / "picks.json").read_text(encoding="utf-8"))["clips"]
            self.assertEqual(len(clips), 2)
            self.assertEqual(clips[0]["in"], words[1]["start"])     # w0 sits at 0.00 s with no quiet before it
            self.assertEqual(clips[0]["out"], words[10]["end"])
            self.assertEqual(clips[1]["in"], words[11]["start"])

    def picks(self, words):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "projects" / "sample"
            proj.mkdir(parents=True)
            (proj / "words.json").write_text(json.dumps({"words": words}), encoding="utf-8")
            r = subprocess.run([sys.executable, str(ROOT / "tests/ci_picks.py"), "sample"], cwd=tmp,
                               env={**os.environ, "CLIP_KIT_HOME": tmp}, capture_output=True, text=True)
            clips = json.loads((proj / "picks.json").read_text(encoding="utf-8"))["clips"] if r.returncode == 0 else None
            return r, clips

    def test_a_clipped_first_word_split_in_two_is_never_the_opening(self):
        # Whisper can hear the sample's clipped "crossroads." at 0.00 s as two words; "roads." starts 0.31 s in, but
        # with only 0.01 s of quiet before it, so the first clip must open on "We're" (0.40 s of quiet before it)
        words = [{"text": "across", "start": 0.0, "end": 0.30}, {"text": "roads.", "start": 0.31, "end": 0.52}]
        words += [{"text": f"w{i}", "start": 0.92 + i * 0.5 + (1.0 if i > 10 else 0),
                   "end": 1.22 + i * 0.5 + (1.0 if i > 10 else 0)} for i in range(22)]
        r, clips = self.picks(words)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(clips[0]["in"], 0.92)

    def test_no_quiet_start_stops_with_a_reason_instead_of_falling_back_to_zero(self):
        words = [{"text": f"w{i}", "start": i * 0.3, "end": i * 0.3 + 0.3} for i in range(20)]     # no gap anywhere
        r, clips = self.picks(words)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("quiet before it", r.stderr)

    def test_the_head_pad_matches_the_kit(self):
        src = (ROOT / "tests/ci_picks.py").read_text(encoding="utf-8")
        self.assertIn(f"HEAD_PAD = {ck.HEAD_PAD}", src)


if __name__ == "__main__":
    unittest.main()
