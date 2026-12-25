# Make a concept lesson

A lesson answers one question with a narrated drawing. Start with a plan, check the words, then measure the picture at the end of each spoken line. The finished folder contains a vertical MP4 and a receipt for its sources, voice and music.

```sh
zing lesson new ./bread --topic "Why does bread rise?"
zing lesson prompt
```

Give the prompt to the agent writing the lesson. It can write JSON directly or use a script that imports `myzing.lesson.kit`. Zing reads the two JSON files. You control when an authoring script runs.

## Plan and script

Fill `plan.json` first. Name the question, viewer, what they need to know, the simplest version, one everyday comparison and why the viewer cares. Each ladder rung describes what fails, what fixes it and the name of that fix. Include the wrong fix, the payoff and a source for every fact. Each source entry has `fact` and `source`. The checker checks that this evidence is present. The author checks that the source supports the claim.

```sh
zing lesson check ./bread --plan-only --json
```

Once the plan passes, draw the scenes in `lesson.json`. Both documents use `"version": 1`. A file without `version` reads as version 1. A topic of up to 40 characters stays on screen. The `terms` array names the ladder rungs in order. A beat has an ID, role and spoken lines. Each line can tie drawing operations to words. For example, this line lights up a bubble when the speaker names it.

```json
{"text":"Gas fills the bubble.","ops":[{"at":"bubble","do":"show","el":"bubble"}]}
```

The plain-words check reads what the voice says. A line's `say` keeps the caption's words in order, can spell out numbers, symbols and capitalised names, and can add up to two other words. Sentence length, long words, reading grade (6.5 or lower) and the everyday words all apply to `say` when it is present. The `everyday_words` are two or three whole words of three or more letters. The topic counts as plain everywhere, and a ladder name counts as plain from the line whose term plate names it. A pause after a line or beat is at most 5 seconds and the outro at most 30.

Use the five type sizes and three stroke weights in the kit. A tile that cannot fit its label raises an error. The bundled prompt describes the scene groups, operations and skit format. Skits use fictional characters, a premise, a turn and a final button.

## Check a frame and build

```sh
zing lesson check ./bread --json
zing lesson voice ./bread --provider kokoro
zing lesson tight ./bread --sheet --json
zing lesson render ./bread --sheet
```

Install the factory's browser sidecar once with `zing factory setup`. Rendering uses local Chrome or Edge and FFmpeg. The stage is 1080 × 1920 at 30 fps. Square and landscape outputs need a different layout for the term plates and captions.

The rendered-frame check reports the moment, element, rule and measurement. It measures each line ending, each operation once it has settled (before the next line starts, or before the end card after the last line) and the caption on screen at those moments. It checks edge clearance, the caption band, type size, text spill, collisions, stage fill, centring, the topic and the type and stroke scales. Open `tight-sheet.jpg` to review all line endings and any other moment with a problem. Magenta boxes mark offending elements. Both `render` and `build` require this check to pass. Revisit the source drawing when a line fails.

`build` runs the plan and script checks, generates narration, checks pacing and layout, renders the frames and mixes the sound. It writes `lesson.mp4` and `lesson-receipt.json`. Each command accepts `--json`. A failed CLI check returns a nonzero exit code.

## Recordings and music

- **Kokoro and ElevenLabs** use Zing's configured voice providers. Pass `--provider kokoro` or `--provider elevenlabs` and optionally `--voice` and `--speed`. ElevenLabs sends the spoken text to its service. [Voice setup](STORY.md)
- **Line recordings** use `--provider lines --lines-dir DIR`. Supply one PCM WAV named `<beat-id>-<zero-based-line-index>.wav` for each line. All files need the same sample rate, channel count and bit depth.
- **One take** uses `--take recording.m4a`. Install `myzing[study]` and point `ZING_WHISPER_MODEL` at a local faster-whisper model. Zing aligns the words in order, interpolates missed words and reports the match count. A missing aligner or model stops the command with a setup message.
- **Qwen** uses `--provider qwen`. Install `qwen_tts` in a separate Python environment, set `ZING_QWEN_PYTHON` to its interpreter and `ZING_QWEN_MODEL` to a local Qwen3-TTS CustomVoice model directory. The default speaker is Aiden.
- **Voice credit** appears on the end card and receipt. A supplied take or set of WAV lines keeps the AI voice credit unless you declare the recording human with `--human`. That flag writes `.lesson-human-voice.json`, tied to the exact `narration.wav`. Editing `synthetic` in `timings.json` by hand keeps the AI credit.
- **Term pauses** are measured once timings exist. The next line starts at least 0.9 seconds after a line that names a term, in generated voices and recorded takes alike.
- **Music** uses `--music path/to/track.mp3 --music-credit "Title, artist, licence"`. Use music you have permission to include. A track whose tags or credit name an NC or ND licence is refused unless `--music-permission "who, how, when"` records permission. A track that names no licence needs `--music-rights own`, `licensed`, `permission` or `unknown`. The receipt records the rights and the credit, using the embedded artist and title when available, then the filename. With librosa installed, `voice` and `build` can time generated or supplied lines to a steady beat. Without it, the bed still plays and ducks under speech. A continuous take keeps its recorded timing. For separate `voice` and `render` runs, pass the track to both commands.

## Use a local look

Pass `--look theme.json` to `tight`, `render` and `build`. The default uses signal blue, charge yellow, cream, Anton and Zing Caption. A theme can override individual colours, supply grounds by name, choose local font files relative to the theme, and set the wordmark and end-card line. Font paths stay inside the theme's folder and each font is 10 MB or smaller.

```json
{
  "colors": {"ink": "#162332", "yellow": "#F9D648", "blue": "#2557AD"},
  "grounds": {"paper": "#FFF7DE"},
  "fonts": {"display": "fonts/display.ttf", "body": "fonts/body.ttf"},
  "wordmark": "Night School",
  "end_card": "See you in class."
}
```

The MCP tools are `lesson_new`, `lesson_check`, `lesson_build` and `lesson_status`. Poll status after starting a background build. Through MCP, relative paths start at the lesson folder, `out` stays inside it, and `look`, `lines_dir`, `take` and `music` must already exist as a theme JSON, a folder, a recording and an audio file. The CLI accepts any path. A status left running by a build that has stopped reads as `interrupted`. A completed job reports the video and receipt paths. `zing lesson status DIR --json` reads the same state from another terminal.
