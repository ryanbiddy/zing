import pytest

from myzing.factory import pipeline, plan, render, scenes
from myzing.factory.tools import FactoryError


def speech():
    return [{"w": "word", "os": i / 2, "oe": (i + 1) / 2} for i in range(40)]


def beat(rid="station", first=5, last=9):
    return {"id": rid, "first_word": first, "last_word": last, "prompt": "A commuter waits at the station."}


def answer(*rows):
    return {"hook": "The station", "shots": [{"from": 0, "layout": "solo"}], "scenes": list(rows)}


def check(*rows):
    return plan.check(answer(*rows), words=speech(), theme=render.theme("reenact"))


def test_requests_use_original_words_and_render_boundaries(tmp_path):
    d = tmp_path / "clip01"
    pipeline._write(d / "words.json", {"words": speech(), "duration": 20})
    pipeline._write(tmp_path / "factory.json", {"pack": "reenact"})
    raw = check(beat())
    raw["fixes"] = [{"heard": "word word", "meant": "wordword"}]
    final = plan.finalize(d, raw, {})
    req, = pipeline._read(d / "scenes/requests.json")
    assert req == final["scenes"][0]
    assert (req["first_word"], req["last_word"], req["from"], req["to"]) == (5, 9, 2.5, 5)
    assert (req["width"], req["height"], req["style"]) == (1080, 1920, render.theme("reenact")["scene_style"])
    plan.finalize(d, answer(), {})
    assert pipeline._read(d / "scenes/requests.json") == []


@pytest.mark.parametrize("fields", [
    {"prompt": "  "}, {"id": "../out"}, {"id": "CON"}, {"last_word": 18}, {"last_word": 6},
    {"first_word": 4}, {"last_word": 41}, {"first_word": True}, {"last_word": 2},
])
def test_invalid_scene_returns_error(fields):
    with pytest.raises(ValueError):
        check({**beat(), **fields})


def test_pacing_uses_speech_and_sentence_boundaries():
    with pytest.raises(ValueError, match="overlap"):
        check(beat(), beat("second", 8, 12))
    with pytest.raises(ValueError, match="unique"):
        check(beat(), beat(first=15, last=20))
    with pytest.raises(ValueError, match="half"):
        check(beat(last=14), beat("second", 18, 27), beat("third", 32, 36))
    contiguous = answer(beat(), beat("second", 10, 15))
    words = speech()
    assert len(scenes.requests(contiguous, words, {"scenes": True})) == 2
    words[9]["w"] = "station."
    with pytest.raises(ValueError, match="1.5 seconds"):
        scenes.requests(contiguous, words, {"scenes": True})
    words = speech()
    words[6]["w"] = "Mr."                              # a full stop inside the first picture is not a sentence gap
    words[15]["w"] = "home."                           # nor is the one that ends the second picture
    assert len(scenes.requests(contiguous, words, {"scenes": True})) == 2


def test_prompt_asks_for_scenes_only_when_allowed():
    words = {"words": speech(), "duration": 20}
    moment = {"hook": "The station", "topic": "trains"}
    on = plan.prompt(moment, words, allow_scenes=True)
    assert '"scenes": [{"id"' in on and '"characters": {' in on and "[SCENES]" not in on and "[5]2.50:word" in on
    off = plan.prompt(moment, words)
    assert "first_word" not in off and "[5]" not in off


def test_character_description_and_pack_gate():
    words = speech()
    raw = answer({**beat(), "characters": ["commuter"]})
    raw["characters"] = {"commuter": "a commuter in a green coat"}
    with pytest.raises(ValueError, match="verbatim"):
        scenes.requests(raw, words, {"scenes": True})
    raw["scenes"][0]["prompt"] += " " + raw["characters"]["commuter"]
    assert scenes.requests(raw, words, {"scenes": True})
    with pytest.raises(ValueError, match="does not allow"):
        scenes.requests(raw, words, render.theme("pop"))


def test_host_answer_validates_the_actual_clip(tmp_path):
    pipeline._write(tmp_path / "factory.json", {"pack": "reenact"})
    pipeline._write(tmp_path / "clip01/words.json", {"words": speech()})
    with pytest.raises(FactoryError, match="2.5 seconds"):
        pipeline.answer(tmp_path, "clip01-plan", answer(beat(first=3)))
    assert not (tmp_path / "answers/clip01-plan.json").exists()


def test_only_enabled_prompts_show_the_scene_contract():
    args = ({"hook": "Arriving"}, {"duration": 20, "words": speech()})
    enabled = plan.prompt(*args, allow_scenes=True)
    assert "[0]0.00:word" in enabled and "first_word" in enabled and "likeness" in enabled
    default = plan.prompt(*args)
    assert "first_word" not in default and "[0]" not in default
