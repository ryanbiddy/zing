# Build a creative library

Which launch films put a customer’s post on screen? What does the viewer hear
just before a joke lands? How long does the first readable product shot last?

Use `zing creative` to keep the evidence for those questions, replay a moment,
and turn a few choices into a shot list. The library runs from a local HTML file.
It works without a server or a Zing account.

## Start with one film

Follow [Install](INSTALL.md) for Python, FFmpeg and the checkout. For this flow
use `uv sync --frozen --extra factory --extra render` or the full install.
The examples use `zing` from that environment. In a checkout, prefix it with
`uv run --frozen`.

```sh
zing creative study launch.mp4 --title "First release" --author "Our team"
zing creative list
zing creative library
```

Open the printed `index.html` in a browser. **Films** opens each reference at
a featured moment. **Moments** searches across films. Play a moment again,
jump to a beat or scrub the whole movie with the player controls. The tracks
below the player separate spoken words, text read from pictures and saved stills.
Reload the page after changing the library from the terminal.

A study can begin with a public video URL, a local file, a saved Uoink item or
an existing Zing study. Use material you have permission to study.

```sh
zing creative catalog
zing creative catalog lowkey
zing creative study lowkey:lowkey/launch
zing creative study "path to a saved Uoink item folder"
zing creative study uoink:ITEM_ID
zing creative study STUDY_SLUG --breakdown
```

- **Lowkey.** `catalog` reads the public [Lowkey gallery](https://lowkey.so/).
  Copy the `lowkey:company/film` reference for a film you want. Only studying
  that reference requests its stream. The selection and the gallery format can
  change. If access fails, supply a local copy you have rights to use.
- **Uoink folder.** Choose one item folder with its same-named JSON sidecar.
  Zing reads the timed transcript, local screenshots and the movie named in
  `media_file` when present. It leaves the save untouched. Without a movie,
  you can still check a picture at its saved time or find a line in the
  transcript. You need moving footage to verify a cut, and audio to verify a
  sound cue.
- **Uoink ID.** A configured [Uoink peer](CONNECT.md) can hand over its kept
  movie. Zing checks the byte count and SHA-256. If the peer is unavailable
  or no movie was kept, give Zing the item folder. It won't fetch a replacement
  from the original URL.
- **Existing study.** `--breakdown` reuses the movie and measurements in the
  selected workspace. Older studies may only have caption text. Run
  `zing creative rescan FILM_ID` to read the screen from the saved movie.

Use `--workspace PATH` after any subcommand to choose one library. By default
it lives under `ZING_HOME/creative`, usually `~/.zing/creative`. Identical
media bytes reuse the existing film. A different encode can produce a separate
record even if the edit looks the same. Keep one reviewed copy when comparing
techniques.

If OCR was unavailable on the first pass, `zing creative rescan FILM_ID` also
works on saved Uoink screenshots. It uses only the existing local pictures.
It keeps the original study, notes and choices. A failed retry leaves the
previous scan in place. A transcript without pictures has nothing to scan.

## Search for a creative choice

```sh
zing creative find "what videos use tweet screenshots"
zing creative find "jokes" --status director
zing creative find --kind transition --film FILM_ID
zing creative find --tag pace-change
zing creative find "the phrase you remember" --kind dialogue
zing creative find "the phrase you remember" --kind screen
```

Each hit has a time range, a moment ID and a link to the player. Use
`--json` for the source link, beat times, tags and adaptation notes. A
technique search for tweets checks visual tags. A video hosted on X or a
speaker saying “tweet” does not count as a visible post.

The player separates four kinds of evidence.

- **Measured** items include the first seconds, detected cut timings, audio
  level changes and text samples. OCR and transcription can miss words.
- **Check footage** marks a candidate. For example, an account handle and
  post controls in one OCR sample can flag a possible X post. Check the
  picture before using it as an example.
- **Vision draft** comes from an optional local model. It sees sampled
  pictures and available timed dialogue. It can miss a joke, confuse a held
  frame with a repeated action or invent a detail. It cannot listen to audio.
- **Director note** records an interpretation you or your agent checked.
  Each note pairs an observation with a reason it might work and an idea for
  using the technique in a different film. Only reviewed notes feed plans.

A cut count describes what the detector found. A camera move can look like a
cut, and fast inserts can fall between samples. The player uses up to 240
representative pictures per study. Check the movie at the reported time.

## Check the footage and save a reading

In the player, open an unreviewed moment and choose **Write a note** or
**Review draft**. Set the time range, highlight and tags. For a joke, add
separate beats for the setup and payoff. If the joke is visible in one
saved screenshot, use the picture's time twice and describe the two details
in reading order.

Choose **Dismiss suggestion** for a false detection. You can export a
dismissal on its own. Checking a candidate and saving a different reading
also removes the earlier suggestion. The measurements stay in the packet.
You can check one draft now and return to the rest later. Only the drafts
you check or dismiss leave **Needs review** after import. If you remove a
replacement from the export, an earlier dismissal still counts until you
choose **Undo dismissal**.
Browser storage is local to that browser and file location. Keep a copy of
the export.

```sh
zing creative review FILM_ID zing-review-FILM_ID.json
```

Replace `FILM_ID` with the 16-character value from `list` and use the actual
download path. The import checks the source hash and time ranges.

To revisit a reviewed film, expand **Review this moment**. Pick **Write a
note** for another observation or **Correct note** to update an existing
reading. Use the command shown with a follow-up export.

```sh
zing creative review FILM_ID zing-changes-FILM_ID.json --append
```

Corrections keep their moment IDs, links and preferences. The player records
which review you saw. If someone has changed the review since then, reload
the page and check the latest notes first. Use `--replace` only for a new
reading of the entire film. Zing archives the earlier version. Removing a
note or changing its tags can invalidate plans that rely on it.

### Ask an agent to do the read

```sh
zing creative packet FILM_ID --out evidence.json
zing creative review FILM_ID answer.json
```

Give your agent access to the evidence and the source files it needs. The
packet includes paths to the movie and numbered contact sheets, dialogue,
screen text, timing, a director’s checklist and a blank `answer`. Have the
agent watch and listen where it can, flag gaps, and save just the completed
answer. If its environment cannot play sound, leave sound judgments out.

### Draft visual notes locally

This optional step requires a local `llama-mtmd-cli` build with JSON schema
support, a compatible vision GGUF and its matching projector. The command
uses offline mode and does not download a model.

```sh
zing creative suggest FILM_ID --model vision.gguf --projector mmproj.gguf --llama /path/to/llama-mtmd-cli
```

You can set `ZING_CREATIVE_MODEL`, `ZING_CREATIVE_PROJECTOR` and
`ZING_CREATIVE_LLAMA` to those local paths. Then run `zing creative study
launch.mp4 --suggest` to do both steps. If the model fails, the measured
film is still saved. Use `suggest FILM_ID --start 8 --end 13 --out closer.json`
with the same configuration to inspect a short passage separately. A separate
file stays out of the index. Check the source and edit the answer before import.

## Make an original cut

Choose **Add to my cut** on reviewed moments, arrange them in **My cut**, and
export the picks. The order sets the order of your new shots. For a two-shot
selection, a complete path from the board to an MP4 looks like this.

```sh
zing creative plan "Our search tool" --board zing-picks.json --duration 2.5 --duration 4 --out search-cut
zing creative assemble search-cut/plan.json --clip opening.mp4 --clip result.mp4 --portrait --out search-cut/edit.json
zing render search-cut/edit.json -o search-cut/first-pass.mp4
```

The shot list gives a direction, rationale and source time for each shot.
Shoot or supply your own takes. The assembler places them on a continuous
30 fps timeline. It doesn't copy reference footage or recreate the effects.
Trim each take with a matching `--start` in seconds. Use `--music FILE` to
add a soundtrack you have permission to use. The default frame is 1920 × 1080.
`--portrait` makes it 1080 × 1920.

Instead of a board, repeat `--pick MOMENT_ID` in order. Repeat `--direction`
once per pick to tailor the instructions. Use `--seconds 15` to scale the
reference timings to one runtime or repeat `--duration` to set each shot.
With no selection Zing starts with your kept notes. If there are none it
suggests available roles from reviewed notes, excluding skipped ideas.

## Teach Zing what earns a place

**Keep idea** and **Skip idea** change the order in your browser. A second
click clears the selection. In **Patterns**, export the changes and run
`zing creative learn zing-choices.json` to use them in future plans.
From the terminal, `zing creative rate MOMENT_ID keep`, `skip` and `clear`
make the same choices directly.

Record results only when you have a comparable baseline from the same
platform, audience and measurement window. Open **Patterns**, choose
**Record a result** and select the `plan.json` for the finished cut. Pick a
metric, enter both percentages, export and run `zing creative learn zing-result.json`.
Load the same plan to correct a result. A duplicate export counts once.
The mean in Patterns is the average difference in percentage points across
the submitted edits that used the technique.

You can also enter the figures directly. The following numbers illustrate
the syntax.

```sh
zing creative outcome search-cut/plan.json --metric hold-3s --actual 68 --baseline 61
zing creative patterns --metric hold-3s
```

Choose `hold-3s`, `completion`, `click-through` or `conversion`. Values are
percentages from 0 to 100. Changing an entry updates that plan and metric.
Results for other metrics stay separate.

Each technique gets one preference per film. Mixed choices on the same film
cancel. Each distinct plan contributes one result per metric, even if several
shots use the technique. A tie counts as half a win. The ranking weights
preferences at 60% and above-baseline results at 40%. Each side starts with
one positive and one negative vote, giving an untested technique a neutral 50.
The score helps pick examples. A whole edit can beat its baseline for many
reasons, so it cannot establish that a particular shot caused the lift.

## Keep the evidence private

The local player contains transcript and screen text, notes and original links.
The `films` folder can contain full playable copies. Keep the entire workspace
private. A packet also includes local file paths. Sending one to another
service shares its contents. See [Privacy](PRIVACY.md) for network behavior.
