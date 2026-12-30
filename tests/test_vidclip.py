"""Tests of the Python script, without network. test_mpv.py has those of vidclip.lua.

EndToEnd runs the script itself, with stand-ins for yt-dlp, mpv and ffmpeg on the PATH.
"""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parent.parent / "vidclip"
sys.dont_write_bytecode = True


def load_script():
    loader = SourceFileLoader("vidclip", str(SCRIPT))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("vidclip", loader))
    loader.exec_module(module)
    return module


vidclip = load_script()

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
        self.words = load(
            captions((0, "j'ai été très surpris hier"), (9000, "je suis content"), (20000, "je suis content"))
        )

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


class Platforms(unittest.TestCase):
    def paths(self, platform, **env):
        with (
            mock.patch("sys.platform", platform),
            mock.patch.dict("os.environ", {"HOME": "/home/me", **env}, clear=True),
        ):
            module = load_script()
        return str(module.CACHE), str(module.CLIPS)

    def test_macos(self):
        self.assertEqual(self.paths("darwin"), ("/home/me/Library/Caches/vidclip", "/home/me/Movies/reactions"))

    def test_linux(self):
        self.assertEqual(self.paths("linux"), ("/home/me/.cache/vidclip", "/home/me/Videos/reactions"))

    def test_xdg_cache(self):
        self.assertEqual(self.paths("linux", XDG_CACHE_HOME="/x")[0], "/x/vidclip")


class Cache(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name)

    def test_prune_deletes_only_what_is_old(self):
        for name, days in (("old.mkv", 31), ("recent.mkv", 29)):
            (self.cache / name).touch()
            os.utime(self.cache / name, (0, time.time() - days * 86400))
        vidclip.prune(self.cache)
        self.assertEqual([p.name for p in self.cache.iterdir()], ["recent.mkv"])

    def test_use_makes_a_file_recent(self):
        path = self.cache / "a.mkv"
        path.touch()
        os.utime(path, (0, 0))
        vidclip.cached(self.cache, "a", ["mkv"])
        self.assertGreater(path.stat().st_mtime, time.time() - 60)

    def download(self, failures):
        """get_video, with a yt-dlp that fails this many times; how often it was called."""

        def yt_dlp(*_, **__):
            if run.call_count > failures:
                (self.cache / f"{VIDEO}.mkv").touch()

        with (
            mock.patch.object(vidclip.subprocess, "run", side_effect=yt_dlp) as run,
            mock.patch.object(vidclip.time, "sleep"),
            mock.patch("builtins.print"),
        ):
            try:
                return vidclip.get_video(URL, VIDEO, self.cache), run.call_count
            except SystemExit as error:
                return error.code, run.call_count

    def test_download_is_tried_again(self):
        self.assertEqual(self.download(failures=2), (self.cache / f"{VIDEO}.mkv", 3))

    def test_download_gives_up(self):
        message, calls = self.download(failures=9)
        self.assertIn("Could not download", message)
        self.assertEqual(calls, 3)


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
if os.environ["FAIL"]:
    sys.exit(3)
open(args[-1], "w").close()
"""


# So that coverage.py, when it runs the tests, follows the script too
COVERAGE = {k: v for k, v in os.environ.items() if k.startswith("COVERAGE")}


class EndToEnd(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.calls = self.home / "calls"
        self.clips = self.home / vidclip.CLIPS.relative_to(Path.home())
        (self.home / "bin").mkdir()
        for name, body in (("yt-dlp", YT_DLP), ("mpv", MPV), ("ffmpeg", FFMPEG)):
            path = self.home / "bin" / name
            path.write_text(
                f"#!{sys.executable}\nimport json, os, sys\nargs = sys.argv[1:]\n"
                f"open(os.environ['CALLS'], 'a').write('{name}\\n')\n{body}"
            )
            path.chmod(0o755)

    def vidclip(self, *args, save="1.0 2.5", answer="", fail="", **info):
        self.calls.write_text("")
        env = {
            "HOME": str(self.home),
            "PATH": str(self.home / "bin"),
            "CALLS": str(self.calls),
            "SAVE": save,
            "INFO": json.dumps(info),
            "FAIL": fail,
            **COVERAGE,
            "CAPTIONS": os.environ.get("CAPTIONS")
            or json.dumps(captions((1000, "bonjour tout le monde"), (4000, "au revoir"))),
        }
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            env=env,
            input=answer,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def test_saves_a_clip_and_its_entry(self):
        result = self.vidclip(URL, "tout le monde")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.clips / "tout-le-monde.mp4").exists())
        entry = json.loads((self.clips / "library.jsonl").read_text(encoding="utf-8"))
        self.assertEqual(
            entry, {"file": "tout-le-monde.mp4", "quote": "tout le monde", "url": URL, "start": 1.0, "end": 2.5}
        )

    def test_second_clip_downloads_nothing_and_overwrites_nothing(self):
        self.vidclip(URL, "bonjour", "au revoir")
        result = self.vidclip(URL, "bonjour", "au revoir")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls.read_text().split(), ["mpv", "ffmpeg"])
        self.assertEqual(len(list(self.clips.glob("*.mp4"))), 2)

    def test_name_and_folder(self):
        folder = self.home / "else where"
        self.vidclip(URL, "bonjour", "--name", "Très drôle !", "--dir", str(folder))
        self.assertTrue((folder / "tres-drole.mp4").exists())

    def test_asks_which_match(self):
        twice = json.dumps(captions((1000, "bonjour toi"), (9000, "bonjour vous")))
        with mock.patch.dict("os.environ", CAPTIONS=twice):
            result = self.vidclip(URL, "bonjour", answer="2\n")
            self.assertIn("0:09.0 -> ", result.stdout)
            result = self.vidclip(URL, "bonjour", answer="3\n")
        self.assertIn("Cancelled.", result.stderr)

    def test_words_not_found(self):
        self.assertIn('"xylophone" not found', self.vidclip(URL, "xylophone").stderr)

    def test_longest_passage(self):
        self.assertIn('"au revoir" not found', self.vidclip(URL, "bonjour", "au revoir", "--max", "2").stderr)

    def test_given_language(self):
        self.assertEqual(self.vidclip("--lang", "en", URL, "bonjour").returncode, 0)
        self.assertEqual([p.name for p in self.home.rglob("*.json3")], [f"{VIDEO}.en.json3"])

    def test_playlist(self):
        self.assertIn("That is a playlist", self.vidclip(URL, "bonjour", _type="playlist").stderr)

    def test_failed_encoding_is_not_in_the_library(self):
        self.assertIn("ffmpeg failed (exit code 3)", self.vidclip(URL, "bonjour", fail="1").stderr)
        self.assertEqual(list(self.clips.iterdir()), [])

    def test_version(self):
        self.assertEqual(self.vidclip("--version").stdout, f"vidclip {vidclip.__version__}\n")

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
