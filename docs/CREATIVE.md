# Direct a shoot with Zing Creative

Which launch films put a customer’s post on screen? What does the viewer hear
just before a joke lands? How long does the first readable product shot last?

Use `zing creative` to replay a moment, check why it worked and plan your
own shoot. Open the live library for new saves and local brainstorming.
You can also browse a saved copy of the library offline.

## Plan a launch with no presenter

Choose Launch and include `screen only` in the available equipment. For example,
try `screen only, my own chat mockup, real screen recordings and original music`.
An agent can use the same words in `creative_brainstorm` with `format="launch"`.

Pick the moment you want to borrow. For a message exchange, keep the conversation
in place. Show one question, reveal the control that answers it and hold the
result long enough to read before the next bubble arrives.

The agent gets nearby picture and sound evidence in `edit_tracks` for saved
videos. Check the original before naming a genre or placing a cut on a beat.
Colour changes come from sampled stills. A timed transcript alone has no picture
or sound track. The selected moment stays separate from this context.

For supported Uoink transcript and Zing library searches, the local model
styles three built-in sequences. Zing supplies the recording steps. Check
the suggested layout against your recording before editing.

Open the shot list for the crop, picture change, exact overlay, optional
voiceover, sound and cut cue for each beat. Make those clips in your editor
and export the numbered takes. Zing uses the finished clips for assembly.

A screen beat has a **Layout** where a filmed beat has a camera position. Zing
refuses a screen-only answer with a missing layout, sound or cut, or with a
filmed setup in any beat. It can't judge the wording. If a beat reads like it
needs a person on camera, the pitch stays and you see a **Check** note in the
player, the shot list and the terminal. An agent gets the same notes in
`warnings` and should revise those beats before it shows you the ideas.

The notes come from a list of common phrases. "Cut to a talking head" gets
one. "Put a tripod at eye level. Step into frame." does not, and you'd still
have to film it. Read every beat before you start.

## Get started

Follow [Install](INSTALL.md) for Python, FFmpeg and the checkout. For this flow
use `uv sync --frozen --extra factory --extra render` or the full install.
The examples use `zing` from that environment. In a checkout, prefix it with
`uv run --frozen`.

### Try a shoot before collecting references

Run `zing studio` and choose **8**. Try the park, the mugs or the desk
presentation. Studio shows the plan before it writes anything. The examples
work without saved films, a model or an internet connection.

| Shoot | What to practice | What to record |
|---|---|---|
| `park` | Land in a desk chair at the same speed you left the slide. Then show the search result. | Seven landscape takes, 19 seconds in the edit |
| `mugs` | Play the host who uses the whole demo checking whether people can see the screen. Leave room for the people you hear in your head. | One portrait take, seven beats in 23.6 seconds |
| `presenter` | Give the viewer a question, point at the evidence, then show the test. | Three landscape takes, 20.6 seconds in the edit |

Or start the sketch directly.

```sh
zing creative example mugs --out my-sketch
```

Open `my-sketch/storyboard.html` for the drawings, dialogue, camera position
and sound cues. The park and mug boards include AI-generated framing guides.
Use `rehearse.html` for the three-second count-in and timed lines. Mirror
the text if you use a teleprompter with a beam splitter. The rehearsal
doesn't use your camera or microphone.

Try changing the host's last line. Choose **Rehearse take** in the
storyboard to practice the new line with the rest of the take. The
separate rehearsal page and `zing-storyboard.json` keep the original script.
Choose **Export board**. Move the latest download to your working directory.
If your browser added a number to the filename, use that name in the command.

```sh
zing creative plan "My meeting" --board zing-board-export.json --out my-meeting
```

Open `my-meeting/rehearse.html` to practice your new lines and timing. Record
the whole sketch in one take if you kept the original grouping. Save it as
`my-meeting/Takes/01.mp4`. For a second take, use `02.mp4`. Check the plan
you just made before you leave the location.

```sh
zing creative prepare my-meeting/plan.json --out my-meeting/check.html
```

The examples have no source film. Practicing with them leaves your library
and technique ratings alone.

### Keep up with new saves

Choose the folder that contains your Uoink item folders. Keep private shelves
out of the command unless you want their contents in this library.

```sh
zing creative live --shelf "path to a Uoink shelf"
```

On the first visit, Zing records which folders are already there and leaves
them alone. Save a new sketch in Uoink. While the player is open, Zing checks
the shelf about once a minute. New references appear at the top of **Films**.
Use **New saves** in the Highlights menu to see only arrivals you haven't
opened in this browser. If you're writing a note, choose **Show new saves**
when you're ready. Close the player to stop the checks. Run the same
command to catch up next time.
There is no background service to install.

- Repeat `--shelf` for another shelf. Add `--backfill` to include older saves.
  Zing reads up to four completed saves per shelf per pass. It waits for
  listed files to finish arriving and checks failures again on a later pass.
- The default limit is ten minutes per film. Set `--max-seconds 1200` to
  include a 20-minute reference. Pages, podcasts and Reddit threads are
  skipped. A shelf import uses the files Uoink kept. It leaves the original
  files and the app's retention settings alone.
- Add `--suggest` with the [local vision setup](#draft-visual-notes-locally)
  to draft notes when new saves have pictures. Zing also checks for unfinished
  drafts on automatic imports when you reopen with this option. Local model
  errors get another try after 30 minutes. A suggestion stays a draft until
  you check it.
- For one pass without the player, use
  `zing creative sync --shelf "path to a Uoink shelf" --new-only`.
  Leave off `--new-only` to include existing items. The default batch size
  for this command is eight. Use `--limit` to change it.

### Discover films from a public source

Open `zing creative live` with or without a shelf. Choose **Sources**,
then **Use Lowkey** and **Follow new films** for launch videos. Or paste a
public YouTube channel or playlist, TikTok profile or Instagram profile.
Use a channel's `/shorts` address to follow just the Shorts tab. Zing
removes common share tags such as `si` on YouTube and `igsh` on Instagram
before saving the address.

Following records the current listing. It starts collecting films that
appear on later visits. While open, the player checks each source about
every 30 minutes. It studies up to two new videos per source per check,
with a 512 MiB file limit and the same duration limit as shelf imports.
The social listing covers up to 30 entries. A film can drop off that list
between visits. A newly listed item can also be an older post.

Zing keeps a playable copy in your private library. With a configured
[Uoink connection](CONNECT.md), you can also check **Also send new social
links to my Uoink app** before following. Only new social videos accepted
by Zing go to Uoink. Lowkey films stay in Zing. A queued link means Uoink
accepted the request. It can still fail to save the post. If the local
helper is unavailable, Zing can retry a listed link without studying it
again. **Stop following** keeps the films you already have.

Sites can refuse public listing access. Zing doesn't sign in to your
social accounts or read private likes. If a profile requires sign-in,
save individual posts to the selected Uoink shelf. Open **Sources** to
check for skipped work, incomplete saves and access problems.

You can manage the same list from the terminal. A follow reads the current
listing. A check looks for new films once. To check while you work, open
`zing creative live`. To also send new social links to Uoink, add `--mirror`
when you follow a social profile.

```sh
zing creative sources follow lowkey
zing creative sources list
zing creative sources check lowkey
zing creative sources stop lowkey
```

### Study one film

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
  Copy the `lowkey:company/film` reference for a film you want. The catalog
  command only reads the listing. The selection and the gallery format can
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
  using the technique in a different film. These notes can earn credit in
  a plan. An unreviewed film can still inspire a new idea.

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
choose **Undo dismissal**. In the live player, choose **Apply to library**
to save checked notes directly. The offline player exports a file.
Browser storage is local to that browser and file location. Keep a copy of
the export.

One window edits a library at a time. If you open it in a second window, that
one is for reading until you close the first and reload. If an agent changes a
film's notes while you have a draft for it, Zing sets your draft aside and
offers it as an export. It never merges or applies it for you. A browser
without Web Locks can't protect drafts, so export your edits there.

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

## Listen for the cue

Use `zing creative sounds` to list audio credits and possible effects.
Try `zing creative sounds "chime"` to narrow the list. When a platform
audio ID, publication date and creator are available, compare distinct
creators in your library over two seven-day windows. A missing count means
there isn't enough evidence. These numbers can't tell you how often the
sound appears across a whole platform.

If the post identifies a song or includes a TikTok music or Instagram
audio link, Zing can keep that credit. Listen for the beat that matters.
Does the music stop just before the punchline? Does the chair squeak carry
over the cut? Save the timing as a director note. You can also record the
sound title and artist from the post.

```sh
zing creative sound FILM_ID --title "Sound title" --artist "Creator name"
zing creative sound FILM_ID --model /path/to/yamnet.onnx
zing creative find --kind sound
```

Use `--url` with the title to keep the official sound page. When posts
share a platform audio ID and have publication dates, the player counts
distinct creators using that sound in your library over the last seven
days and the seven days before that. This comparison only covers your
sample. It says nothing about chart position or permission to reuse a track.

For optional local detection, use the waveform file `yamnet.onnx` from
[the pinned YAMNet export](https://huggingface.co/audiomagic/yamnet-onnx/tree/f25b741c2f0bdc6d7e6db24b5fddda23347dbafd).
Zing checks its SHA-256 before loading it with ONNX Runtime.

```text
d3835ffbbd4a1bb3e777f0ca217b5007907f5171dd5d17c4236b95b2af8f908e
```

Set `ZING_CREATIVE_YAMNET` to that file to check new films automatically.
The detector marks possible music, laughter, clicks and other sounds. It
needs an audio track and cannot identify a specific recording. Listen to
the clip before you describe it. Use audio you have permission to include.

## Turn a reference into an original shoot

Start here when you want to film your own video. Pick a moment, tell
Zing what you have to film with, and use a local model or your assistant
to write three scripts. Choose one and change a line before you rehearse.
If you want a captioned clip of the existing recording, choose **7** in
Studio with the original video.

### Take the script from your desk to your phone

Choose **Phone rehearsal** on the storyboard after editing. Send the
latest `zing-rehearsal.html` to your phone. It contains the title and
filming cues for every take. It leaves out the reference card and footage.
Open the file in a browser for the countdown. If your phone only previews
the file, read the lines and directions below the title.

This is an offline copy. Download it again after a change. Switch to your
camera app to record. Transfer the files to the matching shoot’s `Takes`
folder using the names on the page. **Save shoot** keeps a version in the
local library. **Export board** gives an agent your editable script with
the source attached. Check the contents before sharing either file.

### Start with the second time someone says a line

Suppose someone asks “Who ordered that bell?” twice. The second time,
the question lands at 7.2 seconds and nobody answers until 10 seconds.
In the Uoink reader, choose **Plan my version**, search for `bell` and
select the second match. Zing keeps the words you picked even if another
speaker talks over them. To include the pause and any overlapping lines,
open **Choose an exact time** and enter 7.2 to 10 seconds. You can also
open a pin directly, even between lines.

The button needs a Uoink reader and a Zing launcher that both support
`plan_moment`. If the reader finds an older Zing, set
`UOINK_ZING_EXECUTABLE` to the absolute path of the new `zing` executable
in the helper's environment and restart the helper. Run
`zing from-uoink --probe` to check its features. **Make a Short with Zing**
still cuts the original footage.

In Zing's library, **Plan my version** opens a saved moment directly.
Check the time and evidence. A **Checked director note** gives a reviewed
explanation. A **Possible reading** suggests something to try. A gap in a
transcript shows when no words were transcribed. Play the saved clip, if
available, to hear what happened in that gap.

1. Give the scene a subject, a format, the people and props you have and
   a delivery. Try “I need permission for a coffee break”, “just me, a mug
   and one phone to film” and “so polite it hurts”.
2. Choose **Pitch three ideas** to use a configured local model. Without
   one, use **Download assistant brief**. Give the file to your assistant
   and ask it to return just the JSON object matching the schema. Read the
   brief before sharing it. Paste the answer and choose **Open three ideas**.
3. Choose **Direct this idea**. The beat marked **Turn** uses the move
   you selected. Change the line with **Edit beat** and choose **Rehearse
   take**. Check that the action fits the time and the equipment you have.
   For a continuous take, choose **Next beat** or **Previous beat** to
   pause on a line. **Play from here** starts there. **Restart** brings
   you back to the first line, ready for a fresh count-in.
4. In the live player, choose **Save shoot**. Zing puts the plan, shot
   list, storyboard and offline rehearsal in `ZING_HOME/shoots/<id>`.
   Copy your recordings to its `Takes` folder as `01.mp4`, `02.mp4` and
   so on. Use **Check takes again** to catch missing or short recordings.
   A continuous take needs one file for all its beats.

If the local player says it kept ideas 1 and 2, choose **Pitch three
ideas** again in the same session. Leave the moment and brief unchanged.
Zing retries idea 3. A different brief starts a fresh set.

If Zing flags one idea in an assistant’s answer, choose **Copy fix for
assistant**. Paste it in the same chat. The request asks for a correction
to that idea and leaves the other two alone. Paste the full reply back
into Zing and choose **Open three ideas**.

Reopen the same unchanged moment. **Continue** opens your last save.
**Earlier shoots** lists up to nine previous cuts, with a changed line or
action when available and a count of numbered recordings. Choose one to
rehearse it. Every cut keeps its own folder, source note and recordings.
You can always open a cut's `rehearse.html` directly, including after
you change a review. Save or export your board before closing the player.

The same selection works from the terminal. The first command needs the
local Uoink helper and its token. The other two use Zing library IDs.

```sh
zing from-uoink uoink:ITEM_ID --at 7.2 --until 10
zing creative brainstorm FILM_ID --at 7.2 --until 10 --topic "Asking for a coffee break" --resources "One actor, a mug and a phone to film" --voice "Painfully polite" --packet-only --out brief
zing creative brainstorm FILM_ID --moment MOMENT_ID --topic "An endless product demo" --format launch --out ideas
```

Use `--at` alone for a point, or add an exclusive `--until` up to two
minutes later. Alternatively, use a moment ID from `zing creative find`.
The first film supplies the selected moment. Up to two more can supply
supporting ideas. **Export for CLI** saves the inputs as
`zing-brainstorm.json` for use with `--brief` in the same library. To
preserve a particular speaker’s line when voices overlap, pass this file
to the CLI or give its path to `creative_brainstorm` as `brief`. A start
and end alone include all lines that overlap the range.

### Start with whole films

Open a film and choose **Brainstorm a sketch**. Pick a sketch, launch or
presenter format. Choose up to three references. Describe a situation and
what you have to film with. For example, try a founder who spends an entire
product demo making sure everyone can see the screen. One actor, a phone
and a blue mug are enough.

The live player uses the local model to propose three takes on the idea.
It leaves skipped notes out of the examples, gives kept notes priority and
uses the library's three-second hold ranking as an editing preference.
With local vision enabled, the model gets up to 12 frames divided among
the selected films that have pictures.
Choose one and change the performance, lines or timing. Switch pitches
to compare them. Each keeps its own edits and filmed takes in this browser.
Export any boards you want to keep before generating a new set or closing
the live player. With the offline player, export the brief and give the
file to `brainstorm --brief`.

```sh
zing creative brainstorm FILM_ID --format sketch --topic "The founder who never gets past screen share" --resources "One actor, a phone and a mug" --out ideas
zing creative brainstorm --brief zing-brainstorm.json --out more-ideas
```

Open `ideas.html`. Local generation uses `ZING_CREATIVE_MODEL` and the
vision setup above when a projector and pictures are available. For text
only, set `ZING_CREATIVE_TEXT_LLAMA` to `llama-completion` and leave the
projector unset. To work with another agent, add `--packet-only`. Give
the agent the saved `brief.json` and ask for an answer matching its schema.
Import it with `zing creative brainstorm --brief ideas/brief.json --answer answer.json --out pitches`.
Recreate the packet if the reference notes change.

**Storyboard this film** starts from checked moments. To mix examples,
choose **Add to my cut** on each note and **Direct my cut** in **My cut**.
The board shows where to put the camera and how to move. Compare **Blocking**
with the source **Reference** when a frame is available. Set the duration,
line, sound and exit for each beat. Choose **Keep rolling from the previous
beat** when a change in expression should happen in the same take.
**Shoot by location** groups the work without changing edit order.

Choose **Export board** to keep the edits. Put numbered recordings in a
folder in take order. A seven-beat performance filmed without a cut needs
only `01.mp4`.

```sh
zing creative plan "Screen share" --board zing-board-export.json --out shoot
zing creative assemble shoot/plan.json --takes my-recordings --out shoot/edit.json
zing render shoot/edit.json -o shoot/rough.mp4
```

Keep `storyboard.html`, `shot-list.md` and `plan.json` together. The board
can embed source stills. The rough cut uses the takes you supplied. Add
any recommended graphics and effects in your edit.

## Prepare for launch

You can give the crew just `plan.json` and the numbered recordings. Checking
or assembling them works on a second computer with an empty library. Read
the plan first. It includes directions, lines and reference credits. Keep the
original library for recording results against the techniques you used.

Before leaving a location, check you have every beat. In the mug example,
record one continuous take and put `01.mp4` in `my-sketch/Takes`. For the
park, record `01.mp4` through `07.mp4`. Zing also accepts MOV, M4V, MKV
and WebM. Keep just one recording per number in the folder.

```sh
zing creative prepare my-sketch/plan.json --out my-sketch/check.html
```

Open the report and choose **By location** or **Pickups**. A short recording
shows the first beat that won't fit. Zing checks picture duration after
trimming, accounts for phone rotation and flags a missing audio track on a
take with lines. A crop or audio warning leaves the decision to you.
Use `--takes FOLDER` to choose another folder. Repeat `--start SECONDS`
once per take, including zeros, to skip a count-in. Use the same offsets
when you assemble.

If you change the shot order, check the filenames against the new shot list.
Zing stops if a `Takes` folder belongs to another plan or contains numbers
outside the new plan. To reuse clips, pass one `--clip PATH` per take in the
new order to `creative assemble`. A plain folder without a plan carries no
record of what you filmed. Check the action in each clip yourself.

```sh
zing creative assemble my-sketch/plan.json --takes my-sketch/Takes --out my-sketch/edit.json
zing render my-sketch/edit.json -o my-sketch/cut.mp4
zing creative prepare my-sketch/plan.json --cut my-sketch/cut.mp4 --out my-sketch/final.html
```

If you request several aspect ratios or set `--picture-crop`, use the
actual delivery filename, such as `cut.9x16.mp4`, for `--cut`.
Each report is a snapshot. Use a new filename after a retake. The export
check compares aspect ratio and length to the plan and looks for an audio
track. Watch the cut yourself to check the performance, captions, mix and
credits before posting. Zing doesn't publish it.

## Direct a shoot with an MCP client

Follow [Connect](CONNECT.md) and run the server on the computer with the
footage. Try asking your agent to give you the mug sketch, rewrite the
scene for one person in a kitchen, and wait for your approval before
building the shoot.

1. Call `creative_example` with `name="mugs"` and a new `out` folder. Edit
   the returned `script` and pass it as `board` to `creative_plan` with a
   product title and a fresh output folder. This path needs no references.
2. For a reference, start `creative_study` with one saved Uoink item folder
   or a local movie. Whenever a call returns a job ID, poll `creative_status`.
   Use `creative_find` and the section names from `creative_packet` to
   compare the spoken setup, the picture and the pause before the payoff.
   If you have only text, leave the visual and audio claims open.
3. Save checked notes with `creative_review`. Start with the packet's
   `answer`, including its source fingerprint and review revision. To
   correct one note, use `mode="append"` and put its ID in `replaces`,
   with `null` for each new note. An empty array adds only new notes.
4. Give `creative_brainstorm` a topic, format, one to three film IDs,
   `resources` and `voice`. To direct a specific beat, supply either
   `moment` from `creative_find` or `at` in seconds with an optional
   `until`. Check the returned `focus`, including its source, time and
   `checked` flag. Each pitch needs a different `treatment` and a one-based
   `turn` pointing to the beat that uses source 1. The host gets instructions
   and a schema. Repeat those inputs with the returned `revision`, your
   `answer` and a new `out` folder. Open `ideas.html` to compare the three
   pitches. The `idea-1.json` through `idea-3.json` files keep the original
   pitches. If you edited a pitch, choose **Export board** and give
   `creative_plan` the latest downloaded `zing-board-export.json` as `board`.
5. Run `creative_prepare` before you leave the location, then
   `creative_assemble` and `render_edl`. Poll `get_render`. Check the
   finished file with `creative_prepare` using `cut`. Record real results
   with `creative_outcome` only after you have comparable figures.

### Let an agent start at a Uoink moment

With the local helper running and the MCP server configured for Uoink,
an agent can skip the manual brief export. For example, replace the sample
ID and time with a save you can open. Times are seconds.

```json
{"uoink":"uoink:studio00001","at":38.4,"topic":"A coffee break","resources":"One person, a mug and a phone"}
```

To look before you have a topic, pass just `uoink` and `at` to
`creative_open_moment`. For a film already in the library, pass `film` with
`at` or a `moment` ID from `creative_find`. You get the focus, the picture and
video paths when the video was kept, nearby edit evidence and any saved shoots.
No browser opens and nothing is downloaded. The first look at a Uoink save adds
it to the local library.

1. Pass those arguments to `creative_brainstorm`. Check the returned
   `focus`. A pin between lines gives you timing. Ask what happens there
   before attributing a sound, gesture or joke to the source.
2. If two people speak at once, inspect `matching_lines` (up to 12).
   Repeat the call with the chosen row’s `at`, `until` and `cue_hash`.
   You can supply the exact `line` instead of its hash. Check the quote
   again if the transcript changes. The selected text goes to the MCP host.
3. For a new shoot, use the latest brief and revision as in step 4 above.
   Recommend one idea and keep all three. Let the creator choose unless
   they asked you to pick. Pass only `board` to `creative_plan` to save
   that script alongside desktop shoots. Use the exported edited board
   whenever the creator has made changes.
4. Keep the returned `id`. Call `creative_plan` with only `resume` set to
   that ID to recover the paths and check recordings. You can also find
   recent IDs in `saved_shoots` for the same moment. If `current` is false,
   confirm the revision before filming. Repeating a save of an older
   script leaves the desktop selection alone.
5. Hand over the `rehearsal` file and stop for any `outstanding` takes.
   Resolve `confirm_order` in the prepare report. Once the recordings fit,
   review them before assembly. Publishing needs separate approval.

## Make an original cut

Choose **Add to my cut** on reviewed moments, arrange them in **My cut**, and
choose **Export shot list**. The order sets the order of your new shots. For a two-shot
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
click clears the selection. In the live player, open **Patterns** and
choose **Save choices**. Offline, export the changes and run
`zing creative learn zing-choices.json` to use them in future plans.
From the terminal, `zing creative rate MOMENT_ID keep`, `skip` and `clear`
make the same choices directly.

Record results only when you have a comparable baseline from the same
platform, audience and measurement window. Open **Patterns**, choose
**Record a result** and select the `plan.json` for the finished cut. Pick a
metric, enter both percentages and choose **Save result**. Offline, export
and run `zing creative learn zing-result.json`.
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
