# What stays local, and what connects

Zing measures and renders media on your machine. It has no telemetry or
analytics, requires no Zing account, and does not automatically publish drafts.
The stdio MCP connection needs no listening web service. Commands such as
`zing factory serve` start a local review server.
Your AI client has its own privacy policy and network behavior.

## Local media and AI clients

Local rendering, clip measurements, color matching, audio analysis and
local-photo meme rendering use local files. Results, reports and model caches
are saved on disk. Most MCP tools return paths and measurements. Reports can
also contain transcripts, captions, source URLs and filenames, which may be
sensitive even without a video upload.

**MCP `get_frames` returns image content to the connected client.** Use it only
with a client whose handling of those images you accept. A cloud AI client may
send images and other tool results to its provider. Timeline inspection returns
a local path. Choosing a local AI client is separate from installing Zing.

## Episodes, editing prompts and publishing

- New Studio episode projects are online. Pressing **Run** can send search
  terms to public image archives and download pictures. Check `network.jsonl`
  in the project folder. Create a [factory project](FACTORY.md#cut-from-unreleased-footage)
  with `--offline` to skip those searches.
- Studio recommends `claude` if Claude Code is installed. Accepting it or
  running the factory with `--judge claude` sends editing prompts to Anthropic
  through Claude Code. These can include transcript text and contact sheets
  of public images. Choose `host` to answer locally or with your own agent.
  The factory CLI defaults to `--judge host`. Your agent may still use a remote
  provider.
- Optional `--rank jev` sends transcript excerpts to Jev or Featherless, even
  without a key if you use the public demo. Offline projects skip remote ranking.
- [Channel tools](CHANNELS.md) can read public feeds and YouTube data. YouTube
  uploads are off by default. If you connect an account and enable publishing,
  Zing can send the video and its metadata to YouTube for a private or
  scheduled upload. Use `--dry-run` with the upload command to preview it.

## Downloads you request

Installing Zing and its extras contacts package registries. `zing setup --ffmpeg`
shows an OS package-manager command and requires an interactive typed **yes**.
JSON and non-interactive modes print only. Zing does not host, bundle or directly
download FFmpeg binaries; the package manager handles its own sources and terms.

Speech setup in Studio or doctor names the model before confirmation. The
explicit model setup `--yes` flag is download consent when a model is selected.
The separate Studio plan `--yes` flag is not model-download consent.
Speech files come from pinned Hugging Face revisions and are SHA-256 checked.
The ordinary study command never downloads a speech model.

The explicit OCR fetch command downloads pinned RapidOCR assets from ModelScope.
Layout model fetching retrieves the pinned YuNet model from GitHub. Font fetches
use the pinned URLs and hashes in the font library manifest. Optional CED audio
model setup is also an explicit, pinned download. These files are cached under
the Zing workspace and their setup commands report paths and verification.
Existing model caches may be reused. See [third-party notices](THIRD-PARTY-NOTICES.md).

**Text recognition.** The `zing study` command can start
RapidOCR's default engine, which may download missing model files even for a
local video. Studio, Match and Explain use local OCR files. Prepare those
files before working offline. OCR settings do not control episode picture
searches or editing prompts. See [the episode settings](#episodes-editing-prompts-and-publishing)
for those choices.

## Reference URLs

Supplying a URL asks Zing's downloader to contact that site and download media.
Match and Explain require explicit `--allow-download`; Studio includes a
reference-download consent step. Ordinary study accepts a supplied URL as the
request to fetch it. Preset/taste setup can study reference URLs too. Do not
describe these older entry points as having an extra confirmation prompt.
The remote service sees an ordinary download request, including your IP address.
Local source clips are not uploaded to match a reference.
Factory page captures block known ad and analytics hosts before DNS lookup and omit those requests from the network ledger.

## Creative library

[Creative study](CREATIVE.md) keeps a private library under `ZING_HOME/creative`.
A video import stores a playable copy, sampled pictures and measurements. The
offline player embeds screen text, timed speech, source links and notes. Keep
the whole directory private. A rescan reads local pictures. It can update the
searchable text without downloading the video. A local Uoink folder import reads that item’s
sidecar and referenced files. An item ID requests kept media and metadata
from the configured Uoink peer. A missing movie does not trigger a web fetch.

`zing creative catalog` requests Lowkey’s public gallery. Studying a `lowkey:`
reference requests the gallery and selected video. A direct public video URL
uses the ordinary study downloader. Following an original-source link in the
player opens that site in your browser.

`suggest` runs your specified local vision executable in offline mode with
sampled pictures and transcript fragments. The executable and model files
must come from a source you trust. A director packet contains local paths and
source evidence. If you give it to a cloud agent, that agent can receive the
contents you share. Browser choices, checked notes and shot selections use
browser storage until you export and import them. Imported results and their
baselines are in the local index. An exported result includes its shot plan.
Zing does not fetch
audience analytics or publish the edit.

## Uoink peer

Doctor and suite-aware commands can probe Uoink over loopback HTTP, including
the default `127.0.0.1:5179` endpoint when no override is set. Explicit peer
configuration and credentials enable saved-reference lookup, verified kept-media
reuse, notes and engagement operations. Zing does not read Uoink's token file
or put tokens in URLs. It works without the peer.
Local Uoink calls never use a proxy.

A saved `uoink:<id>` may refer to retained local media or a source URL.
Match uses verified retained media without a web fallback. Other study paths
can fetch a handoff's source URL when retained media is unusable; that acquisition
needs to be part of the user's request. Sharing a draft choice is explicit.
See [Connect](CONNECT.md) for the credential and handoff contracts.

## Meme templates and voiceover

Meme catalog searches use shipped metadata. Local-photo renders stay offline.
Requesting a named template can fetch its blank image from `api.memegen.link`
on a cache miss. Pass `--offline` to refuse that fetch. This is an image download,
not an upload of your photo.

The default voice engine is local. ElevenLabs is optional: choosing that
provider and setting `ELEVENLABS_API_KEY` sends the voiceover text and voice
request to ElevenLabs. A key alone does not select the provider. Local Kokoro
needs its runtime and model files already installed; it never silently switches
to a cloud engine. See [voice providers](../src/myzing/tts_providers.py).

## Keeping or removing files

Zing keeps project inputs by reference, generated outputs, measurements and
model caches on disk. Uninstalling the Python package does not delete them.
Review the workspace before deleting it, and keep drafts you want. See
[uninstall](INSTALL.md#uninstall). Your AI client's conversation history and
any remote provider's retention are controlled separately.
