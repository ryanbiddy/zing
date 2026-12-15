# Install Zing

Zing 1.0.0rc1 is a release candidate. It runs in a terminal, the window where you paste commands
and press Enter. No Zing account or API key is needed. Install Python, Zing's
Python packages and FFmpeg, then let `zing doctor` check them.

Install [uv](https://docs.astral.sh/uv/getting-started/installation/). It can
supply Python 3.11 or newer. Choose your system below to set up FFmpeg, then
[install Zing from source](#source-checkout-available-now).

## Windows

1. Open PowerShell in a folder you own, such as Documents. Reopen PowerShell
   if you just installed uv.
2. Check that PowerShell can find uv.

   ```console
   uv --version
   ```

3. Install FFmpeg with Windows Package Manager:

   ```console
   winget install --id Gyan.FFmpeg -e
   ```

   This ID selects Gyan's full build, which includes libass and libx264.
   If winget is missing, install Microsoft's App Installer from the Microsoft
   Store and reopen PowerShell. If you already use Chocolatey, its alternative is
   `choco install ffmpeg-full` in an administrator terminal. You only need one.
4. Reopen PowerShell and [install Zing](#source-checkout-available-now).

## macOS

1. Install Python 3.11 or newer from [python.org](https://www.python.org/downloads/macos/),
   or install [uv](https://docs.astral.sh/uv/getting-started/installation/) and let
   it manage Python. Open Terminal from Applications > Utilities.
2. Install [Homebrew](https://brew.sh/) using its instructions. Install FFmpeg:

   ```sh
   brew install ffmpeg-full
   export PATH="$(brew --prefix ffmpeg-full)/bin:$PATH"
   ```

   Homebrew's plain `ffmpeg` bottle lacks libass. `ffmpeg-full` is keg-only,
   so installing it does not put its commands first on PATH. Add the export
   line above to your `~/.zprofile` file to keep it for new Terminal windows
   (or your shell's startup file if you do not use zsh).
3. [Install Zing](#source-checkout-available-now) in the same terminal.

## Linux

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/), which
   can supply Python. If using your distribution's Python instead, it must be
   3.11 or newer. Open Terminal.
2. On Ubuntu or Debian, refresh the package list and install FFmpeg:

   ```sh
   sudo apt update
   sudo apt install ffmpeg
   ```

   On Fedora, use `sudo dnf install ffmpeg` after enabling a repository that
   supplies the full codecs, such as [RPM Fusion](https://rpmfusion.org/Configuration).
   Fedora's `ffmpeg-free` may lack libx264. Follow that repository's current
   instructions if packages conflict. Zing does not enable repositories or
   remove conflicting packages for you.
3. [Install Zing](#source-checkout-available-now) in the same terminal.

## Source checkout, available now

On the [Zing repository](https://github.com/ryanbiddy/zing), choose **Code >
Download ZIP**, extract it into a folder you own, then open your terminal in
that folder. You should see `pyproject.toml` in the file browser. Install uv
using the link above if you have not already, then run:

```console
uv sync --frozen --all-extras
uv run --frozen zing doctor
```

The first command installs the Python packages and can download Python. It
does not install FFmpeg or download speech models. In this checkout, put
`uv run --frozen` before each `zing` command in the guides. For example,
`zing setup --ffmpeg` becomes `uv run --frozen zing setup --ffmpeg`.

Run `uv run --frozen zing studio` for [your first draft](STUDIO.md#your-first-draft-in-10-minutes)
with generated media. For an episode, set up the renderer first.

### Try a shoot

Choose **8** in Studio, or run the following command from the checkout.

```console
uv run --frozen zing creative example park --out park
```

Open `park/storyboard.html` for the seven shots and `park/rehearse.html`
to practice. No reference videos, model downloads or factory setup are
needed for the [example shoots](CREATIVE.md#try-a-shoot-before-collecting-references).

### Episode clips

Install [Node.js 20 or later](https://nodejs.org/) with npm and either Chrome
or Edge. The setup command installs the renderer's Node dependency. The next
command downloads the YuNet face model for speaker framing.

```console
uv run --frozen zing factory setup
uv run --frozen zing layout fetch-model
uv run --frozen zing factory doctor
```

Check the browser and face model entries. Depth, cutouts and upscaling are
optional. For an English episode, [prepare the speech model](#models-and-disk-space)
before you start. Review the size before you confirm the download. For other
languages, replace `small.en` with `large-v2`.

```console
uv run --frozen zing doctor --speech-model small.en
```

Run `uv run --frozen zing studio` and choose **7** for episode clips. Use a
video at least 60 seconds long. Studio suggests Claude Code if it finds it.
With `claude`, editing prompts can send transcript text and contact sheets of
public images to Anthropic. Choose `host` to answer the prompts yourself or
with your agent. New Studio projects can search public archives for pictures.
For local-only assets, [create an offline factory project](FACTORY.md#cut-from-unreleased-footage).
Keep the terminal open and press **Run** on the review page to begin.

### Package install after publication

Version 0.0.1 is a placeholder. Once [PyPI](https://pypi.org/project/myzing/)
lists 1.0.0rc1, choose `pipx install "myzing[all]==1.0.0rc1"` or
`uv tool install "myzing[all]==1.0.0rc1"`. Run `zing doctor` and `zing studio`
directly. The episode renderer still needs its own setup.

## Let Zing help with FFmpeg

`zing setup --ffmpeg` shows the OS package-manager command, then asks you to
type **yes** in a terminal. Enter, `y` and `no` decline. It runs the package
manager only after that answer, then checks the FFmpeg found on PATH again.
The package manager may also ask for administrator credentials or confirmation.

`--yes` never skips this prompt. It also cannot select FFmpeg setup by itself.
`zing setup --ffmpeg --json` and `zing setup --ffmpeg --non-interactive` only
print instructions, as does piped input. They do not install anything.

Doctor requires FFmpeg and ffprobe 6.0 or newer, the libx264 encoder, libass
(`ass` or `subtitles`), and the drawtext, sidechaincompress, lut3d, xfade,
acrossfade and zoompan filters. Drawtext is used by some text features.
An installed binary alone does not prove that these are available.

If setup finishes but verification fails, reopen the terminal, apply any PATH
step shown and run doctor again. It checks the selected binary, so an older
copy earlier on PATH can hide your new install. Zing never downloads or bundles
FFmpeg binaries itself. Your package manager supplies them under their own
licenses, including GPL builds.

## Models and disk space

For speech, Studio offers **small.en**, about 486 MB for English,
**large-v2**, about 3.09 GB for multilingual speech, or **skip**, with no download.
Selecting a model and confirming a plan are separate from consenting to its
download. Type **yes** only if you want the listed files. To prepare English
speech separately, run `zing doctor --speech-model small.en` and confirm.
Studio and doctor save the choice for later runs. That command also turns
speech back on after you choose **skip**.

Speech downloads use pinned revisions and SHA-256 checks. They are cached in
`ZING_HOME/models/speech`; doctor names the cache and reports available space.
By default, Zing's model workspace is `.zing` in your user home folder; Studio
puts projects under `zing-workspace` in the current folder. Set `ZING_HOME` to
a folder you own if you want the model cache elsewhere. Reserve space for
Python packages, models, your source clips, temporary renders and draft copies.
The model size is not the total installation size. There is no fixed total
because source length, output shape and draft count change it.

OCR reads text already visible in a reference. If doctor reports missing
caption OCR assets, the explicit download command in a checkout is
`uv run --frozen python -m myzing.study.caption_models --fetch`. This command
is the consent step; it does not ask a second time. It downloads pinned,
hash-checked assets. Speech and OCR are unnecessary for the silent generated
clip walkthrough. See [troubleshooting](TROUBLESHOOTING.md) for optional face
and font setup, and [privacy](PRIVACY.md) for the older study command's OCR caveat.

## Uninstall

For a pipx install, run `pipx uninstall myzing`. For uv tool, run
`uv tool uninstall myzing`. For a checkout, close Zing and delete its `.venv`
folder in your file browser, then delete the source folder when you no longer
need it. Keep any drafts you want first.

These steps do not remove model caches, source media or exported drafts. Review
your `ZING_HOME` or `zing-workspace` folder before deleting it. Existing Hugging
Face caches can be shared with other tools. Remove FFmpeg through the package
manager only if no other app needs it. Remove Python, pipx or uv separately if
you no longer use them.

## Command verification

The RC1 source setup and MCP connection checks passed on Windows and Ubuntu
24.04 under WSL. On both systems, a checkout with only the MCP extra kept
it after running the study repair command from `zing doctor`. The Windows
generated-media walkthrough used FFmpeg 8.1.2. This pass did not run the
system package installers or test macOS locally. The PyPI commands still
need verification after publication.

Package references: [Microsoft's Gyan.FFmpeg manifest](https://github.com/microsoft/winget-pkgs/tree/master/manifests/g/Gyan/FFmpeg),
[Gyan build contents and Chocolatey commands](https://www.gyan.dev/ffmpeg/builds/),
[Homebrew ffmpeg-full](https://formulae.brew.sh/formula/ffmpeg-full).
