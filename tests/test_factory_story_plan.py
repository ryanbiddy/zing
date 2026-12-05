"""Story plan validation and spoken-fact checks, without media or browser work."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from myzing.factory import plan, visuals


def story(**changes):
    return {"kind": "story", "claim": "Acme reached a valuation",
            "facts": [{"text": "Acme reached a $2.75 billion valuation", "at": 6.2},
                      {"text": "Acme hired 20 people", "at": 7.4}],
            "photo": "person", "logo": "company", **changes}


def answer(graphic=None):
    return {"hook": "Acme reached a valuation", "hook_until": 3,
            "shots": [{"from": 0, "layout": "solo"},
                      {"from": 6, "layout": "graphic", "graphic": graphic if graphic is not None else story()},
                      {"from": 10, "layout": "solo"}],
            "visual_requests": [{"id": "person", "kind": "photo", "entity": "Acme", "query": "Acme building"},
                                {"id": "company", "kind": "logo", "entity": "Acme", "query": "Acme logo"}]}


def words(text):
    return [{"w": word, "os": i * .5, "oe": i * .5 + .4} for i, word in enumerate(text.split())]


def test_story_is_a_graphic_and_normalizes_both_visual_ids():
    raw = answer(story(photo="person / portrait", logo="company logo"))
    raw["visual_requests"][0]["id"] = "person / portrait"
    raw["visual_requests"][1]["id"] = "company logo"
    checked = plan.check(raw, 12)
    assert "story" in plan.GRAPHICS
    assert checked["shots"][1]["graphic"]["photo"] == "person-portrait"
    assert checked["shots"][1]["graphic"]["logo"] == "company-logo"
    assert plan.check(copy.deepcopy(checked), 12) == checked


@pytest.mark.parametrize("graphic", [[story()], "story"])
def test_story_graphic_must_be_an_object(graphic):
    with pytest.raises(ValueError, match="graphic.*at 6.*object"):
        plan.check(answer(graphic), 12)


@pytest.mark.parametrize("layout,graphic", [("solo", {"kind": "story"}), ("split", "story"), ("solo", None)])
def test_graphic_requires_graphic_layout(layout, graphic):
    raw = answer()
    raw["shots"][1].update(layout=layout, graphic=graphic)
    with pytest.raises(ValueError, match="graphic.*at 6.*graphic layout"):
        plan.check(raw, 12)


@pytest.mark.parametrize("until", [True, "3", float("nan"), float("inf"), -float("inf")])
def test_hook_until_must_be_finite_even_without_a_hook(until):
    with pytest.raises(ValueError, match="hook_until.*finite"):
        plan.check({"hook": "", "hook_until": until, "shots": [{"from": 0, "layout": "solo"}]})


@pytest.mark.parametrize("field, value, message", [
    ("claim", "one two three four five six seven eight nine ten eleven", "claim.*1 to 10 words"),
    ("claim", "", "claim.*1 to 10 words"),
    ("claim", 12, "claim.*1 to 10 words"),
    ("claim", "Two\nlines", "claim.*one line"),
    ("facts", [], "facts must contain 1 to 3 lines"),
    ("facts", None, "facts must contain 1 to 3 lines"),
    ("facts", [{"text": "Fact", "at": 6.2}] * 4, "facts must contain 1 to 3 lines"),
    ("facts", ["Fact"], "fact 1 must have text and at"),
    ("facts", [{"text": " ", "at": 6.2}], "fact 1 text.*1 to 14 words"),
    ("facts", [{"text": "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen",
                "at": 6.2}], "fact 1 text.*1 to 14 words"),
])
def test_story_rejects_bad_copy_and_fact_counts(field, value, message):
    with pytest.raises(ValueError, match=message):
        plan.check(answer(story(**{field: value})), 12)


@pytest.mark.parametrize("at", [None, True, "6.2", float("nan"), float("inf"), -1, 5.99, 10, 11])
def test_story_fact_time_must_be_finite_and_inside_its_shot(at):
    with pytest.raises(ValueError, match="fact 1 at must be a finite time inside the shot"):
        plan.check(answer(story(facts=[{"text": "Acme hired 20 people", "at": at}])), 12)


def test_story_fact_at_shot_start_and_copy_limits_are_inclusive():
    graphic = story(claim="one two three four five six seven eight nine ten",
                    facts=[{"text": "one two three four five six seven eight nine ten eleven twelve thirteen fourteen",
                            "at": 6}])
    assert plan.check(answer(graphic), 12)["shots"][1]["graphic"] == graphic


def test_story_fact_time_uses_chronological_shot_boundary():
    raw = answer(story(facts=[{"text": "Acme hired 20 people", "at": 10}]))
    raw["shots"].reverse()
    with pytest.raises(ValueError, match="inside the shot"):
        plan.check(raw, 12)


@pytest.mark.parametrize("at, last_word", [(8, 8), (12, None)])
def test_final_story_fact_cannot_run_beyond_audio_or_six_second_hold(at, last_word):
    raw = answer(story(facts=[{"text": "Acme hired 20 people", "at": at}]))
    raw["shots"].pop()
    with pytest.raises(ValueError, match="inside the shot"):
        plan.check(raw, last_word)


@pytest.mark.parametrize("field, value, message", [
    ("photo", "missing", "photo must reference an existing visual request id"),
    ("logo", "missing", "logo must reference an existing visual request id"),
    ("photo", [], "photo must reference an existing visual request id"),
    ("photo", "company", "photo must reference a photo visual request"),
    ("logo", "person", "logo must reference a logo visual request"),
])
def test_story_checks_visual_ids_and_request_kinds(field, value, message):
    with pytest.raises(ValueError, match=message):
        plan.check(answer(story(**{field: value})), 12)


@pytest.mark.parametrize("remove", [("photo",), ("logo",), ("photo", "logo")])
def test_story_allows_missing_photo_or_logo(remove):
    graphic = story()
    for field in remove:
        graphic.pop(field)
    assert plan.check(answer(graphic), 12)["shots"][1]["graphic"] == graphic


@pytest.mark.parametrize("start, headline", [(1.9, 0), (2.5, 3), (5, 5.5)])
def test_story_starts_after_hook_and_first_two_seconds(start, headline):
    raw = answer(story(facts=[{"text": "Acme hired 20 people", "at": start + .2}]))
    raw["shots"][1]["from"] = start
    raw["hook_until"] = headline
    with pytest.raises(ValueError, match="at least 2 seconds and after the headline"):
        plan.check(raw, 12)


def test_story_limit_is_two_per_clip():
    raw = answer()
    for start in (12, 18):
        raw["shots"].append({"from": start, "layout": "graphic", "graphic": story(
            facts=[{"text": "Acme hired 20 people", "at": start + .2}])})
    with pytest.raises(ValueError, match="at most 2 story cards"):
        plan.check(raw, 23)


@pytest.mark.parametrize("source", ["claude", "cache"])
def test_rejected_plan_explains_pending_task_and_accepts_correction(tmp_path, monkeypatch, capsys, source):
    from myzing import mcp_server
    from myzing.factory import command, pipeline
    from myzing.factory.judge import Judge

    cfg = {**pipeline.SETTINGS, "pack": "story"}
    moment = {"start": 0, "end": 12, "hook": "Acme"}
    clip = tmp_path / "clip01"
    pipeline._write(tmp_path / "factory.json", cfg)
    pipeline._write(tmp_path / "source.json", {"media": "episode.mp4"})
    pipeline._write(tmp_path / "moments.json", {"moments": [moment]})
    pipeline._write(clip / "cams.json", {"frames": 360})
    pipeline._write(clip / "post.json", {})
    pipeline._write(clip / "words.json", {"duration": 12, "words": [{"w": "Acme", "os": 0, "oe": 12}]})
    monkeypatch.setattr(pipeline, "_moments", lambda *args, **kwargs: [moment])
    monkeypatch.setattr(pipeline.review, "build", lambda *args: None)
    bad = answer(story(photo="unknown"))
    if source == "cache":
        Judge(tmp_path).save("clip01-plan", bad)
        monkeypatch.setattr(Judge, "_claude", lambda *args: pytest.fail("called Claude after rejecting the cache"))
    else:
        monkeypatch.setattr(Judge, "_claude", lambda *args: json.dumps(bad))

    assert command.run(["run", str(tmp_path), "--judge", "claude"]) == 0
    output = capsys.readouterr()
    result = json.loads(output.out)
    task, = result["pending"]
    assert result["state"] == "waiting" and task["task"] == "clip01-plan"
    reason = task["reason"]
    assert "photo must reference an existing visual request id" in reason
    assert reason in output.err
    rejected = Path(task["rejected_answer_path"])
    assert json.loads(json.loads(rejected.read_text(encoding="utf-8"))["answer"]) == bad
    assert mcp_server.h_factory_status(str(tmp_path))["pending"] == [task]
    assert reason in mcp_server.h_factory_prompt(str(tmp_path), task["task"])["prompt"]
    # A different invalid correction replaces the reason; a good answer clears it.
    invalid = mcp_server.h_factory_answer(str(tmp_path), task["task"], answer(story(facts=[])))
    assert not invalid["ok"]
    assert "1 to 3 lines" in pipeline.status(tmp_path)["pending"][0]["reason"]
    assert mcp_server.h_factory_answer(str(tmp_path), task["task"], answer())["ok"]
    assert pipeline.status(tmp_path)["pending"] == [] and not rejected.exists()


def test_story_claim_and_facts_check_spoken_numbers_and_words():
    spoken = words("Acme reached a $2.75 billion valuation and hired twenty people.")
    assert plan.fact_check(story(), spoken) == []
    assert "3" in plan.fact_check(story(claim="Acme reached $3 billion"), spoken)
    assert "bought" in plan.fact_check(story(facts=[{"text": "Acme bought 20 people", "at": 6.2}]), spoken)
    assert "rival" in plan.fact_check(story(claim="Acme bought a rival"), spoken, {"name": "Acme bought a rival"})


def test_story_grounds_verbatim_alphanumeric_tokens():
    spoken = words("Acme grew 10x in the 1990s and won 1st place.")
    graphic = {"kind": "story", "claim": "Acme grew 10x in the 1990s",
               "facts": [{"text": "Acme won 1st place", "at": 6.2}]}
    assert plan.fact_check(graphic, spoken) == []


@pytest.mark.parametrize("token", ["10x", "1990s", "1st", "4K", "Q4", "$2.75B"])
def test_story_requires_the_whole_alphanumeric_token(token):
    graphic = {"kind": "story", "claim": token, "facts": []}
    assert plan.fact_check(graphic, words(token + ".")) == []
    assert plan.fact_check(graphic, words("10 x 1990 s 1 st 4 K Q $2.75 B"))


@pytest.mark.parametrize("contents", ["{", "{}", "[]", "null", '{"reason": 42}'])
def test_pending_ignores_invalid_rejection_and_answer_replaces_it(tmp_path, contents):
    from myzing.factory import pipeline
    from myzing.factory.judge import Judge

    pending = tmp_path / "pending"
    pending.mkdir()
    (pending / "clip01-plan.md").write_text("Make a plan.", encoding="utf-8")
    path = pending / "clip01-plan.rejected.json"
    path.write_text(contents, encoding="utf-8")
    item, = Judge(tmp_path).pending()
    assert "reason" not in item and "rejected_answer_path" not in item
    with pytest.raises(pipeline.FactoryError, match="rejected"):
        pipeline.answer(tmp_path, "clip01-plan", "no JSON")
    item, = Judge(tmp_path).pending()
    assert item["reason"] == "the answer has no JSON object"
    assert json.loads(path.read_text(encoding="utf-8"))["answer"] == "no JSON"


@pytest.mark.parametrize("location", ["symlink", "outside"])
def test_pending_reads_only_regular_local_rejections(tmp_path, monkeypatch, location):
    from myzing.factory.judge import Judge

    pending = tmp_path / "pending"
    pending.mkdir()
    (pending / "clip01-plan.md").write_text("Make a plan.", encoding="utf-8")
    rejection = pending / "clip01-plan.rejected.json"
    rejection.write_text('{"reason": "old reason"}', encoding="utf-8")
    # Supply path metadata so both checks run even on Windows without symlink privileges.
    if location == "symlink":
        is_symlink = Path.is_symlink
        monkeypatch.setattr(Path, "is_symlink", lambda p: p == rejection or is_symlink(p))
    else:
        resolve = Path.resolve
        monkeypatch.setattr(Path, "resolve", lambda p: tmp_path / "other.json" if p == rejection else resolve(p))
    item, = Judge(tmp_path).pending()
    assert "reason" not in item and "rejected_answer_path" not in item


@pytest.mark.parametrize("spoken, displayed, accepted", [
    ("$2.75", "$2.75", True),
    ("$2.75", "$275", False),
    ("$275", "$2.75", False),
    ("-2.75", "2.75", False),
    ("2.75", "-2.75", False),
    ("-2.75", "-2.75", True),
    ("-$2.75", "$2.75", False),
    ("$2.75", "-$2.75", False),
    ("-$2.75", "-$2.75", True),
    ("−2.75", "-2.75", True),
    ("+2.75", "2.75", True),
    (".75", "0.75", True),
    ("2,750", "2750", True),
    ("twenty five", "25", True),
])
def test_story_numbers_preserve_decimal_points_and_signs(spoken, displayed, accepted):
    graphic = story(claim="Acme reported a value", facts=[{"text": f"Acme reported {displayed}", "at": 6.2}])
    bad = plan.fact_check(graphic, words(f"Acme reported a value of {spoken}."))
    assert (not bad) is accepted


def test_finalize_drops_an_unspoken_story_claim(tmp_path):
    (tmp_path / "words.json").write_text(json.dumps({"words": words(
        "Acme reached a $2.75 billion valuation and hired twenty people during that year.")}), encoding="utf-8")
    final = plan.finalize(tmp_path, answer(story(claim="Acme bought a rival")), {})
    assert final["shots"][1] == {"from": 6, "layout": "solo"}
    assert any("dropped story" in line and "rival" in line for line in final["fact_check"])


@pytest.mark.parametrize("usable", [set(), {"person"}, {"company"}, {"person", "company"}])
def test_finalize_keeps_story_text_and_only_usable_visual_references(tmp_path, monkeypatch, usable):
    spoken = words("Acme reached a $2.75 billion valuation and hired twenty people during that year.")
    spoken.append({"w": "Yes.", "os": 11.5, "oe": 12})
    (tmp_path / "words.json").write_text(json.dumps({"words": spoken}), encoding="utf-8")
    monkeypatch.setattr(visuals, "story_asset", lambda d, vid, value: vid in usable)
    found = {key: {"path": str(tmp_path / f"{key}.png"), "credit": "Generated placeholder"}
             for key in ("person", "company")}
    final = plan.finalize(tmp_path, answer(), found)
    graphic = final["shots"][1]["graphic"]
    assert graphic["kind"] == "story" and graphic["claim"] == story()["claim"]
    assert graphic["facts"] == story()["facts"]
    assert {graphic[k] for k in ("photo", "logo") if k in graphic} == usable
    assert set(final["visuals"]) == usable


def test_story_prompt_requires_spoken_facts_and_separate_photo_logo_requests():
    text = plan.prompt({"topic": "Company outcome", "hook": "Acme reached a valuation"},
                       {"duration": 12, "words": words("Acme hired twenty people.")})
    assert 'story {"kind":"story"' in text
    assert "No outside facts, even from BRAND or NEWS" in text
    assert 'kinds "photo" and "logo" and an "entity" for each' in text
    assert "at most two story cards" in text
    assert "captions pause during the card" in text
    assert "Never put the name of someone the speaker only mentions on the speaker's shot" in text
