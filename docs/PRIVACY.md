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

`zing creative sync` and `zing creative live --shelf PATH` read the item
folders directly under each selected shelf. Import history under `.inbox`
records hashed paths, file sizes, modification times and film IDs. Zing
doesn't edit Uoink files or change its media retention settings.

`live` serves this player on `127.0.0.1`. The launch link opens a private
session. Keep that link private. The player asks for updates while it is
open. After requests stop, the server finishes active work and exits after
an idle period. No scheduled task is installed.

Choosing **Follow new films** stores the public source and a listing history
in `.inbox`. Zing requests the listing and downloads newly listed videos
while the live player is open. Social feeds use the public downloader with
its configuration disabled, without browser cookies. **Also send new social
links to my Uoink app** sends each accepted public link to the configured
local helper. Its normal capture settings apply. Leave the box clear for
Zing alone. Stopping a follow leaves the existing copies and history in
your workspace. A download already in progress can finish.

`zing creative catalog` requests Lowkey’s public gallery. Studying a `lowkey:`
reference requests the gallery and selected video. A direct public video URL
uses the ordinary study downloader. Following an original-source link in the
player opens that site in your browser.

`suggest` and `brainstorm` run your chosen local model executable in offline
mode. Inputs can include sampled pictures, transcript fragments, checked
notes, editing preferences and your brief. Optional sound detection processes audio locally.
Use executables and models from sources you trust. A director packet contains
local paths and source evidence. A storyboard or pitch page can embed source
stills. Sharing these files with another person or a cloud agent shares
their contents.

**Plan my version** reads the selected item's details from the local Uoink
helper. Uoink passes the item ID and times to Zing. For a timed line it
also passes a digest of the words so Zing can reject a changed transcript.
The words and helper token stay out of the command line. Zing can store
the item's timed transcript and study a kept video locally. It falls
back to timed text when a saved movie cannot be read. Opening a moment
doesn't download the original or start a feed sync.

**Download assistant brief** creates a file on your computer. It can contain
source IDs, words from the selection and nearby lines, notes, text seen
on screen, and your directions. If you give it to another assistant, that
assistant receives those details. **Save shoot** writes the edited cut,
its source note and offline pages under `ZING_HOME/shoots`. The player
uses a local record of the last shoot you saved for that moment to offer
**Continue**. Your numbered recordings stay in the shoot you chose.

The player uses browser storage for drafts and shot selections. The live
player can save checked notes, choices and results directly to your local
library. Offline, export the changes and import them from the terminal.
The index includes recorded results and baselines. A result export includes
the plan. Zing doesn't fetch audience analytics or publish the edit.

The three bundled examples and their rehearsal pages work offline. The
rehearsal clock uses no camera or microphone. `creative prepare` reads local
metadata. Its report includes the script, locations, take filenames and
technical checks. It doesn't include recordings.

The MCP tools share this workspace. Job status and results stay in
`creative/.jobs`. A connected agent can receive local paths, transcripts,
picture descriptions, sound credits, results and directions it requests.
Check your client's data settings before sharing a private reference.
The live player requires confirmation over MCP. `creative_sources` can
check a followed feed once even when the player is closed. That check
honors the Uoink mirroring choice saved for the feed.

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
