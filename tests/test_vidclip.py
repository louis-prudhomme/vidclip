"""Tests of vidclip, without network: python3 -m unittest discover tests

EndToEnd runs the script itself, with stand-ins for yt-dlp, mpv and ffmpeg on the PATH.
"""

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "vidclip"
sys.dont_write_bytecode = True
loader = SourceFileLoader("vidclip", str(SCRIPT))
vidclip = importlib.util.module_from_spec(importlib.util.spec_from_loader("vidclip", loader))
loader.exec_module(vidclip)

VIDEO = "abcdefghijk"
URL = f"https://www.youtube.com/watch?v={VIDEO}"


def captions(*lines):
    """json3 captions, from (start in ms, text) lines with one word every 500 ms."""
    events = []
    for start, text in lines:
        words = text.split()
        segs = [{"utf8": w if i == 0 else f" {w}", "tOffsetMs": 500 * i} for i, w in enumerate(words)]
        events.append({"tStartMs": start, "dDurationMs": 500 * len(words), "segs": segs})
    return {"events": events}


def load(data):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "captions.json3"
        path.write_text(json.dumps(data), encoding="utf-8")
        return vidclip.load_words(path)


class Tokens(unittest.TestCase):
    def test_accents_case_and_punctuation(self):
        self.assertEqual(vidclip.tokens("J'ai ÉTÉ là !"), ["j", "ai", "ete", "la"])

    def test_ligatures(self):
        self.assertEqual(vidclip.tokens("Cœur, Lætitia"), ["coeur", "laetitia"])


class LoadWords(unittest.TestCase):
    def test_times_of_words(self):
        words = load(captions((1000, "bonjour tout le monde")))
        self.assertEqual([w[0] for w in words], [1.0, 1.5, 2.0, 2.5])

    def test_skips_line_breaks_and_events_without_text(self):
        data = captions((0, "un deux"))
        data["events"] += [{"tStartMs": 0}, {"tStartMs": 900, "aAppend": 1, "segs": [{"utf8": "\n"}]}]
        self.assertEqual([w[1] for w in load(data)], ["un", "deux"])

    def test_spreads_the_words_of_a_long_segment(self):
        data = {"events": [{"tStartMs": 0, "dDurationMs": 4000, "segs": [{"utf8": "a b c d"}]}]}
        self.assertEqual([w[0] for w in load(data)], [0, 1, 2, 3])


class Search(unittest.TestCase):
    def setUp(self):
        self.words = load(captions((0, "j'ai été très surpris hier"), (9000, "je suis content"),
                                   (20000, "je suis content")))

    def test_exact(self):
        score, first, last = vidclip.search(self.words, "très surpris")[0]
        self.assertEqual(score, 1)
        self.assertEqual(vidclip.quote(self.words, first, last), "très surpris")

    def test_small_differences(self):
        _, first, last = vidclip.search(self.words, "tres surprise")[0]
        self.assertEqual(vidclip.quote(self.words, first, last), "très surpris")

    def test_every_occurrence_in_order(self):
        found = vidclip.search(self.words, "je suis content")
        self.assertEqual([self.words[m[1]][0] for m in found], [9.0, 20.0])

    def test_nothing_alike(self):
        self.assertEqual(vidclip.search(self.words, "xylophone"), [])

    def test_quote_writes_an_elided_word_once(self):
        self.assertEqual(vidclip.quote(self.words, 0, 2), "j'ai été")


class SpokenCode(unittest.TestCase):
    def code(self, language, *codes):
        return vidclip.spoken_code({"language": language, "automatic_captions": dict.fromkeys(codes)})

    def test_original_rather_than_translation(self):
        self.assertEqual(self.code("fr", "en", "fr", "fr-orig"), "fr-orig")

    def test_original_when_the_language_is_unknown(self):
        self.assertEqual(self.code(None, "en", "fr", "fr-orig"), "fr-orig")

    def test_video_language_among_several_originals(self):
        self.assertEqual(self.code("de", "en-orig", "de-orig"), "de-orig")

    def test_no_original(self):
        self.assertEqual(self.code("fr", "en", "fr"), "fr")

    def test_unclear(self):
        self.assertIsNone(self.code(None, "en-orig", "de-orig"))


# Stand-ins: each appends its name to $CALLS, then writes the file vidclip expects.
YT_DLP = """
info = {"id": "abcdefghijk", "language": "fr", "automatic_captions": {"en": [], "fr": [], "fr-orig": []}}
info.update(json.loads(os.environ["INFO"]))
if "--dump-single-json" in args:
    print(json.dumps(info))
elif "--write-auto-subs" in args:
    code = args[args.index("--sub-langs") + 1]
    path = args[args.index("-o") + 1].replace("%(id)s", info["id"]).replace("%(ext)s", code + ".json3")
    open(path, "w").write(os.environ["CAPTIONS"])
else:
    open(args[args.index("-o") + 1].replace("%(ext)s", "mkv"), "w").close()
"""
MPV = """
out = next(a.split("clip-out=")[1] for a in args if "clip-out=" in a)
if os.environ["SAVE"]:
    open(out, "w").write(os.environ["SAVE"])
"""
FFMPEG = """
open(args[-1], "w").close()
"""


class EndToEnd(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.calls = self.home / "calls"
        self.clips = self.home / "Movies/reactions"
        (self.home / "bin").mkdir()
        for name, body in (("yt-dlp", YT_DLP), ("mpv", MPV), ("ffmpeg", FFMPEG)):
            path = self.home / "bin" / name
            path.write_text(f"#!{sys.executable}\nimport json, os, sys\nargs = sys.argv[1:]\n"
                            f"open(os.environ['CALLS'], 'a').write('{name}\\n')\n{body}")
            path.chmod(0o755)

    def vidclip(self, *args, save="1.0 2.5", **info):
        self.calls.write_text("")
        env = {"HOME": str(self.home), "PATH": str(self.home / "bin"), "CALLS": str(self.calls), "SAVE": save,
               "INFO": json.dumps(info),
               "CAPTIONS": json.dumps(captions((1000, "bonjour tout le monde"), (4000, "au revoir")))}
        return subprocess.run([sys.executable, str(SCRIPT), *args], env=env, input="",
                              capture_output=True, text=True, encoding="utf-8")

    def test_saves_a_clip_and_its_entry(self):
        result = self.vidclip(URL, "tout le monde")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.clips / "tout-le-monde.mp4").exists())
        entry = json.loads((self.clips / "library.jsonl").read_text(encoding="utf-8"))
        self.assertEqual(entry, {"file": "tout-le-monde.mp4", "quote": "tout le monde", "url": URL,
                                 "start": 1.0, "end": 2.5})

    def test_second_clip_downloads_nothing_and_overwrites_nothing(self):
        self.vidclip(URL, "bonjour", "au revoir")
        result = self.vidclip(URL, "bonjour", "au revoir")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls.read_text().split(), ["mpv", "ffmpeg"])
        self.assertEqual(len(list(self.clips.glob("*.mp4"))), 2)

    def test_quitting_mpv_saves_nothing(self):
        result = self.vidclip(URL, "bonjour", save="")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(list(self.clips.iterdir()), [])

    def test_missing_language_names_the_spoken_one(self):
        self.assertIn("Try --lang fr.", self.vidclip("--lang", "de", URL, "bonjour").stderr)

    def test_unclear_language_names_the_captions(self):
        result = self.vidclip(URL, "bonjour", language=None, automatic_captions={"en": [], "de": []})
        self.assertIn("Try --lang en or de.", result.stderr)

    def test_no_captions(self):
        result = self.vidclip(URL, "bonjour", automatic_captions={})
        self.assertIn("no automatic captions", result.stderr)

    def test_missing_tool(self):
        (self.home / "bin/mpv").unlink()
        self.assertIn("Not installed: mpv", self.vidclip(URL, "bonjour").stderr)

    def test_clear_cache_keeps_the_clips(self):
        self.vidclip(URL, "bonjour")
        self.assertEqual(self.vidclip("--clear-cache").returncode, 0)
        self.assertEqual([p for p in self.home.rglob(f"{VIDEO}*")], [])
        self.assertEqual(len(list(self.clips.glob("*.mp4"))), 1)


if __name__ == "__main__":
    unittest.main()
