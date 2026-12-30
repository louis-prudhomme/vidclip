# vidclip

Cut a clip out of a YouTube video by what is said in it.

```sh
vidclip "https://www.youtube.com/watch?v=…" "first words" "last words"
```

vidclip finds the words in the video's automatic captions, plays the passage in a loop so
that you can adjust both ends, then saves it as an MP4.

## Install

You need Python 3.9 or later, which has everything vidclip imports, and three programs:

```sh
brew install yt-dlp ffmpeg mpv
```

vidclip itself is a single file. With [mise](https://mise.jdx.dev):

```sh
mise use --global github:louis-prudhomme/vidclip
```

Or download `vidclip.tar.gz` from the
[latest release](https://github.com/louis-prudhomme/vidclip/releases/latest) and put the
`vidclip` it holds in a folder of your `PATH`.

It is developed and used on macOS. The tests also run on Linux.

## Use

```sh
vidclip "<url>" "<words>"                        # one line
vidclip "<url>" "<first words>" "<last words>"   # a passage spanning several lines
```

Accents, case and small differences are ignored. If the words are said more than once,
vidclip lists the matches and asks which one you want.

mpv then loops the passage:

| Key | Action |
|---|---|
| ← / → | Move the start by 0.1 s |
| ↓ / ↑ | Move the end by 0.1 s |
| `i` / `o` | Start / end at the current position |
| Enter | Save |
| `q` | Cancel |

| Option | Effect |
|---|---|
| `--lang fr` | Language of the captions. Default: the one spoken in the video. |
| `--name "my clip"` | File name. Default: what is said. |
| `--max 120` | Longest passage, in seconds. |
| `--dir <folder>` | Where clips are saved. Default: `~/Movies/reactions`. |
| `--clear-cache` | Delete the downloaded videos and captions, not the clips. |

## Files

- **Clips** are 480 px wide. An existing clip is never overwritten: the new one gets a number.
- **`library.jsonl`**, next to the clips, has one line per clip: file, quote, URL, start and end.
- **Downloads** are kept until no clip has used them for 30 days, so the next clip of the
  same video starts at once. They are in `~/Library/Caches/vidclip` on macOS, and in
  `~/.cache/vidclip` (or `$XDG_CACHE_HOME/vidclip`) elsewhere.

## Limits

The video must have automatic captions. YouTube sometimes refuses downloads for a while,
or changes in a way that breaks yt-dlp: try again later, or update yt-dlp.

Only cut and share what you have the right to use.

## Develop

```sh
python3 -m unittest discover tests   # no network, no yt-dlp, mpv or ffmpeg needed
ruff check . vidclip                 # vidclip has no extension: name it
```

To release, set `__version__` in `vidclip`, commit, then push the matching tag
(`git tag v1.2.3 && git push origin v1.2.3`). GitHub Actions runs the checks and publishes
the release.

## Licence

[MIT](LICENSE)
