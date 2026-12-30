# vidclip

Cut a clip out of a YouTube video by what is said in it.

```sh
vidclip "https://www.youtube.com/watch?v=…" "first words" "last words"
```

vidclip finds the words in the video's automatic captions, plays the passage in a loop so
that you can adjust both ends, then saves it as an MP4. It runs on macOS and Linux: see
[Install](#install).

## Use

```sh
vidclip "<url>" "<words>"                        # one line
vidclip "<url>" "<first words>" "<last words>"   # a passage spanning several lines
```

Accents, case, small differences and sounds such as `[Music]` are ignored. If the words are
said more than once, or only something close to them is, vidclip lists the 20 best matches
and asks which one you want. A single exact match is taken at once.

**The whole video is downloaded**, even for a clip of a few seconds: a video of several hours
takes time and disk space. It is kept for the next clips, see [Files](#files).

mpv then loops the passage:

| Key | Action |
|---|---|
| ← / → | Move the start by 0.1 s |
| ↓ / ↑ | Move the end by 0.1 s |
| Shift + arrow | The same, by 0.05 s |
| `i` / `o` | Start / end at the current position |
| Space | Pause |
| Enter | Save |
| `q` | Cancel |

To make the clip much longer, click on mpv's progress bar (move the mouse to show it), after
the end of the loop, and press `o` where the clip should end. Likewise, click before the loop
and press `i` where it should start. The arrows no longer seek, but holding one down keeps
moving its end of the loop.

| Option | Default | Effect |
|---|---|---|
| `--lang <code>` | the language spoken | Language of the captions, such as `fr`. In another language than the one spoken, they are YouTube's translation. `--lang ""` is the default again, if your configuration sets another. |
| `--name <name>` | what is said in the clip | File name. |
| `--max <seconds>` | `120` | Longest passage to look for. In mpv, you can make it longer. |
| `--width <pixels>` | `480` | Width of the clip. A video that is not as wide keeps its own width. |
| `--dir <folder>` | `~/Movies/vidclip` on macOS, `~/Videos/vidclip` on Linux | Where clips are saved. Unlike the default folder, it has to exist. |
| `-y`, `--yes` | off | Ask nothing: take the best match, the first one if several are as good, and save it without opening mpv, with a short margin on both sides. |
| `--clear-cache` | | Delete the downloaded videos and captions, not the clips, and exit. |
| `--version` | | Print the version and exit. |

### In scripts

With `--yes`, vidclip asks nothing and needs neither mpv nor a display. It exits with an error
if it saves no clip.

Cut several clips, from a file with a URL, a tab and the words on each line:

```sh
while IFS="$(printf '\t')" read -r url words; do
  vidclip --yes "$url" "$words" </dev/null || echo "No clip: $words" >&2
done < clips.tsv
```

`--yes` also takes a match that is only close: check the quotes afterwards. They are in
`library.jsonl`, next to the clips, which [jq](https://jqlang.org) reads:

```sh
cd ~/Videos/vidclip     # ~/Movies/vidclip on macOS

# File and quote of every clip
jq -r '[.file, .quote] | @tsv' library.jsonl

# Clips where a word is said
jq -r 'select(.quote | test("bonjour"; "i")) | .file' library.jsonl
```

## Install

### 1. The programs it needs

- **Python 3.9 or later** for vidclip itself, without any package. But current versions of
  yt-dlp need **Python 3.11 or later**: `pipx` fails to install them on an older one, such as
  that of Ubuntu 22.04. Homebrew and Arch bring their own.
- **yt-dlp**, recent, with a [JavaScript runtime](https://github.com/yt-dlp/yt-dlp/wiki/EJS)
  for YouTube, preferably Deno. The commands below install both.
- **ffmpeg**, with the `libx264` encoder.
- **mpv**, unless you only use `--yes`.

macOS, with Homebrew:

```sh
brew install yt-dlp ffmpeg mpv
```

Debian 12, Ubuntu 24.04, or later, with apt:

```sh
sudo apt install ffmpeg mpv pipx yt-dlp-     # the last "-" is not a mistake, see below
pipx install "yt-dlp[default,deno]"
pipx ensurepath                              # then open a new terminal
```

`yt-dlp-`, with a final `-`, tells apt **not** to install its own yt-dlp, and to remove it if it
is there. apt would otherwise add it along with mpv, and it is often too old for YouTube.

Arch Linux:

```sh
sudo pacman -S --needed yt-dlp ffmpeg mpv
```

Fedora, whose own `ffmpeg-free` lacks `libx264`, with the ffmpeg of
[RPM Fusion](https://rpmfusion.org/Configuration):

```sh
sudo dnf install "https://mirrors.rpmfusion.org/free/fedora/rpmfusion-free-release-$(rpm -E %fedora).noarch.rpm"
sudo dnf install --allowerasing ffmpeg mpv pipx
pipx install "yt-dlp[default,deno]"
```

On another distribution, install ffmpeg and mpv with its package manager, and yt-dlp in
[one of these ways](https://github.com/yt-dlp/yt-dlp/wiki/Installation).

Then check which yt-dlp runs, and that its version is only a few months old at most:

```sh
command -v yt-dlp && yt-dlp --version
```

After pipx, it should be the one in `~/.local/bin`. If it is not, log out and in again.

### 2. vidclip

With [mise](https://mise.jdx.dev):

```sh
mise use --global github:louis-prudhomme/vidclip
```

Or download `vidclip.tar.gz` from the
[latest release](https://github.com/louis-prudhomme/vidclip/releases/latest), and unpack it
in a folder where it will stay:

```sh
mkdir -p ~/.local/share/vidclip ~/.local/bin
tar -xzf vidclip.tar.gz -C ~/.local/share/vidclip
ln -s ~/.local/share/vidclip/vidclip ~/.local/bin/
```

`vidclip.lua` has to stay next to `vidclip`. `~/.local/bin` has to be in your `PATH`: on Debian
and Ubuntu, it is from the next login after it is created. On macOS, you can link into
`"$(brew --prefix)/bin/"` instead.

### Update

If downloads fail, update yt-dlp first:

```sh
brew upgrade yt-dlp     # macOS
pipx upgrade yt-dlp     # Debian, Ubuntu, Fedora
sudo pacman -Syu        # Arch Linux
```

For vidclip, run `mise upgrade github:louis-prudhomme/vidclip`, or unpack the new `vidclip.tar.gz` over the old one.

### Uninstall

Delete the downloads first, while vidclip is still there, then vidclip:

```sh
vidclip --clear-cache

# Installed with mise
mise unuse --global github:louis-prudhomme/vidclip

# Installed from the archive
rm ~/.local/bin/vidclip
rm -r ~/.local/share/vidclip
```

Your clips stay where they are, and so does `~/.config/vidclip`, if you created it. yt-dlp,
ffmpeg and mpv stay too: remove them the way you installed them, if nothing else uses them.

## Configuration

`~/.config/vidclip/config` (or `$XDG_CONFIG_HOME/vidclip/config`), on macOS and on Linux,
changes the defaults of these four options:

```ini
dir = ~/clips
lang = fr
max = 300
width = 720
```

yt-dlp also reads its own configuration, for instance for cookies or a proxy, and vidclip never
ignores it. It only undoes or works around what would break its clips, such as
`--sponsorblock-remove` or `-x`. With `-x`, the first clip of a video downloads it twice.
mpv's configuration is not read.

## Files

- **Clips** are in `~/Movies/vidclip` on macOS, and on Linux in `vidclip` in your folder for
  videos (`~/Videos`, `~/Vidéos`...), which vidclip creates. An existing clip is never
  overwritten: the new one gets a number.
- **`library.jsonl`**, next to the clips, has one line per clip: file, quote, URL, start and end.
  The quote follows the ends you choose.
- **Downloads** are whole videos and their captions, in `~/Library/Caches/vidclip` on macOS, and
  in `~/.cache/vidclip` (or `$XDG_CACHE_HOME/vidclip`) on Linux. The next clip of the same video
  starts at once, unless it needs a larger `--width`.

**Old downloads are only deleted when you run vidclip**: each time you ask for a clip, it deletes
those that no clip has used for 30 days. If you stop using it, they stay on your disk until you
run `vidclip --clear-cache`.

## Limits

The video must have automatic captions. YouTube sometimes refuses downloads for a while,
or changes in a way that breaks yt-dlp: try again later, or [update yt-dlp](#update).

Only cut and share what you have the right to use.

## Develop

`vidclip` is the Python script, and `vidclip.lua` the mpv script that moves the ends of the
passage. With mise, which installs the linters and formatters (ruff, selene and stylua):

```sh
mise run test     # without network; the tests of vidclip.lua need mpv and ffmpeg
mise run lint
mise run format
```

To release, set `__version__` in `vidclip`, commit, then push the matching tag
(`git tag v1.2.3 && git push origin v1.2.3`). GitHub Actions runs the checks and publishes
the release.

## Licence

[MIT](LICENSE)
