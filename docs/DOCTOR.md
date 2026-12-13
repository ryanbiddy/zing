# Doctor and speech setup

Run `zing doctor` to check dependencies and cached speech models. The command
only inspects model files; it neither downloads nor runs transcription. Its JSON
output includes each model's cache path and whether Zing verified its SHA-256.
`zing setup` prints the same inventory before listing taste presets.

For clips with speech, install the `study` extra and prepare a model:

```console
zing doctor --speech-model small.en
```

The command asks for **yes** before downloading. Enter cancels. You can use
`zing setup --speech-model small.en` for the same operation; this invocation
only prepares speech and does not start a taste study.

| Choice | Download | What to expect |
|---|---|---|
| `small.en` | ~486 MB | Faster first English draft. Review names, accents, quiet words and caption timing. |
| `large-v2` | ~3.09 GB | Slower and multilingual, with higher speech accuracy. Still the `zing study` default. |
| `skip` | 0 MB | No spoken captions or whole-line continuity. Studio may exclude clips without safe speech timing. |

For a script, choose a model and explicitly authorize its download:

```console
zing doctor --speech-model small.en --yes --json
zing setup --speech-model large-v2 --yes
```

Without `--yes`, non-interactive setup refuses an uncached download. `--yes`
alone is invalid. Plain `zing doctor --json` remains read-only.

Downloads use immutable Systran model revisions with SHA-256 verification for
the weights, configuration, tokenizer and vocabulary. They use HTTPS only, on
the first request and on every redirect; a redirect to plain HTTP or another
scheme is refused before any bytes are read. Redirects to other HTTPS hosts are
followed, because Hugging Face serves files from its CDN, so the pinned size and
SHA-256 are the integrity guarantee, not the host name. Progress reports bytes
received; the receipt names verified hashes and bytes downloaded. The cache is
`ZING_HOME/models/speech/<model>/<revision>`. Temporary download files live beside
their destination and are removed on failure; a file left by a killed or crashed
download is removed when Studio stops its worker, or else by the next attempt,
which starts that file again. Only one process downloads into a model folder at
a time, and a second one waits for it.
Setup checks free space where `ZING_HOME` lives before downloading, and doctor
reports that drive's free space. A failed verification never replaces a cached
file. Zing checks the complete model before using it.

Existing complete local model directories and Hugging Face snapshots can also
be used offline. Doctor distinguishes these from Zing's verified cache and does
not claim to have tested native loading. Study loads the exact folder doctor
lists, read-only, so a snapshot from another publisher is used as reported.
Studio and doctor save your choice in `ZING_HOME/speech.json`, including
`skip`. Run `zing doctor --speech-model small.en` for English or use
`large-v2` for other languages to turn speech back on.
`ZING_WHISPER_MODEL` takes precedence over a run's choice and the saved
setting. Without a choice, Zing prefers a cached `large-v2`, then a cached
`small.en`. If neither is available, it reports the missing `large-v2`.
`zing study` leaves the transcript empty and prints setup instructions
when the model is missing. It never downloads a speech model.

If inference is unavailable, add the study extra, inspect the study warnings,
and resume the saved Studio session. Missing timed words remain missing evidence;
an audio stream alone does not prove speech or establish safe caption timing.
For a uv source checkout, `uv sync --frozen --inexact --extra study`
keeps the other installed extras. Doctor prints the checkout path so you
can run the repair from another directory. For a pip checkout, doctor
targets the project's Python and keeps the install editable.

If you used `uv tool install` with `--with`, doctor adds the missing
extra to that tool's environment in place. Your other packages stay
installed. If you reinstall the tool later, include the extra you added.

## Learned audio tags (optional)

The `audio` check reports NumPy availability. The optional `audio-ml` check
reports sherpa-onnx package presence and version, and verifies both CED assets
against pinned SHA-256 and byte size. It requires sherpa-onnx 2.0 or newer,
because 1.x wheels link GPL espeak-ng; tagging falls back to the heuristic on
an older runtime. It exposes the revision, runtime version, paths, and
`network_used: false`. This is a package/cache check; it does not start native
inference or promise that inference will succeed.

Install `myzing[audio-ml]`, then prepare the Apache-2.0 CED-mini weights
(about 10.5 MB) with the same consent rules as speech models:

```console
zing doctor --audio-model ced-mini
zing setup --audio-model ced-mini --yes
```

Interactive runs ask for **yes**; scripts and `--json` need `--yes`, and `--yes`
alone is invalid. `zing audio fetch-model --consent` is the same download.
It uses the shared verified downloader above (HTTPS on every hop, pinned size
and SHA-256, one downloader per folder) into `ZING_HOME/models/ced-mini`.
Installing the extra does not fetch weights. Until both are available, audio
and music use the labeled heuristic fallback. See [Audio](AUDIO.md) for
confidence limits and [notices](THIRD-PARTY-NOTICES.md) for licenses and pins.

Doctor's existing Uoink peer check is separate from the offline audio checks.
During isolated acceptance, set `UOINK_URL=http://127.0.0.1:1` before running it.
