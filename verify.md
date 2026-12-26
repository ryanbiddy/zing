# Verify

How anyone changing Zing, person or model, proves the change works before
saying "done". You start with a branch. You finish with output you can paste
into the pull request. Reviewers hold you to [REVIEW.md](REVIEW.md).

The steps in sections 1 and 2 were run on Windows 11 at commit `a2861a02` on
2026-12-24, and the results quoted are from that run. The render steps were run
at `8636bf66` on 2026-12-25. Section 3 lists what failed and what was not run.
If a step stops working, fix this file in the same pull request.

## Ground rules

- Work in a throwaway folder. Pass `--workspace DIR` (or set `ZING_HOME`) and
  put factory projects in a temp folder. Never point a test at a real library.
- To test against an existing project or workspace, copy the folder and run on
  the copy.
- Write down the commit you tested. If the code changes, run the affected
  steps again.
- Tests passing is the floor. A change that touches media, captions, renders
  or credits also runs the real cases below.
- Say what you ran and saw. Anything you did not run is "unverified".
- Commands are bash. On Windows use Git Bash.
- Speech steps use a graphics card when Zing finds a usable one. The runs
  quoted here were on the CPU.
- Zing prints full paths. Trim your home folder out of anything you paste into
  a pull request.

## 1. Every change

```bash
uv sync --frozen --all-extras
uv run --frozen zing doctor                                   # prints "Core checks passed. Ready."
UOINK_URL=http://127.0.0.1:1 uv run --frozen pytest -ra       # full suite
uv run --frozen python -m tools.eval.public_tree              # "issues": []
uv run --frozen python packaging/mcp_stdio_smoke.py           # "ok": true, "tool_count": 55
```

`UOINK_URL` points the suite away from a Uoink app that may be running on the
same machine. CI sets the same value.

The FFmpeg gate (real FFmpeg, real OCR, skips count as failures) is in
[docs/DEVELOPER-GUIDE.md](docs/DEVELOPER-GUIDE.md):

```bash
ZING_REQUIRE_OCR=1 ZING_REQUIRE_FFMPEG=1 uv run --frozen pytest -q -m ffmpeg --expected-ffmpeg-tests 490
```

On the test machine the full suite took 34 minutes (10777 passed, 48 skipped)
and the gate 16 minutes (465 passed). Start them early.

A pull request runs the suite on Ubuntu, Windows and macOS, the FFmpeg gate
on Ubuntu and Windows (macOS runs a listed subset of it), `suite-smoke` (Zing
with Uoink and Writer, see [docs/SUITE-SMOKE-CI.md](docs/SUITE-SMOKE-CI.md))
and CodeQL. `suite-smoke` also runs on every push to `main` and once a day.

```bash
gh pr checks <number>
gh run list --workflow suite-smoke.yml --limit 3
```

## 2. Real cases CI cannot see

Run a case when your change can reach it. Each needs FFmpeg on PATH. Set a
scratch folder first:

```bash
T=$(mktemp -d)
```

### Cached video survives a re-study

By default Zing keeps a copy of each studied video at
`<workspace>/breakdowns/<slug>/media.*`. A second study of the same source,
passing or failing, must leave a playable copy there.

```bash
ffmpeg -v error -f lavfi -i "testsrc2=size=540x960:rate=30:duration=12" \
  -f lavfi -i "sine=frequency=440:duration=12" \
  -c:v libx264 -pix_fmt yuv420p -c:a aac -shortest "$T/talk.mp4"

uv run --frozen zing study "$T/talk.mp4" --workspace "$T/ws" --local-models-only
sha256sum "$T"/ws/breakdowns/*/media.mp4        # note the hash

uv run --frozen zing study "$T/talk.mp4" --workspace "$T/ws" --local-models-only
sha256sum "$T"/ws/breakdowns/*/media.mp4        # pass: same hash
ffprobe -v error -show_entries format=duration -of csv=p=0 "$T"/ws/breakdowns/*/media.mp4   # pass: 12.000000
```

Then two re-studies that must fail. Each has to exit 1 and still leave the
same hash and the same `12.000000`. **Both lose the video today**, see
"Known failing".

```bash
# a) the source goes bad but keeps its name, size and first megabyte
uv run --frozen python -c "import sys; p=sys.argv[1]; b=bytearray(open(p,'rb').read()); b[1<<20:]=bytes(len(b)-(1<<20)); open(p,'wb').write(b)" "$T/talk.mp4"
uv run --frozen zing study "$T/talk.mp4" --workspace "$T/ws" --local-models-only; echo "exit $?"
sha256sum "$T"/ws/breakdowns/*/media.mp4
ffprobe -v error -show_entries format=duration -of csv=p=0 "$T"/ws/breakdowns/*/media.mp4

# b) a link studied from a kept copy, then the kept copy is emptied
ffmpeg -v error -f lavfi -i "testsrc2=size=540x960:rate=30:duration=12" \
  -f lavfi -i "sine=frequency=440:duration=12" \
  -c:v libx264 -pix_fmt yuv420p -c:a aac -shortest "$T/kept.mp4"
U=https://video.example.invalid/watch/cache-check     # never resolves, so nothing is fetched
uv run --frozen zing study "$U" --kept-media "$T/kept.mp4" --workspace "$T/ws2" --local-models-only
sha256sum "$T"/ws2/breakdowns/*/media.mp4
: > "$T/kept.mp4"
uv run --frozen zing study "$U" --kept-media "$T/kept.mp4" --workspace "$T/ws2" --local-models-only; echo "exit $?"
sha256sum "$T"/ws2/breakdowns/*/media.mp4
ffprobe -v error -show_entries format=duration -of csv=p=0 "$T"/ws2/breakdowns/*/media.mp4
```

### A long source, to the last word

Use a talk of an hour or more that you may use. The run quoted here used a
65-minute public-domain NASA podcast episode. Transcription ran on the CPU and
took 5 minutes 17 seconds.

```bash
LONG=/path/to/talk.mp4
uv run --frozen zing factory new "$T/long" --media "$LONG" --name "Show, Ep. 12" \
  --url https://example.org/ep12 --rights permission --moments 2 --offline --no-upscale
uv run --frozen zing factory run "$T/long"        # transcribes, then stops at pending/scout.md
ffprobe -v error -show_entries format=duration -of csv=p=0 "$LONG"                    # 3901.419000
uv run --frozen python -c "import json,sys; t=json.load(open(sys.argv[1],encoding='utf-8')); print(len(t), t[0]['s'], t[-1]['e'], t[-1]['text'][-40:])" "$T/long/transcript.json"
# 848 324.11 3747.35 n we have a podcast thanks for listening
```

Pass: the last segment is the last thing said, speech over music included.
Check it by playing the end of the file. A subtitle file is a second opinion,
not proof. Do not judge by share of the running time, because speech can stop
well before the file does. To see where sound stops, scan from just before the
last segment:

```bash
ffmpeg -hide_banner -nostats -ss 3745 -i "$LONG" -vn -af silencedetect=noise=-35dB:d=2 -f null - 2>&1 | grep silence_
# silence_start: 2.403521
# silence_end: 47.124021 | silence_duration: 44.7205
# silence_start: 75.239312
# silence_end: 77.964729 | silence_duration: 2.725417
# silence_start: 126.989688
# silence_end: 156.418667 | silence_duration: 29.428979
```

Here the transcript ends on the host's sign-off, one second from where the
published subtitles end (3746.4). The scan shows 45 seconds of silence and
then 80 seconds of outro. That outro has a spoken line that the transcript and
the subtitles both miss, so this file does not pass, see "Known failing".

If you have subtitles, `--transcript talk.srt` skips the transcription
(`--offset SECONDS` shifts them). That run's `transcript.json` held all 1654
cues.

Then cut from the end of the episode. Cutting needs the face model, and a new
`ZING_HOME` does not have it. Without it the first cut exits 2 with
`YuNet model missing or corrupt`. Fetch it once:

```bash
uv run --frozen zing layout fetch-model           # "verified": true
```

The scout normally picks the moments. For this case, write its answer by hand
on purpose: two moments, one of them ending on the episode's last sentence.
Then add one clip just under the three-minute limit. The answer format is in
each `pending/*.md` file. Save the answer as `$T/scout.json`.

```bash
uv run --frozen zing factory answer "$T/long" scout "$T/scout.json"
uv run --frozen zing factory run "$T/long"        # cuts, then stops at clipNN-plan and clipNN-copy
uv run --frozen zing factory clip "$T/long" --start 3532.16 --end 3711.09 --hook "How astronauts train for the *moon*"
uv run --frozen zing factory run "$T/long"
for c in clip01 clip02 clip03; do
  uv run --frozen python -c "import json,sys; w=json.load(open(sys.argv[1],encoding='utf-8')); print(sys.argv[2], w['duration'], [x['w'] for x in w['words'][:3]], [x['w'] for x in w['words'][-3:]])" "$T/long/$c/words.json" $c
done
# clip01 37.089 ['love', 'the', 'spacewalk'] ['that', 'stuff.', "That's"]
# clip02 34.194 ['Anne', 'and', 'Kayla,'] ['Thanks', 'for', 'listening.']
# clip03 172.337 ['of', 'us', 'have'] ['inside', 'experience.', 'This']
```

Compare the words. A second run gave clip 1 a length of 37.069 with the same
words.

Pass: every clip's caption words start on the first word of its first
sentence and end on the last word of its last one. The clip that ends the
episode ends on the host's last word. Clip 2 passes. Clips 1 and 3 do not, see
"Known failing".

### The same clips, rendered

Answer each `clipNN-plan` and `clipNN-copy` prompt in `pending/` (the format is
in the prompt), run, answer the `clipNN-context` prompts, and run again. Rendering
needs the sidecar and a browser, see `zing factory doctor`.

```bash
uv run --frozen zing factory answer "$T/long" clip01-plan "$T/clip01-plan.json"    # and -copy, for each clip
uv run --frozen zing factory run "$T/long"        # renders clip.mp4 (9:16) and clip-1x1.mp4 in each clipNN
```

Then check the video, not the log:

- **Captions to the last word.** Compare the last burned caption with the last
  word you hear. Transcribe the finished file with a model that had no part in
  the cut and compare it with `words.json`, the middle included.
- **Text clear of faces.** Look at a frame for every second and every cut, in
  every shape. Check the hook plate and the credits as well as the captions. Do
  not rely on a face detector alone: it finds no face when the plate hides it.
- **A re-run keeps finished work.** Fix a caption word, rate a clip, run until
  nothing is pending, then:

  ```bash
  (cd "$T/long" && sha256sum clip*/*.mp4 ratings.json clip*/word-fixes.json) > "$T/before.txt"
  uv run --frozen zing factory run "$T/long"
  (cd "$T/long" && sha256sum clip*/*.mp4 ratings.json clip*/word-fixes.json) | diff "$T/before.txt" - && echo same
  ```

- **Credits survive.** The rights label, source link and visual credits reach
  `post.json`, `receipt.json` and the picture. Use a plan with `visual_requests`
  on a project that is not `--offline`.
- **Would you post it.** Play it at phone size with sound.

## 3. Known failing or unverified

Checked at `a2861a02` on 2026-12-24, and the renders at `8636bf66` on
2026-12-25. Do not hide these, and do not count them as passes. Remove an entry
only when the step above passes.

### Failing: a failed re-study loses the cached video

Both sub-cases of "Cached video survives a re-study", on the plain CLI with no
network. The first study and the unchanged re-study both gave hash
`c5330831...` and `12.000000`.

a) Source corrupted after its first megabyte. The cached copy is overwritten
with the bad bytes (hash becomes `61b9c133...`):

```text
zing study: ffprobe failed on media.mp4:
[mov,mp4,m4a,3gp,3g2,mj2 @ ...] moov atom not found
<T>\ws\breakdowns\talk-ca1aa41d\media.mp4: Invalid data found when processing input
exit 1
```

b) Kept copy emptied. The cached copy is deleted. The folder holds only
`breakdown.json`, `breakdown.md` and `frames`:

```text
zing study: could not resolve host video.example.invalid
exit 1
sha256sum: '<T>/ws2/breakdowns/*/media.mp4': No such file or directory
```

In both, the earlier `breakdown.json` is still there, so the study looks
intact until something asks for the video. A second model reran these steps
and saw the same hashes and exit codes.

### Failing: a line spoken over the outro music is not in the transcript

From "A long source, to the last word". Zing's transcript of the last 156
seconds of the file (from 3745) stops at the sign-off, 2.36 seconds in:

```text
Subscribe to Houston. We have a podcast. Thanks for listening.
```

The words can be recovered. On 2026-12-25 the same audio went through the same
speech model (`large-v2`) with the voice filter off and word timing on:

```text
3805.5  Welcome to space shuttle.
3806.1  Roger, zero G and I feel fine.
3808.2  Shuttle has cleared the path.
3809.2  It became a date for all mankind.
3811.2  Actually, it's a huge honor to break a record like this.
3813.6  Not because they are easy, but because they are hard.
3816.6  Never too stupid.
3817.7  Welcome to space.
```

Some words are wrong, but it reads as a montage of famous space recordings in
the show's theme music, not the host. `small` heard most of the same lines, and
`small.en` heard only the last. With the voice filter on, none of the three heard
any of it. Reducing the music first did not get `large-v2` past the filter, and
gave it fewer lines with the filter off. Zing has no setting that turns the filter
off.

The lines are still missing, but Zing now says where to listen. On the same
episode `zing factory run` prints, before the scout step:

```text
There is sound but no words in the transcript at 0:00 to 5:24, 1:03:11 to 1:04:32. It may only be music. If someone speaks there, that line is missing from the transcript.
```

The second stretch holds the montage. A lower threshold on the voice filter does
not find it: the filter scores that stretch 0.01 out of 1 or less.

The filter also loses the start of the show. The transcript opens on "of
Houston." at 324.11. With the filter off, the same model hears "Hello, welcome,
welcome to a live episode of Houston, we have a podcast", and the published
subtitles open on it too.

### Failing: cuts that start late and end on a stray word

From "A long source, to the last word", two of three cuts. Clip 1 was asked to start on "I really love the spacewalk training" and starts
on "love". Clip 3 was asked to start on "Some of us" and starts on "of us".
Both end with the first word of the next sentence, given no length. Clip 3 was
also asked to end at 3711.09 and was cut to 3717.83, one sentence later.

A render on 2026-12-25 gave the same words. Two speech models on the finished
files agree that "I really" is missing from clip 1. In clip 1 the stray "That's"
is burned into the last caption (36.67 to 37.10 s) and is not in the audio. In
clip 3 the stray word does not show.

### Rendered on 2026-12-25: what the five cases showed

The three clips above, on Windows 11 at `8636bf66`, `desk` pack, 9:16 and 1:1,
with hand-written plans. Clip 1 was also built as a second project with pictures.
Every frame was checked against a face detector and the text boxes, and one frame
a second was looked at. A second model family looked at the same frames and would
not post clips 2 or 3 as they are.

| Case | Result |
|---|---|
| Captions to the last word | **Pass at the end, fail inside.** The last word is captioned in all three clips. Clip 1 adds the stray "That's". |
| Text clear of faces | **Fail.** Captions stay clear. The hook plate does not. |
| A re-run keeps finished work | **Pass.** |
| Credits survive | **Pass in the files, fail on screen.** |
| Would you post it | **No**, none of the three. |

**Captions inside the clip.** Clip 3 has no caption for four spoken words ("All
of this new", 99.4 s) and shows "exciting." at 152.7 s, which nobody says. From
about 155 s its captions lose their capitals ("russian", "so i don't"). A caption fix
that changes the number of words becomes one unbreakable word, so that caption
shrinks (clip 1, 30 s). In another render, a broken character from the speech
model was burned in after the last word.

**Text over faces.** The hook plate stays at one height. In clip 1 it covers the
speaker's eyes and nose for the first 1.5 seconds in 9:16, and up to 37% of the
face in 1:1. In clip 2 it hides a face for the first 5.5 seconds in 9:16. Captions
touch a chin in a few frames, never more than 3% of the face. They also print over
the text of an on-screen post (clip 3, 45 to 51 s) and of the show's closing card
(clip 2, 34 s).

**Re-run.** The second run took under a second. All nine videos (cuts included)
kept their hash and modified time. On a copy with a caption word fixed and the
clip rated, the fix, the rating and the renders were unchanged too.

**Credits.** `post.json` keeps the rights label and the source link, and
`receipt.json` keeps each picture's link and license. On screen:

- The episode is named only when the project has `--tag`. With `--name` and
  `--url` alone, as in the command above, the video never says where it is from.
- A caption covers a picture credit for half a second (4.97 to 5.47 s).
- A credit on a full-frame 9:16 picture sits at y 1872 to 1907 of 1920, where
  apps put their buttons. In 1:1, credits are 20 pixels tall.

**Would you post it.** The close-ups are sharp, the captions hold one band and
the sound is there to the last word. What stops it: a covered face in the opening
second, the camera on a silent guest while the host talks (clip 2, 0 to 9 s),
graphic cards that are mostly black with no captions, and the faults above.

Still unverified: nobody has listened to these files, they have not been played
on a phone, and 4:5, 16:9 and the other packs were not rendered.

### Unverified: other

- `suite-smoke` was not run locally. CI's run on `a2861a02` passed. Its guide
  says the local `--isolated-ports` mode ends in an expected rejection that is
  not a pass.
- The long-source run used a speech model that was already downloaded
  (`large-v2`; `zing doctor` lists the cached ones). A machine with no cached
  speech model was not tested.
- Steps were run on Windows 11 in Git Bash only. macOS and Linux are covered
  by CI for the suites, not for the real cases.
