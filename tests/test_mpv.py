"""Tests of vidclip.lua in a real mpv without a window, and of the whole tool with real mpv and ffmpeg.

Skipped where mpv or ffmpeg is missing, except in CI, where they then fail.
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MISSING = [tool for tool in ("mpv", "ffmpeg", "ffprobe") if not shutil.which(tool)]
DURATION = 20


def setUpModule():
    if MISSING and not os.environ.get("CI"):
        raise unittest.SkipTest(f"not installed: {', '.join(MISSING)}")
    global tmp, video
    tmp = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(tmp.cleanup)
    video = Path(tmp.name) / "video.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc=size=640x360:rate=25:duration={DURATION}",
            "-f",
            "lavfi",
            "-i",
            f"sine=duration={DURATION}",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-c:a",
            "aac",
            str(video),
        ],
        check=True,
    )


class Keys(unittest.TestCase):
    def start(self, a, b):
        """mpv looping from a to b, paused, and ready for keys."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.chosen = Path(folder.name) / "chosen.txt"
        self.log = Path(folder.name) / "log"
        ours, theirs = socket.socketpair()
        self.addCleanup(ours.close)
        ours.settimeout(10)
        self.ipc = ours.makefile("rw", encoding="utf-8")
        self.addCleanup(self.ipc.close)
        with self.log.open("w") as log, theirs:
            self.mpv = subprocess.Popen(
                [
                    "mpv",
                    "--no-config",
                    "--vo=null",
                    "--ao=null",
                    "--input-terminal=no",
                    "--pause",
                    "--keep-open=yes",
                    f"--script={ROOT / 'vidclip.lua'}",
                    f"--script-opts=clip-out={self.chosen}",
                    f"--start={a}",
                    f"--ab-loop-a={a}",
                    f"--ab-loop-b={b}",
                    f"--input-ipc-client=fd://{theirs.fileno()}",
                    str(video),
                ],
                pass_fds=[theirs.fileno()],
                stdout=log,
                stderr=log,
            )
        self.addCleanup(self.stop)
        while json.loads(self.ipc.readline()).get("event") != "playback-restart":
            pass

    def stop(self):
        self.mpv.kill()
        self.mpv.wait()
        self.assertNotIn("Lua error", self.log.read_text(encoding="utf-8"))

    def command(self, *args):
        self.ipc.write(json.dumps({"command": args, "request_id": 1}) + "\n")
        self.ipc.flush()
        while True:
            answer = json.loads(self.ipc.readline())
            if answer.get("request_id") == 1 and "error" in answer:
                self.assertEqual(answer["error"], "success", args)
                return answer.get("data")

    def press(self, *keys):
        for key in keys:
            self.command("keypress", key)

    def loop(self):
        return [round(self.command("get_property", f"ab-loop-{end}"), 3) for end in "ab"]

    def assertLoop(self, a, b):
        """The script handles keys a little after mpv accepts them."""
        deadline = time.monotonic() + 5
        while self.loop() != [a, b] and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(self.loop(), [a, b])

    def test_arrows_move_the_ends(self):
        self.start(5, 8)
        self.press("LEFT", "LEFT")
        self.assertLoop(4.8, 8)
        self.press("RIGHT")
        self.assertLoop(4.9, 8)
        self.press("UP", "UP")
        self.assertLoop(4.9, 8.2)
        self.press("DOWN")
        self.assertLoop(4.9, 8.1)

    def test_shift_moves_the_ends_half_as_far(self):
        self.start(5, 8)
        for key, loop in (
            ("Shift+LEFT", (4.95, 8)),
            ("Shift+RIGHT", (5, 8)),
            ("Shift+UP", (5, 8.05)),
            ("Shift+DOWN", (5, 8)),
        ):
            with self.subTest(key):
                self.press(key)
                self.assertLoop(*loop)

    def test_i_and_o_use_the_current_position(self):
        self.start(5, 8)
        for key, position, loop in (("i", 6, (6, 8)), ("o", 7, (6, 7))):
            self.command("seek", position, "absolute+exact")
            while json.loads(self.ipc.readline()).get("event") != "playback-restart":
                pass
            self.press(key)
            self.assertLoop(*loop)

    def test_i_and_o_extend_the_loop(self):
        """After a click on the progress bar, outside the loop."""
        self.start(5, 8)
        for key, position, loop in (("o", 12, (5, 12)), ("i", 2, (2, 12))):
            self.command("seek", position, "absolute+exact")
            while json.loads(self.ipc.readline()).get("event") != "playback-restart":
                pass
            self.press(key)
            self.assertLoop(*loop)

    def test_loop_keeps_a_length(self):
        self.start(5, 5.25)
        self.press("RIGHT", "DOWN", "UP")  # the first two would leave less than 0.2 s
        self.assertLoop(5, 5.35)

    def test_loop_stays_in_the_video(self):
        self.start(0.05, DURATION - 0.05)
        self.press("LEFT", "UP")
        self.assertLoop(0, round(self.command("get_property", "duration"), 3))

    def test_enter_saves(self):
        self.start(5, 8)
        self.press("LEFT", "UP", "ENTER")
        self.assertEqual(self.mpv.wait(10), 0)
        self.assertEqual([round(float(t), 3) for t in self.chosen.read_text().split()], [4.9, 8.1])

    def test_enter_of_the_keypad_saves(self):
        self.start(5, 8)
        self.press("KP_ENTER")
        self.assertEqual(self.mpv.wait(10), 0)
        self.assertTrue(self.chosen.exists())

    def test_l_does_not_clear_the_loop(self):
        """mpv's own key for A-B loops."""
        self.start(5, 8)
        self.press("l", "LEFT")
        self.assertLoop(4.9, 8)

    def test_enter_without_a_loop_writes_nothing(self):
        self.start(5, 8)
        self.command("set_property", "ab-loop-a", "no")
        self.press("ENTER")
        self.command("get_property", "pause")  # still there
        self.press("q")
        self.mpv.wait(10)
        self.assertFalse(self.chosen.exists())

    def test_q_does_not_save(self):
        self.start(5, 8)
        self.press("LEFT", "q")
        self.mpv.wait(10)
        self.assertFalse(self.chosen.exists())


class WholeTool(unittest.TestCase):
    def test_clip(self):
        """Only the download is left out: the cache already has the video and its captions."""
        home = Path(tmp.name) / "home"
        cache = home / ("Library/Caches/vidclip" if sys.platform == "darwin" else ".cache/vidclip")
        tools = home / "bin"
        scripts = home / ".config/mpv/scripts"
        for folder in (cache, tools, scripts, home / "clips"):
            folder.mkdir(parents=True)
        # The user's own mpv scripts could take vidclip's keys
        (scripts / "own.lua").write_text(f'io.open("{home}/own-script-ran", "w"):close()')
        shutil.copy(video, cache / "abcdefghijk.mkv")
        shutil.copy(video, cache / "abcdefghijk.1280.mkv")
        segs = [{"utf8": "bonjour"}, {"utf8": " tout", "tOffsetMs": 500}, {"utf8": " le monde", "tOffsetMs": 1000}]
        (cache / "abcdefghijk.fr-orig.json3").write_text(
            json.dumps({"events": [{"tStartMs": 5000, "dDurationMs": 2000, "segs": segs}]})
        )
        (home / "enter.lua").write_text(
            'mp.register_event("playback-restart", function() mp.commandv("keypress", "ENTER") end)'
        )
        (tools / "mpv").write_text(
            f'#!/bin/sh\nexec "{shutil.which("mpv")}" --vo=null --ao=null --script="{home}/enter.lua" "$@"\n'
        )
        (tools / "yt-dlp").write_text("#!/bin/sh\nexit 1\n")
        for tool in tools.iterdir():
            tool.chmod(0o755)
        # A link, as in ~/.local/bin: the script has to find vidclip.lua from there
        (home / "vidclip").symlink_to(ROOT / "vidclip")

        env = {
            **os.environ,
            "HOME": str(home),
            "XDG_CACHE_HOME": "",
            "XDG_CONFIG_HOME": "",
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
        }
        command = [sys.executable, str(home / "vidclip"), "https://youtu.be/abcdefghijk", "bonjour tout"]
        command += ["--dir", str(home / "clips")]
        # The second one, larger than the video, keeps its width
        for more in ([], ["--yes", "--width", "1280", "--name", "large"]):
            result = subprocess.run([*command, *more], env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        self.assertFalse((home / "own-script-ran").exists())
        entries = [json.loads(line) for line in (home / "clips/library.jsonl").read_text("utf-8").splitlines()]
        entry = entries[0]
        self.assertEqual((entry["quote"], entry["start"]), ("bonjour tout", 4.7))
        self.assertEqual(entries[1], {**entry, "file": "large.mp4"})  # --yes is Enter at once
        probe = ["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=width", "-of", "csv=p=0"]
        width = subprocess.run([*probe, str(home / "clips/large.mp4")], capture_output=True, text=True, check=True)
        self.assertEqual(width.stdout.strip(), "640")
        probe = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=codec_name,width,pix_fmt:format=duration",
                "-of",
                "json",
                str(home / "clips/bonjour-tout.mp4"),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        data = json.loads(probe.stdout)
        self.assertEqual([s["codec_name"] for s in data["streams"]], ["h264", "aac"])
        self.assertEqual(data["streams"][0]["width"], 480)
        self.assertEqual(data["streams"][0]["pix_fmt"], "yuv420p")  # the video is in yuv444p, which few players read
        clip = (home / "clips/bonjour-tout.mp4").read_bytes()
        self.assertLess(clip.index(b"moov"), clip.index(b"mdat"))  # plays before it is all downloaded
        self.assertAlmostEqual(float(data["format"]["duration"]), entry["end"] - entry["start"], delta=0.1)


if __name__ == "__main__":
    unittest.main()
