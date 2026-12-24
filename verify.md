# Verify

How anyone changing Zing, person or model, proves the change works before
saying "done". You start with a branch. You finish with output you can paste
into the pull request. Reviewers hold you to [REVIEW.md](REVIEW.md).

Every step here was run on Windows 11 at commit `a2861a02` on 2026-12-24.
Results from that run are quoted. If a step stops working, fix this file in
the same pull request.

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

### A long source keeps its whole transcript

Use a talk of an hour or more that you may use, with its subtitle file. The
run quoted here used a 65-minute public-domain NASA podcast episode.

```bash
LONG=/path/to/talk.mp4
SUBS=/path/to/talk.srt
uv run --frozen zing factory new "$T/long" --media "$LONG" --transcript "$SUBS" --offset 323 --moments 0 --offline > "$T/new.json"
ffprobe -v error -show_entries format=duration -of csv=p=0 "$LONG"     # 3901.419000
grep -c -- "-->" "$SUBS"                                               # 1654 cues
tail -n 4 "$SUBS"                                                      # last cue ends 00:57:03,400
uv run --frozen python -c "import json,sys; t=json.load(open(sys.argv[1],encoding='utf-8')); print(len(t), t[-1])" "$T/long/transcript.json"
# 1654 {'s': 3745.4, 'e': 3746.4, 'text': 'SUBSCRIBE TO HOUSTON PODCAST.'}
```

`--offset` is the shift for this file's subtitles (323 seconds). Use your
own, or leave it out. Pass: every cue arrives, and the last segment ends where
the last cue ends plus the offset. Do not judge by share of the running time.
Speech can stop well before the file does. Here the subtitles end 155 seconds
before the video, and that is correct.

This is only the first half of the long-source case. Cutting clips from late
in the episode and checking the burned captions is unverified, see below.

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

### Unverified: everything that renders

Not run. The test machine was holding renders and transcription for another
program all session. The queued run waited two hours and was stopped without
starting. The hold read:

```text
Hold renders, transcription and local models. Everything else can run.
```

A change that touches cutting, captions, rendering, credits or
re-runs is unverified until someone runs these on a real long episode
([docs/FACTORY.md](docs/FACTORY.md), "Quick start") and adds the steps here:

- **Captions to the last word.** Cut one clip from the final minutes of an
  hour-long source and one clip near three minutes long. In each rendered
  file, burned captions run to the last word in `clipNN/words.json`.
- **Captions clear of faces.** Looked at on the contact sheet and in the
  playing clip, in every shape rendered.
- **A re-run keeps finished work.** Hash a finished project, run it again, and
  compare. Cuts, clips, ratings and edits are unchanged.
- **Credits survive.** The rights label, source link and visual credits reach
  each clip's `post.json` and `receipt.json`.
- **Would you post it.** Played at phone size with sound.

### Unverified: other

- `suite-smoke` was not run locally. Its guide says a local run cannot give a
  passing verdict. CI's run on `a2861a02` passed.
- Steps were run on Windows 11 in Git Bash only. macOS and Linux are covered
  by CI for the suites, not for the real cases.
