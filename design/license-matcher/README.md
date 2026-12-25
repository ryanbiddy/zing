# License matcher: a design, not signed off

This branch holds work in progress for #622. Nothing in Zing imports it. **Do not merge it.**

- `matcher.py`: version 4, a drop-in for `restricted()` in `src/myzing/rights.py`
- `cases.tsv`: 1,769 texts with the answer a reviewer expects. A few are ambiguous, and three disagree with the policy choices below.
- `titles.tsv`: official Creative Commons titles in 48 languages. ShareAlike rows must pass.

## Where it stands

Four designs were reviewed by Codex and refused. Scores on `cases.tsv`:

| Matcher | Restricted texts missed | Open texts refused | Right on the branch, wrong here |
|---|---:|---:|---:|
| On the #622 branch today | 430 | 62 | |
| Version 4 | 37 | 16 | 28 (22 misses) |
| Version 4 without its permission rule | 24 | 49 | 15 (9 misses) |

Many cases are generated spellings of the same codes, so these are not real-world error rates.

## What is still wrong

1. **The permission rule.** It cuts out wording such as "commercial and non-commercial use" before looking for bans. So `No commercial or non-commercial use allowed.` and `Free for noncommercial use or commercial use with written permission.` pass.
2. **Links next to a bracket or comma** are read as one link: `[photo](https://example.org/art),[terms](https://creativecommons.org/licenses/by-nd/4.0/)`.
3. **A label can still lose:** `License: CC NC for all clips`.
4. **Hyphenated distances:** `Raleigh, NC 4.0-mile loop` is refused.

## Next step

Drop the permission rule, except "no commercial restrictions", which the branch already allows. It then refuses some open grants that say "commercial and non-commercial use", as the branch does today, and recording permission lifts that. A wrong refusal can be seen and fixed. A miss cannot. Then fix 2 to 4 and ask for one review.

## The design

Both review rounds of #622 found license text the matcher misreads. Each fix had been written from the examples in the finding.

**Root cause.** One list of patterns was reading different kinds of text as if they were the same: links, license names, license codes and ordinary credit lines. "NC" is a license term in one and a state or a person's initials in another. Three redesigns were refused. The first improved the spelling and kept the mistake. The second split the kinds, but let several patterns read the same characters, so they contradicted each other and slowed down on long text. The third let nearby words cancel a complete license.

**What it promises.** It recognizes NC and ND licenses by link, by name and by code. It also knows a short list of plain bans, such as "commercial use is prohibited". That list is best effort, because no list reads every sentence.

**Design: four readers, each on its own part of the text.**

1. **Links** are cut out first and read alone. Only Creative Commons, SPDX and RightsStatements.org count, by exact host, folder and whole license identifier, decoded once. No other link is ever read, so `/by/NC-State` means nothing.
2. **Names** come from a table. The rows are the titles Creative Commons publishes in 48 languages. Plain bans have a second table. Wording that allows commercial use, or says a copy was not changed, has a third and is cut out first. That happens one clause at a time, never in a clause that forbids something, never through a license title, and never when it is an offer of a commercial license. A new language or phrase is one row.
3. **Codes** are read word by word, once, with no overlapping patterns. Neighbouring codes form a run. A run with `NC` or `ND` is a license when any of these holds. **What comes after a complete license never cancels it.**
   - `CC` and `BY` are in it
   - its codes are joined, such as `by-nc`, unless it goes on like a name (`by-nd-studios`)
   - it follows a `License:` label or the word "under", starts the text as `BY NC`, or is the whole text
   - a Creative Commons version follows, never a date, a distance or a count
   - it is `BY NC` that does not follow a word, so `Photo by NC` is a credit

   One exception: a loose, unlabelled `CC BY NC` directly before an institution word, as in `CC BY NC State University`, is read as a name.
4. **Rights statements** `NoC-NC` and `InC-NC` count as NonCommercial.

**Tests that ship with it.** A generated table of codes, prefixes, versions and positions. The 144 official titles, where every ShareAlike title must pass. The design reviewer's tables of realistic texts, bylines, places and bans. A speed test that doubles the length of repeated text and checks that a license at the end is still found. Paired cases that add or remove a comma or full stop after a license, where the answer must not change.

**Policy choices.** `CC BY [NC]` and `cc: ND` are refused. `NCSA` alone is a software license and passes. A bare `© ND` is a person or label and passes. "No modifications made" describes a copy and passes; "no modifications allowed" is a ban. If a text names a restricted license anywhere, that counts, even beside an open one.
