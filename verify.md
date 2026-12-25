# Verify

How anyone changing Zing, person or model, proves the change works before
saying "done". You start with a branch. You finish with output you can paste
into the pull request. Reviewers hold you to [REVIEW.md](REVIEW.md).

The steps in sections 1 and 2 were run on Windows 11 at commit `a2861a02` on
2026-12-24, and the results quoted are from that run. "Cached video survives a
re-study" was rerun later that day with the per-run folders it now describes,
and passes. Section 3 lists what failed and what was not run. If a step stops working, fix this file in the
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

By default Zing keeps a copy of each studied video in the study's own run
folder, `<workspace>/breakdowns/<slug>/gen/<id>/media.*`. `breakdown.json`
names the current one. A second study of the same source, passing or failing,
must leave a playable copy there.

```bash
video() {   # path of the video the current study names
  uv run --frozen python -c "import json,pathlib,sys; r=next(pathlib.Path(sys.argv[1]).glob('breakdowns/*/breakdown.json')); print((r.parent/json.loads(r.read_text(encoding='utf-8'))['meta']['media_path']).as_posix())" "$1" | tr -d '\r'
}
check() { sha256sum "$(video "$1")"; ffprobe -v error -show_entries format=duration -of csv=p=0 "$(video "$1")"; }

ffmpeg -v error -f lavfi -i "testsrc2=size=540x960:rate=30:duration=12" \
  -f lavfi -i "sine=frequency=440:duration=12" \
  -c:v libx264 -pix_fmt yuv420p -c:a aac -shortest "$T/talk.mp4"

uv run --frozen zing study "$T/talk.mp4" --workspace "$T/ws" --local-models-only
check "$T/ws"        # note the hash

uv run --frozen zing study "$T/talk.mp4" --workspace "$T/ws" --local-models-only
check "$T/ws"        # pass: same hash and 12.000000, in a new gen/<id>
```

Then two re-studies that must fail. Each has to exit 1 and still leave the
same path, the same hash and the same `12.000000`.

```bash
# a) the source goes bad but keeps its name, size and first megabyte
uv run --frozen python -c "import sys; p=sys.argv[1]; b=bytearray(open(p,'rb').read()); b[1<<20:]=bytes(len(b)-(1<<20)); open(p,'wb').write(b)" "$T/talk.mp4"
uv run --frozen zing study "$T/talk.mp4" --workspace "$T/ws" --local-models-only; echo "exit $?"
check "$T/ws"

# b) a link studied from a kept copy, then the kept copy is emptied
ffmpeg -v error -f lavfi -i "testsrc2=size=540x960:rate=30:duration=12" \
  -f lavfi -i "sine=frequency=440:duration=12" \
  -c:v libx264 -pix_fmt yuv420p -c:a aac -shortest "$T/kept.mp4"
U=https://video.example.invalid/watch/cache-check     # never resolves, so nothing is fetched
uv run --frozen zing study "$U" --kept-media "$T/kept.mp4" --workspace "$T/ws2" --local-models-only
check "$T/ws2"
: > "$T/kept.mp4"
uv run --frozen zing study "$U" --kept-media "$T/kept.mp4" --workspace "$T/ws2" --local-models-only; echo "exit $?"
check "$T/ws2"
```

The error in b) gives both reasons: the download failed, and the kept copy
could not be used.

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

Answering the plan and copy prompts and running again renders the clips. That
half is unverified, see below.

## 3. Known failing or unverified

Checked at `a2861a02` on 2026-12-24. Do not hide these, and do not count them
as passes. Remove an entry only when the step above passes.

### Failing: a second study can still end up mixed with the first

Not from the steps above. A reviewer reproduced each at `e901a2a1` by letting a
second study finish at one exact moment, or by reusing older files. The author
reran them with the same result.

- `zing match --resume` on a job started by a Zing from before run folders can
  report new shots with the earlier text boxes.
- `zing inspect timeline` can draw the new transcript over the earlier video, and a
  playbook measured twice at once keeps one study's record with the other's
  text boxes.
- An explain card, a Uoink note or a project recommendation can point at the
  newer study for one part and the earlier one for another.
- A study that was given up on in one MCP server and restarted in another can
  finish late and replace the newer one.
- A judgment is carried to a changed video, and profiles use it as if it were
  about that video.

### Failing: a video cut short can pass when it is re-encoded

Also from review. The play check runs on the re-encoded copy, which ends
cleanly where the damage began. A four-second MPEG-4 clip cut to half its bytes
is accepted as a 1.5-second video.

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

### Failing: cuts that start late and end on a stray word

From "A long source, to the last word", two of three cuts. Clip 1 was asked to start on "I really love the spacewalk training" and starts
on "love". Clip 3 was asked to start on "Some of us" and starts on "of us".
Both end with the first word of the next sentence, given no length. Clip 3 was
also asked to end at 3711.09 and was cut to 3717.83, one sentence later.
Whether the stray word shows in the burned captions is not known until a
render.

### Unverified: everything that renders

Not run. The test machine was holding renders for another program all
session. Two queued renders each waited two hours and were stopped without
starting. The hold read:

```text
Hold renders, transcription and local models. Everything else can run.
```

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
