# Verify

How anyone changing Zing, person or model, proves the change works before
saying "done". You start with a branch. You finish with output you can paste
into the pull request. Reviewers hold you to [REVIEW.md](REVIEW.md).

The steps in sections 1 and 2 were run on Windows 11 at commit `a2861a02` on
2026-12-24, and the results quoted are from that run. Section 3 lists what
failed and what was not run. If a step stops working, fix this file in the
same pull request.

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
ZING_REQUIRE_OCR=1 ZING_REQUIRE_FFMPEG=1 uv run --frozen pytest -q -m ffmpeg --expected-ffmpeg-tests 465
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
# clip01 ['I', 'really', 'love'] ['about', 'that', 'stuff']
# clip02 ['kayla', 'this', 'has'] ['Thanks', 'for', 'listening.']
# clip03 ['Some', 'of', 'us'] ['for', 'the', 'moonwalking']
```

Those are the words of real cuts made on 2026-12-25 from that run's saved
transcript and word timings.

Pass: every clip's caption words start on the first word of its first
sentence and end on the last word of its last one. The clip that ends the
episode ends on the host's last word. The caption words come from the same
timings as the cut, so also check the sound: play the first and last seconds of
each `clipNN/cut.mp4`, or transcribe the file with another speech model.

Answering the plan and copy prompts and running again renders the clips. That
half is unverified, see below.

## 3. Known failing or unverified

Checked at `a2861a02` on 2026-12-24. Do not hide these, and do not count them
as passes. Remove an entry only when the step above passes.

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

The same audio through the same speech model with Zing's voice filter turned
off gives a line 72 seconds in (near 3817), inside the outro the silence scan
found:

```text
70.0 72.0 0.78  But because they are home, never used to.
72.0 74.0 0.78  Welcome to space.
100.0 128.0 0.75  Welcome to space.
```

The third column is the model's own no-speech score, so read these lines as
"a voice is there", not as exact words. A second model family found the same
line. Nobody has played it by ear yet. Zing gave no warning that it skipped
sound after the last segment.

### Failing: clip edges, third review

Reproduced at `3dfa194b`. Do not merge or release the edge code until 1 to 4
pass. "Main" is `8636bf66`.

1. **A re-cut changes edited copy.** Correct a caption from "win." to "Wynn.",
   then edit the post copy to say "It was a big win.", damage `cams.json` and
   run again. The copy now says "It was a big Wynn." and no old version is
   kept. Main keeps the edit.
2. **A whole take trimmed by an older Zing plays everything.** Main's trim
   leaves `whole` on the clip and does not mark it trimmed. Resumed here, a trim
   to "We won." plays "Hey. We won. Next." Main plays the trim.
3. **An edge can reach a word ten seconds away.** Transcript `We won.` 1-4,
   `Thanks.` 13-14. Word pass `We` 1-2, `won` 3-4, `Again.` 11-12, `Thanks.`
   13-14. A pick of 1-4 plays to 12. Main ends at 4.
4. **An older film stops once, then plays the wrong start.** With the scout's
   saved answer gone, the first run says to redo the scout. The second run cuts
   it on "love the spacewalk", not "I really love". Main is wrong every time.
5. **The finished sound is not what was checked.** Each join in a cut adds up to
   a frame, so captions and the end fade run early. A real clip with 14 joins was
   87 ms off by its end. A made-up one with 29 joins was 0.66 s off, and the
   fade removed its last words. In a film, about 20 ms of the word before each
   part plays. A word longer than a second can lose its quiet end. Main has all
   three.
6. **Changed numbers and some "not"s pass.** "fifteen" and "fifty", "15" and
   "50" inside a clip, "-5" and "5", "can" and "cant". So does a whole "No."
   that only the transcript has, inside a pick made by time. Main is wrong too.
7. **A trim stopped half way splits a clip's old version.** Its copy lands in
   `versions/clip01-1` and its plan answer and rating in `versions/clip01-2`.
8. `--clips ,` means every clip. A torn `plan.json` in one clip stops a run for
   another. A transcript row that ends before it starts is accepted. A rating
   for a clip that has no folder yet moves to the new clip after `redo scout`.
   Main has all four.

### Clip edges: what is checked

`tests/test_factory_clip_property.py` makes up talks where every word is known
and runs the real factory with only FFmpeg faked:

```bash
uv run --frozen python tests/test_factory_clip_property.py . 500 90000         # any new first number
uv run --frozen python tests/test_factory_clip_property.py . 500 90000 hard    # with the two blind spots below
```

It says `0 wrong` on the first today. **That is not proof that a clip is right,
and it passed with every failure above in the tree.** It checks the cut's own
list of ranges, never the sound. Moving every audio cut by 250 ms still gives
`0 wrong`. It never edits, trims, interrupts or upgrades a project, and its
talks have no numbers.

**Real cuts.** The three clips in "A long source, to the last word" were cut
again on 2026-12-25. Zing timed the words with `large-v2`. `small.en`, which had
no part in the cut, heard the picked first and last words in all three finished
files. So did `base`, except that it missed the name that opens clip 2.
**Unverified: by ear.** Nobody has listened to one yet. Keep this line until
someone has.

**Not caught.**

- A word the timing missed whose sound sits inside the time of the word before
  it, and a word said twice of which each pass lost a different copy. With both
  put in on purpose (`hard`), 2 to 5 of about 3,750 made-up picks were wrong.
- A word both speech passes missed. It can sit in the quiet at an edge. Clip 3
  above is one: a drawn-out "And" just before "Some of us" is in neither pass,
  and about 50 ms of its end opens the clip.
- Zing knows "not", "never" and the like in English only.
- A pause next to a word that only the transcript has is left in, because the
  missed word may be there. Clip 1 above keeps one of 1.8 seconds.

**Stops too often?** On 64 stretches picked in real projects, 15 stopped. Most
stops are a word at the edge that one pass did not have.

### Unverified: everything that renders

Not run. The test machine was holding renders for another program all
session. Two queued renders each waited two hours and were stopped without
starting. The hold read:

```text
Hold renders, transcription and local models. Everything else can run.
```

One clip has been rendered since, on 2026-12-25 at `3dfa194b`: clip 1 of the
long-source case in 9:16 and 1:1, with a plan written by hand. The last word
plays at full level and has its caption. In the 9:16 file the yellow headline
covers the speaker's eyes in the opening wide shot. Nobody has played it with
sound.

A change that touches captions, rendering, credits or re-runs is unverified
until someone takes the long-source case through its render and adds what
they saw here:

- **Captions to the last word.** In each rendered file from the long-source
  case, the burned captions run to the last word spoken.
- **Captions clear of faces.** Looked at in frames from every shape rendered
  and in the playing clip.
- **A re-run keeps finished work.** Hash a finished project, run it again, and
  compare. Cuts, clips, ratings and edits are unchanged.
- **Credits survive.** The rights label, source link and visual credits the
  project was given reach what ships with each clip.
- **Would you post it.** Played at phone size with sound.

### Unverified: other

- `suite-smoke` was not run locally. CI's run on `a2861a02` passed. Its guide
  says the local `--isolated-ports` mode ends in an expected rejection that is
  not a pass.
- The long-source run used a speech model that was already downloaded
  (`large-v2`; `zing doctor` lists the cached ones). A machine with no cached
  speech model was not tested.
- Steps were run on Windows 11 in Git Bash only. macOS and Linux are covered
  by CI for the suites, not for the real cases.
