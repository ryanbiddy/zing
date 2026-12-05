# Draw one answer

Pick one question a viewer could ask after seeing the news. Start with the simplest true answer they can already picture. Save the name for the moment the viewer understands what it does.

## Write the plan before drawing

Fill `plan.json` with `version: 1` and these fields.

- `question` ends in a question mark. `viewer` says who asked it. `needs_first` says what they need to know. Give the `simplest_version` in one breath.
- Choose one `everyday` comparison from a kitchen, school, shop, sport or street. Write two or three words of three or more letters from it in `everyday_words` as a space-separated string. Say those exact words in the script and draw the comparison.
- Write two to four `ladder` rungs. Each has a `fails`, a `fix` and a `name`. What stops working? What fixes it? Which short name would help the viewer remember the fix?
- Write the `wrong_fix` a viewer might expect, then the `payoff`. In `why_care`, say what the answer changes for this viewer.
- Give each fact you say or draw its own `sources` entry with `fact` and `source`. Include the publisher, date and link when available. Check the source itself. Attribute company claims to the company. Leave out unverified claims and mark anything awaiting human verification with `"check": true`.

Run `zing lesson check DIR --plan-only --json`. Fix every problem before starting the stage.

For a fictional skit, use `kind: "skit"`. Plan the `premise`, what the joke is `riding`, the `turn` and the closing `button`. Cite the real facts in `sources`. Use drawn fictional characters and declare `real_people: "none"`. Leave `terms` empty and set the lesson tag to `FOR FUN`.

## Write the spoken lines

Open with the thing the viewer saw, in 14 words or fewer. Use a `hook` beat, show the simple version, then give each rung a `rung` beat. Show its failure with a tint or cross, draw the fix and name it with a `term` operation. Give that line a gap of at least 0.9 seconds so the plate can land. A recorded take needs the same pause after the term. Cross out the wrong fix when the viewer might try it. Finish on a `payoff` beat that answers the opening question. A skit ends on a `button` beat.

Aim for 150 to 210 words across 16 to 24 lines for a short lesson. Say the topic in the hook and payoff. Keep each sentence to 18 words or fewer and aim for reading grade 6 or below. Teach a hard word before using it: a ladder name counts as plain from the line that names it. Put an unavoidable name in the plan's `plain_ok` list. Use `say` on a line when the voice needs a pronunciation that differs from the caption. Keep the caption's words in order in `say`. Spell out numbers, symbols and capitalised names (`2025` as `twenty twenty-five`, `OpenAI` as `Open A I`) and add at most two other words. The plain-words checks read `say`, so a spelled-out number counts toward the sentence length.

## Draw the comparison

Write `lesson.json` directly or use a local script that imports `myzing.lesson.kit`. Keep `version: 1`, `title`, the on-screen `topic` (40 characters or fewer), `ground`, `terms` in ladder order, `outro` in seconds (30 or fewer), the `stage` SVG fragment and the `beats` array. Give each beat a unique `id`, a `role`, and a list of `lines`. Each line has `text` and drawing `ops`.

Use a top-level scene group such as `Stage.scene("scStreet", 1)`. Call `end()` to close it. Give later scenes an initial opacity of zero. The page centres the whole group between the topic and caption band. Compose one block about 960 by 1230 units. Fill it from the first line and reveal later details inside that space. Hide the old group and fade in the new one when the picture changes.

Use the kit's five type sizes (`SMALL` through `HUGE`) and three line weights (`THIN`, `LINE`, `BOLD`). A tile or card raises an error when its words need more room. Shorten the label or enlarge the tile. Use blue for the working parts, yellow for emphasis and red for failure.

Tie a visible change to a word in each line. For example, `{"at":"cable","do":"show","el":"newCable"}` reveals that element as the voice says “cable.” Anchors also accept seconds from line start, `end` and `after`. Supported operations are show, fade, hide, dim, pulse, shake, draw, undraw, text, tint, set, camera, label, verdict and term. A line can carry several changes.

## Measure and revise

Run `zing lesson check DIR --json`. Fix the script, then run `zing lesson voice DIR` and check again for pacing. Lessons run 40 to 180 seconds, skits 12 to 45. Run `zing lesson tight DIR --sheet --json` to measure the frame at the end of every line. Read each problem's time, element, rule and measurement. Fix the drawing, rerun voice if the words changed, and repeat both checks until clean. Look at the contact sheet before building the MP4.
