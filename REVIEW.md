# Review bar

For anyone reviewing a Zing pull request, person or model. [verify.md](verify.md)
says how an author proves a change works. This file says what a reviewer has to
see before the change merges.

## Rules for every review

- The reviewer is not the author. For model-written changes, use a different
  model family than the one that wrote it.
- Review the diff and the real output. The author's summary is a claim to check.
- Read the test diff first: `git diff origin/main...HEAD -- tests/`. A changed,
  loosened or deleted assertion needs a reason tied to the required behavior.
  An assertion bent to fit the change fails the round.
- A claim with no command output or file behind it is unverified. Say so.
- One reproduced failure outweighs any number of approvals.
- Report what you ran, what you saw, and what you could not check.
- This repo is public. Trim home folders and other private paths out of any
  output you paste into a pull request. The tree scanner does not read
  pull request text.

## What failure looks like here

Zing cuts, captions and renders other people's footage on the user's own
machine. All of these are failures, including when every check is green.

| Failure | Looks like | How to see it |
|---|---|---|
| Cached media lost | A study or run that fails or is repeated deletes or replaces a video that was playable before | [verify.md](verify.md), "Cached video survives a re-study": hash `media.*` before and after |
| Captions cut off | Captions stop before the speaker does, or a late part of a long source has none | [verify.md](verify.md), "A long source keeps its whole transcript", then the burned captions against `clipNN/words.json` to the last word |
| Captions over faces | Text covers a mouth or eyes, sits under platform buttons, or jumps between cuts | Open each shape's contact sheet and the clip itself |
| A render nobody would post | Checks pass but the clip is dull, misframed, gray, unreadable on a phone, or the hook is not what the speaker said | Play the exported file at phone size with sound |
| Rights or credit dropped | Something the project was given, or added itself, is missing from what ships with the clip | Factory: the rights label in `factory.json` equals `rights` in each `clipNN/post.json`. When `source.json` has a `url`, it is in `first_comment`. Every picture, logo or generated scene on screen has a `receipt.json` item with its source. A render with story cards or generated scenes also writes its own `.receipt.json` and `.post.json` beside the video. They say the same, and a generated scene keeps its disclosure line in the copy. Story and lesson builds: the AI voice credit in [docs/STORY.md](docs/STORY.md) and [docs/LESSON.md](docs/LESSON.md). |
| Meaning changed | A cut or hook makes the speaker say something they did not | `clipNN/context.json`: read `flags`, and also `skipped` and `error`. An empty `flags` list next to either of those is a check that did not run, so it is unverified. Then read the words around each cut yourself. |
| Half a run reported as done | A run ends `done` while some clips failed | `zing factory status <project>`: read `failed` and count the clips that have renders |
| Work replaced | A re-run overwrites an edit, a rating or a finished clip the user did not ask to change | Hash the project before and after the re-run |
| Private data in the tree | A machine path, token or unlicensed media file is committed | `python -m tools.eval.public_tree` |

A check that would not have caught the failure it was written for does not
count. Break the behavior on purpose once and watch the check fail.

## Risk tiers

A pull request takes the highest tier of anything it touches.

| Tier | What it covers | Needed before merge |
|---|---|---|
| Docs | Markdown and comments that change no behavior | Required CI checks green. Every command the doc adds was run by the author, with the output in the pull request. Reviewer runs a sample of them. |
| Dependency bump | Version-only changes, wherever the file lives: `uv.lock`, version pins, the Node sidecars' `package.json` and lockfiles, workflow action pins | Required checks, `suite-smoke` and CodeQL green on the head commit. Upstream release notes read for breaking changes. If the package touches media, speech, captions, download or MCP, the matching case in [verify.md](verify.md) run locally. Where verify.md lists that case as unverified, the pull request says so. |
| Code | Any other change under `src/`, `tools/`, `tests/`, `packaging/` or the workflows | Everything above, plus the full local suite and the FFmpeg gate. Every [verify.md](verify.md) case the change can reach, run on the head commit. A bug fix shows the failure on the base and the pass on the head, with a regression test. Visual changes are judged on the real render. |
| Release | Version bump, tag, upload, store or registry listing | The code tier on the exact release commit, then [docs/RELEASING.md](docs/RELEASING.md). The maintainer starts and approves every publication. No agent publishes. |

The checks branch protection requires are `test` on Ubuntu, Windows and macOS,
`ffmpeg-gates-ubuntu`, `ffmpeg-smoke-windows` and `ffmpeg-smoke-macos`.
`suite-smoke` (listed as `deterministic family gate`), CodeQL and the
clean-install jobs also run on every pull request. Read them with
`gh pr checks <number>`.

## Three rounds, then stop patching

A round is one review that ends in a verdict. Count failed rounds per pull request.

1. Rounds one and two: the author fixes what was found, with a failing test first.
2. After a third failed round the author stops patching and writes two things
   in the pull request: a root-cause assessment (why three attempts missed, in
   terms of the design) and a design for the fix that a reviewer signs off
   before any more code.
3. Hitting the cap never means permission to ship. The change stays unmerged
   until a review passes.

The same finding coming back twice is a sign to stop early and go to step 2.

## Verdict

End every review with one of these, and the evidence for it.

- **Pass**: you ran or opened the thing and it met the bar for its tier.
- **Fail**: at least one finding, each with the command or file that shows it.
- **Not reviewed**: what blocked you. This is not a pass.
