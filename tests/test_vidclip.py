"""Tests of the Python script, without network. test_mpv.py has those of vidclip.lua.

EndToEnd runs the script itself, with stand-ins for yt-dlp, mpv and ffmpeg on the PATH.
"""

import importlib.util
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unicodedata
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

    def test_letters_that_are_not_an_accented_one(self):
        self.assertEqual(vidclip.tokens("Łódź, Straße, smørrebrød"), ["lodz", "strasse", "smorrebrod"])

    def test_other_alphabets(self):
        for text, expected in (
            ("Привет, мой мир!", ["привет", "мой", "мир"]),
            ("Ещё", ["еще"]),
            ("Γειά σου", ["γεια", "σου"]),
            ("مَرْحَبًا بالعالم", ["مرحبا", "بالعالم"]),
            ("नमस्ते दुनिया", ["नमस्ते", "दुनिया"]),
            ("안녕하세요 여러분", ["안녕하세요", "여러분"]),
        ):
            with self.subTest(text):
                self.assertEqual(vidclip.tokens(text), expected)

    def test_languages_without_spaces_have_a_token_per_character(self):
        self.assertEqual(vidclip.tokens("今日は、いい OK"), ["今", "日", "は", "い", "い", "ok"])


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

    def found(self, text, phrase):
        """What the best match of the phrase says, in captions of one line."""
        words = load(captions((0, text)))
        matches = vidclip.search(words, phrase)
        return vidclip.quote(words, *matches[0][1:]) if matches else None

    def test_sounds_in_brackets_are_not_words(self):
        text = "alors bonjour [Musique] tout le [ __ ] monde ici"
        self.assertEqual(self.found(text, "bonjour tout le monde"), "bonjour tout le monde")
        self.assertEqual(self.found(text, "bonjour [Musique] tout"), "bonjour tout")

    def test_words_more_or_less_than_in_the_captions(self):
        for text, phrase, expected in (
            ("alors il y a euh vraiment un gros problème ici", "il y a vraiment un gros problème", None),
            ("il faut manger des pommes tous les jours", "manger pommes", "manger des pommes"),
            (
                "il faut manger des pommes tous les jours",
                "il faut vraiment manger des pommes",
                "il faut manger des pommes",
            ),
            ("il a dit 20 000 euros hier", "20000 euros", "20 000 euros"),
        ):
            with self.subTest(phrase):
                expected = expected or "il y a euh vraiment un gros problème"
                self.assertEqual(self.found(text, phrase), expected)

    def test_other_alphabets(self):
        self.assertEqual(self.found("ну привет мой мир сегодня", "Привет, мой мир"), "привет мой мир")
        # Captions do not cut Japanese where the user puts a space, or none
        words = load(
            {
                "events": [
                    {
                        "tStartMs": 0,
                        "dDurationMs": 900,
                        "segs": [{"utf8": "今日は"}, {"utf8": "いい天気ですね", "tOffsetMs": 300}],
                    }
                ]
            }
        )
        _, first, last = vidclip.search(words, "は いい天気")[0]
        self.assertEqual(vidclip.quote(words, first, last), "はいい天気")

    def test_how_alike_the_words_have_to_be(self):
        self.assertEqual(self.found("je suis constant", "je suis comptant"), "je suis constant")
        self.assertEqual(self.found("il mange du pain", "il range du foin"), "il mange du pain")
        self.assertIsNone(self.found("il mange du pain", "on chante du jazz"))

    def test_returns_every_match(self):
        words = load(captions(*[(5000 * i, "voilà c'est ça") for i in range(30)]))
        self.assertEqual(len(vidclip.search(words, "voilà c'est ça")), 30)

    def test_quote_writes_an_elided_word_once(self):
        self.assertEqual(vidclip.quote(self.words, 0, 2), "j'ai été")

    def test_quote_of_a_segment_with_several_words(self):
        words = load({"events": [{"tStartMs": 0, "dDurationMs": 4000, "segs": [{"utf8": "j'ai vu l'homme là"}]}]})
        self.assertEqual(vidclip.quote(words, 0, len(words) - 1), "j'ai vu l'homme là")

    def test_quote_keeps_the_words_around_punctuation(self):
        segs = [{"utf8": "- - oui"}, {"utf8": " - non", "tOffsetMs": 500}, {"utf8": " si", "tOffsetMs": 900}]
        words = load({"events": [{"tStartMs": 0, "dDurationMs": 1000, "segs": segs}]})
        self.assertEqual(vidclip.quote(words, 0, 2), "oui non si")

    def test_quote_keeps_a_word_said_twice(self):
        words = load({"events": [{"tStartMs": 0, "dDurationMs": 1000, "segs": [{"utf8": "non non"}]}]})
        self.assertEqual(vidclip.quote(words, 0, 1), "non non")


class Heard(unittest.TestCase):
    """The quote of a clip, whose ends may have been moved."""

    def heard(self, x, y):
        # a 1, b 1.5, c 2, d 2.5, e 3, f 3.5: "c d" is found, and proposed from 1.7 to 3.8 s
        words = load(captions((1000, "a b c d e f")))
        return vidclip.heard(words, 2, 3, (1.7, 3.8), (x, y))

    def test_ends_left_alone_or_trimmed_add_no_word(self):
        for ends in ((1.7, 3.8), (1.7004, 3.7996), (1.8, 3.7), (2, 3)):
            with self.subTest(ends):
                self.assertEqual(self.heard(*ends), "c d")

    def test_ends_moved_outwards_add_words(self):
        self.assertEqual(self.heard(1.5, 3.8), "b c d")
        self.assertEqual(self.heard(1.7, 4.3), "c d e f")

    def test_ends_moved_inwards_remove_words(self):
        self.assertEqual(self.heard(2.4, 3.8), "d")
        self.assertEqual(self.heard(1.7, 2.6), "c")

    def test_both_ends_moved_the_same_way(self):
        self.assertEqual(self.heard(1, 1.9), "a b")
        self.assertEqual(self.heard(3, 4.3), "e f")

    def test_part_of_a_word(self):
        self.assertEqual(self.heard(2.3, 2.5), "c")

    def test_silence(self):
        self.assertEqual(self.heard(10, 12), "")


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


class Stamp(unittest.TestCase):
    def test_times(self):
        for t, digits, expected in (
            (0, 1, "0:00.0"),
            (59.94, 1, "0:59.9"),
            (59.96, 1, "1:00.0"),
            (3599.96, 1, "1:00:00.0"),
            (11224.5, 1, "3:07:04.5"),
            (61.234, 2, "1:01.23"),
        ):
            with self.subTest(t):
                self.assertEqual(vidclip.stamp(t, digits), expected)


class CleanUrl(unittest.TestCase):
    def test_youtube(self):
        for url in (
            f"https://youtu.be/{VIDEO}?si=tracking&t=12",
            f"https://www.youtube.com/watch?v={VIDEO}&list=PL123&index=4",
            f"https://m.youtube.com/shorts/{VIDEO}",
            f"youtube.com/live/{VIDEO}",
        ):
            with self.subTest(url):
                self.assertEqual(vidclip.clean_url(url, VIDEO), URL)

    def test_another_site_keeps_its_url(self):
        for url in ("https://example.com/v?id=1", f"https://example.com/?u=https://youtu.be/{VIDEO}"):
            self.assertEqual(vidclip.clean_url(url, "1"), url)


class Platforms(unittest.TestCase):
    def paths(self, platform, **env):
        with (
            mock.patch("sys.platform", platform),
            mock.patch.dict("os.environ", {"HOME": "/home/me", **env}, clear=True),
        ):
            module = load_script()
        return str(module.CACHE), str(module.CLIPS)

    def test_macos(self):
        self.assertEqual(self.paths("darwin"), ("/home/me/Library/Caches/vidclip", "/home/me/Movies/vidclip"))

    def test_linux(self):
        self.assertEqual(self.paths("linux"), ("/home/me/.cache/vidclip", "/home/me/Videos/vidclip"))

    def test_xdg_cache(self):
        self.assertEqual(self.paths("linux", XDG_CACHE_HOME="/x")[0], "/x/vidclip")

    def test_xdg_videos(self):
        with tempfile.TemporaryDirectory() as home:
            (Path(home) / ".config").mkdir()
            for line, expected in (
                ('XDG_VIDEOS_DIR="$HOME/Vidéos"', f"{home}/Vidéos/vidclip"),
                ('XDG_VIDEOS_DIR="/mnt/my \\"films\\""', '/mnt/my "films"/vidclip'),
                ('XDG_VIDEOS_DIR="$HOME/"', f"{home}/Videos/vidclip"),  # none
                ('#XDG_VIDEOS_DIR="$HOME/no"', f"{home}/Videos/vidclip"),
            ):
                with self.subTest(line):
                    text = f'XDG_MUSIC_DIR="$HOME/Musique"\n{line}\n'
                    (Path(home) / ".config/user-dirs.dirs").write_text(text, encoding="utf-8")
                    self.assertEqual(self.paths("linux", HOME=home)[1], expected)
            self.assertEqual(self.paths("linux", HOME=home, XDG_VIDEOS_DIR="/v")[1], "/v/vidclip")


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
                return subprocess.CompletedProcess([], 0)
            return subprocess.CompletedProcess([], 1)

        with (
            mock.patch.object(vidclip.subprocess, "run", side_effect=yt_dlp) as run,
            mock.patch.object(vidclip.time, "sleep"),
            mock.patch("builtins.print"),
        ):
            try:
                return vidclip.get_video(URL, VIDEO, self.cache, 480), run.call_count
            except SystemExit as error:
                return error.code, run.call_count

    def test_download_is_tried_again(self):
        self.assertEqual(self.download(failures=2), (self.cache / f"{VIDEO}.mkv", 3))

    def test_download_gives_up(self):
        message, calls = self.download(failures=9)
        self.assertIn("Could not download", message)
        self.assertEqual(calls, 3)


# Stand-ins: each appends its name and arguments to $CALLS, then writes the file vidclip expects.
# yt-dlp also obeys the user's own configuration, $CONFIG, unless the arguments undo it.
YT_DLP = """
info = {"id": "abcdefghijk", "language": "fr", "automatic_captions": {"en": [], "fr": [], "fr-orig": []}}
info.update(json.loads(os.environ["INFO"]))
config = os.environ["CONFIG"].split()
if "--ignore-config" in args:
    sys.exit("The user's configuration has to be read: it may hold their proxy.")
if "--download-archive" in config and "--no-download-archive" not in args:
    print("null")
elif "--dump-single-json" in args:
    print(json.dumps(info))
elif "--write-auto-subs" in args:
    if "--convert-subs" in config and "--convert-subs" not in args:
        sys.exit(1)
    code = args[args.index("--sub-langs") + 1]
    path = args[args.index("-o") + 1].replace("%(id)s", info["id"]).replace("%(ext)s", code + ".json3")
    open(path, "w").write(os.environ["CAPTIONS"])
else:
    cut = "--sponsorblock-remove" in config and "--no-sponsorblock" not in args
    exts = ["opus"] if "-x" in config else ["mkv"]
    if "--keep-video" in args:
        exts += ["mkv", "f137.mp4", "f140.m4a"]
    for ext in [] if "--skip-download" in config else exts:
        open(args[args.index("-o") + 1].replace("%(ext)s", ext), "w").write("cut" if cut else "whole")
"""
MPV = """
out = next(a.split("clip-out=")[1] for a in args if "clip-out=" in a)
loop = [a.split("=")[1] for a in args if a.startswith("--ab-loop-")]
if os.environ["SAVE"]:
    open(out, "w").write(" ".join(loop) if os.environ["SAVE"] == "loop" else os.environ["SAVE"])
"""
# When it fails or is interrupted, the real one leaves the beginning of the clip.
FFMPEG = """
if "-encoders" in args:
    print(os.environ["ENCODERS"])
    sys.exit()
if os.environ["FAIL"]:
    open(args[-1], "w").write("beginning")
    if os.environ["FAIL"] == "interrupted":
        os.kill(os.getppid(), signal.SIGINT)
        time.sleep(5)
    sys.exit(3)
open(args[-1], "w").write(open(args[args.index("-i") + 1]).read())
"""


# So that coverage.py, when it runs the tests, follows the script too
COVERAGE = {k: v for k, v in os.environ.items() if k.startswith("COVERAGE")}


class EndToEnd(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.calls = self.home / "calls"
        self.clips = self.home / ("Movies/vidclip" if sys.platform == "darwin" else "Videos/vidclip")
        self.clips.mkdir(parents=True)
        (self.home / "bin").mkdir()
        for name, body in (("yt-dlp", YT_DLP), ("mpv", MPV), ("ffmpeg", FFMPEG)):
            path = self.home / "bin" / name
            path.write_text(
                f"#!{sys.executable}\nimport json, os, signal, sys, time\nargs = sys.argv[1:]\n"
                f"open(os.environ['CALLS'], 'a').write(json.dumps(['{name}', *args]) + '\\n')\n{body}"
            )
            path.chmod(0o755)

    def called(self, name):
        """The arguments of each call of this tool in the last run, except to list its encoders."""
        calls = [json.loads(line) for line in self.calls.read_text().splitlines()]
        return [args for tool, *args in calls if tool == name and "-encoders" not in args]

    def configure(self, text):
        path = self.home / ".config/vidclip/config"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def vidclip(self, *args, save="loop", answer="", fail="", config="", encoders=" V....D libx264  H.264", **info):
        self.calls.write_text("")
        env = {
            "HOME": str(self.home),
            "PATH": str(self.home / "bin"),
            "CALLS": str(self.calls),
            "SAVE": save,
            "INFO": json.dumps(info),
            "FAIL": fail,
            "ENCODERS": encoders,
            "CONFIG": config,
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
            # A shell makes its background jobs ignore Ctrl-C, which one test needs
            preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL),
        )

    def test_saves_a_clip_and_its_entry(self):
        result = self.vidclip(URL, "tout le monde")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.clips / "tout-le-monde.mp4").exists())
        entry = json.loads((self.clips / "library.jsonl").read_text(encoding="utf-8"))
        self.assertEqual(
            entry, {"file": "tout-le-monde.mp4", "quote": "tout le monde", "url": URL, "start": 1.2, "end": 4.1}
        )

    def test_second_clip_downloads_nothing_and_overwrites_nothing(self):
        self.vidclip(URL, "bonjour", "au revoir")
        result = self.vidclip(URL, "bonjour", "au revoir")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([len(self.called(tool)) for tool in ("yt-dlp", "mpv", "ffmpeg")], [0, 1, 1])
        self.assertEqual(len(list(self.clips.glob("*.mp4"))), 2)

    def test_name_and_folder(self):
        folder = self.home / "else where"
        folder.mkdir()
        self.vidclip(URL, "bonjour", "--name", "Très drôle !", "--dir", str(folder))
        self.assertTrue((folder / "tres-drole.mp4").exists())

    def test_asks_which_match(self):
        twice = json.dumps(captions((1000, "bonjour toi"), (9000, "bonjour vous")))
        with mock.patch.dict("os.environ", CAPTIONS=twice):
            result = self.vidclip(URL, "bonjour", answer="2\n")
            self.assertIn("0:09.0 -> ", result.stdout)
            result = self.vidclip(URL, "bonjour", answer="3\n")
        self.assertIn("Cancelled.", result.stderr)

    def test_does_not_ask_when_one_match_is_exact(self):
        close = json.dumps(captions((1000, "je suis constant"), (9000, "je suis content")))
        with mock.patch.dict("os.environ", CAPTIONS=close):
            result = self.vidclip(URL, "je suis content")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("Which one?", result.stdout)
            self.assertIn("0:09.0 -> ", result.stdout)
            # None is exact
            self.assertIn("Which one?", self.vidclip(URL, "je suis contant", answer="1\n").stdout)

    def test_quote_and_name_follow_the_chosen_ends(self):
        self.vidclip(URL, "tout", save="1.0 5.3")
        entry = json.loads((self.clips / "library.jsonl").read_text(encoding="utf-8"))
        self.assertEqual(entry["quote"], "bonjour tout le monde au revoir")
        self.assertEqual(entry["file"], "bonjour-tout-le-monde-au-revoir.mp4")

    def test_words_not_found(self):
        self.assertIn('"xylophone" not found', self.vidclip(URL, "xylophone").stderr)

    def test_longest_passage(self):
        self.assertIn('"au revoir" not found', self.vidclip(URL, "bonjour", "au revoir", "--max", "2").stderr)
        # From 1 to 3.3 s
        for args in ((), ("au revoir",)):
            result = self.vidclip(URL, "bonjour tout le monde", *args, "--max", "2")
            self.assertIn("lasts 2.3 s, more than --max (2 s)", result.stderr)
        self.assertEqual(self.vidclip(URL, "bonjour tout le monde", "--max", "2.5").returncode, 0)

    def test_given_language(self):
        self.assertEqual(self.vidclip("--lang", "en", URL, "bonjour").returncode, 0)
        self.assertEqual([p.name for p in self.home.rglob("*.json3")], [f"{VIDEO}.en.json3"])

    def test_warns_that_captions_may_be_a_translation(self):
        self.configure("lang = en")
        for _ in ("downloaded", "from the cache"):
            self.assertIn("'en' captions may be a translation", self.vidclip(URL, "bonjour").stderr)
        for lang in ("fr", ""):
            with self.subTest(lang):
                result = self.vidclip("--lang", lang, URL, "bonjour")
                self.assertEqual((result.returncode, result.stderr), (0, ""))

    def test_spoken_captions_that_youtube_does_not_mark_are_cached_too(self):
        captions = {"en": [], "fr": []}
        for args in ((), ("--lang", "fr")):
            with self.subTest(args):
                self.vidclip("--clear-cache")
                self.vidclip(*args, URL, "bonjour", automatic_captions=captions)
                result = self.vidclip(URL, "bonjour", automatic_captions=captions)
                self.assertEqual((result.returncode, result.stderr), (0, ""))
                self.assertEqual(self.called("yt-dlp"), [])

    def test_playlist(self):
        self.assertIn("That is a playlist", self.vidclip(URL, "bonjour", _type="playlist").stderr)

    def test_failed_encoding_leaves_nothing(self):
        result = self.vidclip(URL, "bonjour", fail="1", save="1.23 1.87")
        self.assertIn("ffmpeg failed (exit code 3)", result.stderr)
        self.assertIn("0:01.23 -> 0:01.87", result.stdout)  # chosen by hand: not to be lost
        self.assertEqual(list(self.clips.iterdir()), [])

    def test_interrupted_encoding_leaves_nothing(self):
        self.assertIn("Cancelled.", self.vidclip(URL, "bonjour", fail="interrupted").stderr)
        self.assertEqual(list(self.clips.iterdir()), [])

    def test_yt_dlp_configuration_of_the_user(self):
        for config in (
            "--sponsorblock-remove all",  # would shift the video, not the captions
            "--download-archive seen.txt",
            "--convert-subs srt",
            "-x",
        ):
            with self.subTest(config):
                self.vidclip("--clear-cache")
                result = self.vidclip(URL, "bonjour", "--name=clip", config=config)
                self.assertEqual(result.returncode, 0, result.stderr)
                clip = self.clips / json.loads((self.clips / "library.jsonl").read_text().splitlines()[-1])["file"]
                self.assertEqual(clip.read_text(), "whole")
                cache = self.home / ("Library/Caches" if sys.platform == "darwin" else ".cache") / "vidclip"
                self.assertEqual(
                    sorted(p.name for p in cache.iterdir()), ["abcdefghijk.fr-orig.json3", "abcdefghijk.mkv"]
                )

    def test_yt_dlp_configuration_without_downloads(self):
        result = self.vidclip(URL, "bonjour", config="--skip-download")
        self.assertIn("as told by its own configuration", result.stderr)
        self.assertEqual(len(self.called("yt-dlp")), 4)  # information, captions, and two attempts

    def test_download_is_one_small_sdr_video(self):
        self.vidclip(URL, "bonjour")
        args = self.called("yt-dlp")[-1]
        self.assertIn("--no-playlist", args)
        self.assertEqual(args[args.index("-S") + 1], "res:480,hdr:SDR")

    def test_loop_has_a_margin_on_both_sides(self):
        self.vidclip(URL, "tout")  # said from 1.5 to 2 s
        (args,) = self.called("mpv")
        for option in ("--no-config", "--keep-open=yes", "--start=1.200", "--ab-loop-a=1.200", "--ab-loop-b=2.800"):
            self.assertIn(option, args)

    def test_last_word_ends_at_most_800_ms_after_it_starts(self):
        self.assertIn("0:01.0 -> 0:03.3", self.vidclip(URL, "bonjour tout le monde").stdout)

    def test_name_in_another_alphabet(self):
        self.vidclip(URL, "bonjour", "--name", "Мой клип")
        self.vidclip(URL, "bonjour", "--name", "日本語 クリップ")
        names = {unicodedata.normalize("NFC", p.name) for p in self.clips.glob("*.mp4")}
        self.assertEqual(names, {"мой-клип.mp4", "日本語-クリップ.mp4"})

    def test_missing_folder_stops_before_the_download(self):
        for args, config in ((("--dir", str(self.home / "nowhere")), ""), ((), "dir = ~/nowhere")):
            with self.subTest(args):
                self.configure(config)
                result = self.vidclip(URL, "bonjour", *args)
                self.assertIn("does not exist", result.stderr)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.calls.read_text(), "")
                self.assertFalse((self.home / "nowhere").exists())

    def test_default_folder_is_created(self):
        self.clips.rmdir()
        self.clips.parent.rmdir()
        self.assertEqual(self.vidclip(URL, "bonjour").returncode, 0)
        self.assertTrue((self.clips / "bonjour.mp4").exists())

    def test_ffmpeg_without_its_encoder_stops_before_the_download(self):
        result = self.vidclip(URL, "bonjour", encoders=" V....D libopenh264  H.264")
        self.assertIn("lacks the libx264 encoder", result.stderr)
        self.assertEqual(self.called("yt-dlp"), [])

    def test_width(self):
        def sizes():
            return [a[a.index("-S") + 1].split(",")[0] for a in self.called("yt-dlp") if "-S" in a]

        # A smaller clip is cut out of the same video, a larger one needs another
        for width, downloads in (("480", ["res:480"]), ("320", []), ("1080", ["res:1080"]), ("1080", [])):
            with self.subTest(width, downloads=downloads):
                result = self.vidclip(URL, "bonjour", "--width", width)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(sizes(), downloads)
                (args,) = self.called("ffmpeg")
                self.assertIn(f"min({width},iw)", args[args.index("-vf") + 1])
        self.configure("width = 720")
        self.vidclip(URL, "bonjour")
        self.assertEqual(sizes(), ["res:720"])
        for wrong in ("0", "-5", "wide"):
            self.assertIn("--width", self.vidclip(URL, "bonjour", f"--width={wrong}").stderr)

    def test_yes_asks_nothing(self):
        (self.home / "bin/mpv").unlink()
        several = json.dumps(captions((1000, "bonjour toi"), (9000, "bonjour vous"), (12000, "au revoir")))
        with mock.patch.dict("os.environ", CAPTIONS=several):
            result = self.vidclip(URL, "bonjour", "--yes")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.vidclip(URL, "bonjour vou", "au revoirs", "-y")
        entries = [json.loads(line) for line in (self.clips / "library.jsonl").read_text().splitlines()]
        self.assertEqual(
            [(e["quote"], e["start"]) for e in entries], [("bonjour", 0.7), ("bonjour vous au revoir", 8.7)]
        )

    def test_saves_a_clean_url(self):
        self.vidclip(f"https://youtu.be/{VIDEO}?si=tracking", "bonjour")
        self.assertEqual(json.loads((self.clips / "library.jsonl").read_text())["url"], URL)

    def test_folder_that_cannot_be_written_stops_before_the_download(self):
        path = self.home / "file"
        path.touch()
        result = self.vidclip(URL, "bonjour", "--dir", str(path))
        self.assertIn("Cannot write", result.stderr)
        self.assertEqual(self.calls.read_text(), "")

    def test_home_in_the_folder(self):
        (self.home / "mine").mkdir()
        self.vidclip(URL, "bonjour", "--dir=~/mine")
        self.assertTrue((self.home / "mine/bonjour.mp4").exists())

    def test_configuration_file(self):
        (self.home / "Vidéos").mkdir()
        self.configure("# mine\n\ndir = ~/Vidéos\nlang=en\nmax = 2\n")
        self.assertEqual(self.vidclip(URL, "bonjour").returncode, 0)
        self.assertTrue((self.home / "Vidéos/bonjour.mp4").exists())
        self.assertEqual([p.name for p in self.home.rglob("*.json3")], [f"{VIDEO}.en.json3"])
        self.assertIn("not found", self.vidclip(URL, "bonjour", "au revoir").stderr)
        # The command line wins
        self.assertEqual(self.vidclip(URL, "bonjour", "au revoir", "--max", "60").returncode, 0)

    def test_mistakes_in_the_configuration_file(self):
        for text, message in (("dri = ~/x", "config:1"), ("\ndir", "config:2"), ("max = long", "--max")):
            with self.subTest(text):
                self.configure(text)
                result = self.vidclip(URL, "bonjour")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_asks_when_the_only_match_is_not_exact(self):
        result = self.vidclip(URL, "au devoirs", answer="\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("84%", result.stdout)
        self.assertIn("Which one?", result.stdout)
        self.assertIn('84%: "au revoir"', self.vidclip(URL, "au devoirs", "--yes").stdout)
        self.assertNotIn("%", self.vidclip(URL, "au revoir").stdout)

    def test_says_when_the_list_of_matches_is_cut(self):
        for count, hidden in ((20, None), (23, "3 more")):
            with self.subTest(count):
                many = json.dumps(captions(*[(5000 * i, "bonjour") for i in range(count)]))
                self.vidclip("--clear-cache")
                with mock.patch.dict("os.environ", CAPTIONS=many):
                    out = self.vidclip(URL, "bonjour", answer="20\n").stdout
                self.assertIn("20. ", out)
                self.assertNotIn("21. ", out)
                self.assertIn(hidden, out) if hidden else self.assertNotIn("more", out)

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
