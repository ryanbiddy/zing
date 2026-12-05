"""Optional external Python worker. Load one installed model for the entire script."""

import json
import sys
from pathlib import Path


def main():
    import numpy as np
    import soundfile
    import torch
    from qwen_tts import Qwen3TTSModel

    script, folder, model, speaker = sys.argv[1:]
    engine = Qwen3TTSModel.from_pretrained(model, device_map="cpu", dtype=torch.float32)
    for beat in json.loads(Path(script).read_text(encoding="utf-8"))["beats"]:
        for i, line in enumerate(beat["lines"]):
            samples, rate = engine.generate_custom_voice(
                text=line.get("say", line["text"]),
                language="English",
                speaker=speaker,
                instruct="Warm, conversational, medium pace.",
            )
            clip = samples[0]
            loud = np.flatnonzero(np.abs(clip) > 0.01)
            if loud.size:
                clip = clip[max(0, loud[0] - 600) : loud[-1] + 1800]
            destination = Path(folder) / f"{beat['id']}-{i}.wav"
            if destination.parent.resolve() != Path(folder).resolve():
                raise ValueError("Invalid beat id")
            soundfile.write(destination, clip, rate, subtype="PCM_16")


if __name__ == "__main__":
    main()
