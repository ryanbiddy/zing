"""Director notes should translate into three filmable, distinguishable choices."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from myzing.creative import brainstorm, handoff
from test_creative_focus import REF, choices, peer, spec  # noqa: F401


@pytest.mark.parametrize("move,problem", [
    ("Another actor enters the scene.", "one actor"),
    ("A friend on call reacts with a thumbs-up.", "one actor"),
    ("Slide the phone into view beside your face.", "only phone"),
    ("Lift a physical quote card and point at it.", "printed page"),
    ("Hands drop cards onto the desk.", "printed page"),
    ("Wedge the card under the chair leg.", "printed page"),
    ("Fan out a stack of cards.", "printed page"),
    ("Creator frantically shuffles papers and clicks a mouse.", "printed page"),
    ("Sort a pile of loose sheets on the desk.", "printed page"),
    ("Drop pen then catch it.", "pen"),
    ("Tap a pencil against the table.", "pen"),
    ("Slide the mouse across the desk.", "mouse"),
    ("Hold a sketchbook up to the camera.", "printed page"),
    ("Reveal a printed search result beside your face.", "printed page"),
    ("Open the notebook and turn to yesterday.", "notebook"),
    ("Grab a pen and underline the quote.", "pen"),
    ("Join the two pages with a paperclip.", "paper clip"),
    ("Tap the laptop twice with one finger.", "laptop"),
    ("Shake the bell to restart the timer.", "bell"),
    ("Open the mug to reveal the surprise.", "ordinary open cup"),
    ("Drop the empty mug in surprise.", "Mime the accident"),
    ("Cup slips from hand onto desk.", "Mime the accident"),
    ("The ceramic mug slides out of my hand.", "Mime the accident"),
    ("Throw your phone across the room.", "Mime the accident"),
    ("Grab the coaster before the first sip.", "coaster"),
    ("Press fingers into soft clay to form a small book shape.", "clay"),
    ("Wipe the desk with a napkin.", "napkin"),
])
def test_catch_specific_conflicts_in_the_action_before_a_shoot(peer, move, problem):
    card, _ = handoff.selected(REF, 7.2, 10)
    req = spec(card)
    req["format"] = "presenter"
    result = choices()
    result["wildcard"]["beats"][0]["action"] = move
    with pytest.raises(ValueError, match=problem):
        brainstorm._boards(req, [card["film"]], result, card=card)


@pytest.mark.parametrize("field,move,problem", [
    ("action", "Knock the mug, spilling coffee onto the laptop keyboard.", "dry"),
    ("action", "Pour water over the laptop.", "dry"),
    ("exit", "Spill the tea on the keyboard.", "dry"),
    ("exit", "Wipe the keys with a napkin from a sleeve.", "napkin"),
    ("action", "Slide aside, revealing the laptop on the tripod.", "tripod"),
    ("action", "Knocks over the entire stack of props (the laptop and mug).", "upright"),
    ("exit", "Knock the laptop off the desk.", "upright"),
    ("action", "Push the mug off the table with one finger.", "upright"),
    ("exit", "Slams laptop lid shut.", "gently"),
    ("action", "Creator slams the laptop closed.", "gently"),
    ("action", "Actor slaps laptop trackpad hard.", "gently"),
    ("exit", "Pound on the keyboard with both fists.", "gently"),
    ("action", "Actor slams palms down on keyboard.", "gently"),
    ("action", "Actor slams mug back upright with finality.", "gently"),
    ("exit", "Slam both open hands onto the trackpad.", "gently"),
    ("exit", "Slamming an empty coffee cup down onto the desk.", "gently"),
    ("action", "Actor slaps hand to forehead.", "gently"),
    ("action", "Actor freezes mid-air as if the mug is a weapon.", "on the floor"),
])
def test_staging_and_transitions_must_work_with_the_filming_kit(peer, field, move, problem):
    card, _ = handoff.selected(REF, 7.2, 8.5)
    req = dict(spec(card), resources="One creator, laptop, coffee mug and a phone on a tripod")
    story = choices()["wildcard"]
    story["beats"][1][field] = move
    with pytest.raises(ValueError, match=problem):
        brainstorm._check_kit(req, story)
    story["beats"][1][field] = "Tap a key on the laptop. Clap your hands to make the impact sound."
    brainstorm._check_kit(req, story)
    story["beats"][1][field] = "Press a palm to your forehead. Freeze with one hand in mid-air."
    brainstorm._check_kit(req, story)


def test_search_launch_keeps_a_tripod_and_laptop_in_place_and_uses_available_notes(peer):
    card, _ = handoff.selected(REF, 7.2, 8.5)
    req = dict(spec(card), format="launch", topic="Zing searches my library for a callback",
               resources="One creator, a phone on a tripod, laptop, screen recording")
    assert brainstorm._sequence(req, "wildcard", False) == brainstorm._HAND_MATCH
    assert "only surfaces" in brainstorm.prompt(req, [{"focus":card}], angle="observation")
    req["resources"] += ", sticky notes"
    assert brainstorm._sequence(req, "wildcard", False) == brainstorm.SEQUENCES["launch"]["wildcard"]
    story = {"treatment":"Find a quote.", "final_picture":"The quote is visible.",
             "beats":[{"pose":"desk", "action":"Crumple the printed transcript.", "sound":"Paper rustle."}]}
    with pytest.raises(ValueError, match="printed page"):
        brainstorm._check_kit(req, story)
    story["beats"][0]["action"] = "Crumple a sticky note."
    brainstorm._check_kit(req, story)


def test_model_field_labels_dont_appear_in_a_performers_exit_or_sound():
    story = choices()["reversal"]
    story["beats"][0].update(exit="4.0, pose: hands freeze mid-air.", sound="soft_key_click")
    story["beats"][1].update(exit="3, 2, 1. Let go.", sound="Tap once. Then twice.")
    staged = brainstorm._stage(story)["beats"]
    assert staged[0]["exit"] == "hands freeze mid-air."
    assert staged[0]["sound"] == "soft key click"
    assert staged[1]["exit"] == "3, 2, 1. Let go."
    assert staged[1]["sound"] == "Tap once. Then twice."


def test_local_cut_cue_replaces_json_delimiters_only():
    story = choices()["reversal"]
    story["beats"][0].update(exit="},", line="},")
    story["beats"][1].update(exit='  ] } ,  ')
    story["beats"][2].update(exit="Cut on the closing brace }.")
    story["beats"][3].update(exit="指を止める。")
    beats = brainstorm._stage(story)["beats"]
    assert [beat["exit"] for beat in beats] == [
        "Cut after the movement.", "Cut after the movement.",
        "Cut on the closing brace }.", "指を止める。",
    ]
    assert beats[0]["line"] == "},"


def test_last_beat_keeps_the_move_instead_of_cueing_a_nonexistent_fifth_beat():
    story = choices()["wildcard"]
    story["beats"][-1]["exit"] = "Beat 4 to 5, freeze in final pose"
    assert brainstorm._stage(story)["beats"][-1]["exit"] == "freeze in final pose"


def test_digital_search_cards_do_not_require_paper_and_supplied_cards_work(peer):
    card, _ = handoff.selected(REF, 7.2, 8.5)
    req = dict(spec(card), resources="One creator, laptop, a mug and a phone on a tripod")
    story = choices()["wildcard"]
    story["beats"][1]["action"] = "Hold on a matching card with its timestamp visible."
    brainstorm._check_kit(req, story)
    story["beats"][1]["action"] = "Drop the cards on the desk."
    req["resources"] += ", a deck of cards"
    brainstorm._check_kit(req, story)


def test_distinguish_desk_props_from_interface_controls_and_mimed_actions(peer):
    card, _ = handoff.selected(REF, 7.2, 8.5)
    req = dict(spec(card), resources="One creator, a laptop, a mug and a phone on a tripod")
    story = choices()["wildcard"]
    shot = story["beats"][1]
    for action in ("Mime shuffling papers.", "Hold an imaginary pen.",
                   "Drag the mouse pointer to the pen tool and click.",
                   "Drop the card onto the timeline.", "Choose the track marker in the editor."):
        shot.update(action=action, sound="A soft click.")
        brainstorm._check_kit(req, story)
    shot.update(action="Hold both hands still.", sound="Rustle of paper, loud clicking.")
    with pytest.raises(ValueError, match="printed page"):
        brainstorm._check_kit(req, story)
    shot["sound"] = "Mimic the rustle of paper with your mouth."
    brainstorm._check_kit(req, story)
    req["resources"] += ", a pencil, papers and a mouse"
    shot.update(action="Drop the pen, shuffle papers, then move the mouse.",sound="Rustle of paper.")
    brainstorm._check_kit(req, story)


def test_film_with_one_phone_and_show_a_second_one_when_supplied(peer):
    card, _ = handoff.selected(REF, 7.2, 10)
    req = spec(card)
    result = choices()
    row = result["observation"]["beats"][0]
    row["action"] = "Look at the phone lens and tap the handle."
    assert brainstorm._boards(req, [card["film"]], result, card=card)
    row["action"] = "Hold up the phone beside your face."
    req["resources"] = "Me with two phones and a mug"
    assert brainstorm._boards(req, [card["film"]], result, card=card)
    row["action"] = "Tap the handle once and lean toward the mug."
    assert brainstorm._boards(req, [card["film"]], result, card=card)[0]["shots"][0]["title"] == "Tap the handle once"


@pytest.mark.parametrize("topic,control,proof", [
    ("Zing searches my library for callbacks", "Moments", "timestamp"),
    ("Show how Uoink finds the exact line in a lecture", "Find a line", "time range"),
])
def test_own_search_demos_use_real_controls_in_the_local_model_and_assistant_brief(peer, topic, control, proof):
    card, _ = handoff.selected(REF, 7.2, 8.5)
    req = dict(spec(card), format="launch", topic=topic, resources="One presenter and a laptop")
    demo = brainstorm._search_demo(req)
    assert control in demo[0] and proof in demo[1]
    for key in brainstorm.ANGLES:
        roles, cameras = brainstorm._sequence(req, key, False), brainstorm._cameras(req, key)
        schema = brainstorm._schema(1, focused=True, sequence=roles, cameras=cameras, demo=demo)
        role = roles[cameras.index("screen")]
        step = schema["properties"]["beats"]["properties"][role]["properties"]
        # The supplied insert is added after inference. Otherwise small models
        # echo its forced text into the actor's next two movements.
        assert "action" not in step
        assert step["seconds"]["minimum"] >= 5
        instructions = brainstorm.prompt(req, [{"focus":card}], angle=key)
        assert "screen recording" in instructions and demo[1] not in instructions
        assert "one search of an existing save" in instructions
        story = choices()[key]
        story["beats"] = dict(zip(roles, story["beats"]))
        del story["beats"][role]["action"]
        story["beats"][role].update(heading="Hold the smile",exit="Hold smile, eyes up.")
        staged = brainstorm._stage(story, roles, cameras=cameras, demo=demo)
        shot = staged["beats"][cameras.index("screen")]
        insert = shot["action"]
        assert "smile" not in shot["heading"] + shot["exit"]
        assert ("Cut back" in insert) == (key == "reversal")
        assert ("last keystroke" if key == "reversal" else "read") in shot["exit"]
        assert control in insert and proof in insert
        assert (insert.index(proof) < insert.index(control)) == (key == "reversal")
        assert sum(control in b["action"] for b in staged["beats"]) == 1
    assert control in brainstorm.prompt(req, [{"focus":card}])
    assert not brainstorm._search_demo({**req, "format":"sketch"})
    assert not brainstorm._search_demo({**req, "topic":"Find the exact line in my podcast app"})
    assert not brainstorm._search_demo({**req, "topic":"Schedule a clip in Zing"})


def test_recording_instructions_cannot_replace_actor_movements_in_a_generated_demo():
    roles = brainstorm.SEQUENCES["launch"]["reversal"]
    cameras = brainstorm.CAMERAS["launch"]["reversal"]
    story = choices()["reversal"]
    story["beats"] = dict(zip(roles, story["beats"]))
    story["beats"][roles[0]]["action"] = dict(on_screen_input="Click a search result.",
                                              visible_result="Hold on a matching card with its timestamp visible.")
    story["beats"][roles[2]]["action"] = "Hold on a matching card with its timestamp visible."
    story["beats"][roles[3]]["action"] = "HOLD ON A MATCHING CARD WITH ITS TIMESTAMP VISIBLE!"
    with pytest.raises(ValueError, match="movement"):
        brainstorm._stage(story, roles, cameras=cameras)


def test_match_cut_does_not_disallow_an_intentional_repeated_gesture_in_a_sketch():
    roles = brainstorm.SEQUENCES["sketch"]["observation"]
    story = choices()["observation"]
    story["beats"][-1]["action"] = story["beats"][0]["action"]
    story["beats"] = dict(zip(roles, story["beats"]))
    assert brainstorm._stage(story, roles)["beats"][0]["action"]


def test_presenter_can_close_on_the_same_hand_shape_after_the_recording():
    roles = brainstorm.SEQUENCES["presenter"]["wildcard"]
    cameras = brainstorm.CAMERAS["presenter"]["wildcard"]
    story = choices()["wildcard"]
    story["beats"][0]["action"] = story["beats"][-1]["action"] = "Open one hand with fingers spread."
    story["beats"][2]["action"] = {"on_screen_input":"Select the example.",
                                   "visible_result":"Reveal the full passage."}
    story["beats"] = dict(zip(roles, story["beats"]))
    staged = brainstorm._stage(story, roles, cameras=cameras)["beats"]
    assert staged[0]["action"] == staged[-1]["action"]


def test_visual_gag_keeps_electronics_still(peer):
    card, _ = handoff.selected(REF, 7.2, 8.5)
    req = dict(spec(card), resources="Laptop, mug and one person")
    prompt = brainstorm.prompt(req, [{"focus":card}], angle="wildcard")
    assert "Move only the actor" in prompt and "empty cup" in prompt
    assert "move one available object" not in prompt.lower()


def test_sketch_without_electronics_does_not_rely_on_spilling_a_drink(peer):
    card, _ = handoff.selected(REF, 7.2, 8.5)
    req = dict(spec(card), resources="A mug, notebook and pen")
    prompt = brainstorm.prompt(req, [{"focus":card}], angle="reversal")
    assert "empty cup" in prompt and "electronics" not in prompt
    assert "Move only the actor" not in prompt
    idea = choices()["observation"]
    idea["beats"][0]["action"] = "Slip the pen into the handle of the mug."
    brainstorm._check_kit(req, idea)


def test_model_picker_checks_the_selected_frames_not_the_entire_film(monkeypatch):
    monkeypatch.setenv("ZING_CREATIVE_PROJECTOR", "projector.gguf")
    monkeypatch.delenv("ZING_CREATIVE_TEXT_LLAMA", raising=False)
    monkeypatch.delenv("ZING_CREATIVE_LLAMA", raising=False)
    monkeypatch.setattr(brainstorm.vision, "_local_file", lambda _, key: "local.gguf")
    monkeypatch.setattr(brainstorm.shutil, "which", lambda cmd: "test.exe" if cmd == "llama-completion" else None)
    assert brainstorm.available({"frames":[0, 2, 5]}, {"frame":None})
    assert not brainstorm.available({"frames":[0, 2, 5]}, {"frame":0})


def test_silent_objects_can_represent_the_source_cast_but_sound_must_be_recordable(peer):
    card, _ = handoff.selected(REF, 7.2, 10)
    req = dict(spec(card), format="launch", resources="One person and sticky notes")
    idea = {"treatment":"Three voices become one using three sticky notes.",
            "final_picture":"A stack of notes on the desk.",
            "beats":[{"pose":"insert", "action":"Stack the sticky notes.", "sound":"One paper tap."}]}
    brainstorm._check_kit(req, idea)
    idea["beats"][0]["sound"] = "Three voices interrupt each other."
    with pytest.raises(ValueError, match="one actor"):
        brainstorm._check_kit(req, idea)
    example = dict(card, adapt="Ask three people to say the same thing.")
    prompt = brainstorm.prompt(req, [{"focus": example}], angle="wildcard")
    assert "Ask three people" not in prompt and "Only one person performs" in prompt
    assert example["adapt"].startswith("Ask three people")


@pytest.mark.parametrize("field", ["action", "line"])
def test_source_quote_stays_in_evidence_instead_of_the_new_performance(peer, field):
    card, _ = handoff.selected(REF, 7.2, 8.5)
    req = spec(card)
    pitches = choices()
    row = pitches["observation"]["beats"][2]
    row[field] = "Lean over. WHO ordered that bell… again?"
    with pytest.raises(ValueError, match="new words"):
        brainstorm._boards(req, [card["film"]], pitches, card=card)
    row[field] = "Who's asking for another coffee?"
    board = brainstorm._boards(req, [card["film"]], pitches, card=card)[0]
    assert board["focus"]["quote"] == "Who ordered that bell?"
    assert board["shots"][2][field] == row[field]


def test_borrow_the_timing_without_instructing_the_actor_to_copy_audio(peer):
    card, _ = handoff.selected(REF, 7.2, 8.5)
    pitches = choices()
    turn = pitches["observation"]["beats"][2]
    turn["sound"] = "Play the sound effect from source 1."
    with pytest.raises(ValueError, match="fresh sound"):
        brainstorm._boards(spec(card), [card["film"]], pitches, card=card)
    turn["sound"] = "Record a fingernail tapping the cup."
    assert brainstorm._boards(spec(card), [card["film"]], pitches, card=card)


def test_a_pen_tap_is_still_a_prop_when_it_is_only_heard(peer):
    card, _ = handoff.selected(REF, 7.2, 8.5)
    req = spec(card)
    story = choices()["observation"]
    story["beats"][0]["sound"] = "Pen tap on desk."
    with pytest.raises(ValueError, match="pen"):
        brainstorm._check_kit(req, story)
    story["beats"][0]["sound"] = "Imitate the pen tap with your tongue."
    brainstorm._check_kit(req, story)
    story["beats"][0]["sound"] = "Pen tap on desk."
    brainstorm._check_kit(dict(req, resources=req["resources"] + ", pen"), story)


def test_local_model_can_name_distinct_stories_after_their_actions_but_not_repeat_a_script(peer):
    from copy import deepcopy
    card, _ = handoff.selected(REF, 7.2, 8.5)
    pitches = choices()
    roles = brainstorm.SEQUENCES["sketch"]["reversal"]
    original = pitches["observation"]
    for source in (pitches["reversal"], original):
        raw = dict(deepcopy(source), title=original["title"].upper())
        raw["beats"] = dict(zip(roles, raw["beats"]))
        raw["beats"][roles[0]]["heading"] = "Stall for time"
        staged = brainstorm._stage(raw, roles, titles=[original["title"]])
        assert staged["title"] == "Stall for time"
        version = {**pitches, "reversal":staged}
        if source is original:
            with pytest.raises(ValueError, match="different final|repeated|different way"):
                brainstorm._boards(spec(card), [card["film"]], version, card=card)
        else:
            assert brainstorm._boards(spec(card), [card["film"]], version, card=card)


@pytest.mark.parametrize("form", ["sketch", "launch", "presenter"])
def test_local_beat_sequence_drives_the_turn_and_retries_only_the_bad_idea(peer, monkeypatch, tmp_path, form):
    card, _ = handoff.selected(REF, 7.2, 10)
    req = dict(spec(card), format=form)
    source = choices()
    model = tmp_path / "local.gguf"
    model.write_bytes(b"fixture")
    monkeypatch.setattr(brainstorm.shutil, "which", lambda _: "llama-completion")
    seen = []

    def run(cmd, **kwargs):
        prompt = Path(cmd[cmd.index("-f")+1]).read_text("utf8")
        schema = json.loads(Path(cmd[cmd.index("-jf")+1]).read_text("utf8"))
        beats = schema["properties"]["beats"]
        roles = tuple(beats["required"])
        key = next(k for k, seq in brainstorm.SEQUENCES[form].items() if seq == roles)
        assert roles[2] in prompt and "38.4" not in prompt
        story = source[key].copy()
        story.pop("turn")
        story["beats"] = {role: dict(b, heading=f"Action {i}") for i, (role,b) in
                          enumerate(zip(roles, story["beats"]), 1)}
        if key == "observation" and key not in seen:
            assert "Who ordered that bell?" in prompt
            story["beats"][roles[2]]["line"] = "Who ordered that bell?"
        elif key == "observation":
            assert "new words" in prompt and "Who ordered that bell?" not in prompt
        if key == "reversal" and key not in seen:
            story["beats"][roles[0]]["action"] = "Grab the phone and show the viewer."
        elif key == "reversal":
            assert "only phone" in prompt
        if key == "wildcard" and form != "presenter":
            assert beats["properties"][roles[0]]["properties"]["line"]["enum"] == [""]
            for b in story["beats"].values():
                b["line"] = ""
        seen.append(key)
        return SimpleNamespace(returncode=0, stdout=json.dumps(story))

    monkeypatch.setattr(brainstorm.proc, "run", run)
    boards = brainstorm.generate(req, model=model)
    assert seen == ["observation", "observation", "reversal", "reversal", "wildcard"]
    for board in boards:
        assert board["shots"][2]["title"] == "Turn · Action 3"
        assert board["shots"][2]["pick"] == card["pick"]
        assert board["focus"] == card
    if form == "sketch":
        assert len({b["shots"][0]["camera"] for b in boards}) == 3
        assert all(s["continuous"] for b in boards for s in b["shots"][1:])


def test_digital_launch_retries_with_empty_hands_instead_of_an_unlisted_sketchbook(peer, monkeypatch, tmp_path):
    card, _ = handoff.selected(REF, 7.2, 10)
    req = dict(spec(card), format="launch")
    assert brainstorm._sequence(req, "wildcard", True) == brainstorm.SEQUENCES["launch"]["wildcard"]
    req["topic"] = "Search comedy sketches for callbacks"
    req["resources"] += ", laptop and a real screen recording"
    model = tmp_path / "local.gguf"
    model.write_bytes(b"fixture")
    monkeypatch.setattr(brainstorm.shutil, "which", lambda _: "llama-completion")
    calls = []

    def run(cmd, **kwargs):
        prompt = Path(cmd[cmd.index("-f")+1]).read_text("utf8")
        beats = json.loads(Path(cmd[cmd.index("-jf")+1]).read_text("utf8"))["properties"]["beats"]
        roles = tuple(beats["required"])
        key = ("observation", "reversal", "wildcard", "wildcard")[len(calls)]
        calls.append(roles[0])
        story = choices()[key]
        story.pop("turn")
        story["beats"] = {r: dict(b, heading=f"Stage {i}") for i, (r,b) in enumerate(zip(roles, story["beats"]))}
        if key == "wildcard":
            for b in story["beats"].values():
                b["line"] = ""
            if len(calls) == 3:
                story["beats"][roles[0]]["action"] = "Hold a sketchbook open on the desk."
            else:
                assert "bare hands" in prompt and "available object" not in prompt
                assert "shape_with_fingers" in prompt and "match_to_product_detail" in prompt
                assert beats["properties"][roles[2]]["properties"]["pose"]["enum"] == ["screen"]
                for role, action in zip(roles, ("Make a square with two hands.", "Shrink the square to one finger.",
                                                "Show one matching result on the screen.", "Let the fingers spring apart.")):
                    story["beats"][role]["action"] = action
        for role, row in story["beats"].items():
            settings = beats["properties"][role]["properties"]
            if settings["pose"]["enum"] == ["screen"]:
                assert "visible_result" in prompt and "on_screen_input" in prompt
                assert set(settings["action"]["required"]) == {"visible_result", "on_screen_input"}
                row.update(pose="screen",action={"on_screen_input":"Type callback in the search box.",
                                                 "visible_result":"Show the matching joke."})
        return SimpleNamespace(returncode=0, stdout=json.dumps(story))

    monkeypatch.setattr(brainstorm.proc, "run", run)
    boards = brainstorm.generate(req, model=model)
    assert calls == ["old_routine", "finished_result", "object_close_up", "shape_with_fingers"]
    assert len(boards) == 3 and boards[2]["focus"] == card
    assert boards[2]["shots"][3]["action"] == "Let the fingers spring apart."
    for i, board in enumerate(boards):
        screen, = [s for s in board["shots"] if s["pose"] == "screen"]
        assert "Type callback" in screen["action"] and "Show the matching joke." in screen["action"]
        if i == 1:  # The reversal opens on the finished result.
            assert screen["action"].index("Show the matching") < screen["action"].index("Type callback")


@pytest.mark.parametrize("bad", [
    "Mime pulling clip from air.",
    {"on_screen_input":"Face fixed camera.", "visible_result":"Stare into the lens."},
    {"on_screen_input":"Use the search field.", "visible_result":""},
    {"on_screen_input":"Search for the line.", "visible_result":"Search for the line."},
])
def test_local_recording_needs_a_real_input_and_visible_result(bad):
    with pytest.raises(ValueError, match="screen"):
        brainstorm._screen_action(bad, result_first=False)


def test_a_gesture_never_sends_a_presenter_to_a_playground(peer):
    card, _ = handoff.selected(REF, 7.2, 10)
    req = dict(spec(card), format="presenter")
    result = choices()
    row = result["reversal"]["beats"][2]
    row.update(action="Slide a mug across the desk toward the lens.", pose="slide")
    beat = brainstorm._boards(req, [card["film"]], result, card=card)[1]["shots"][2]
    assert beat["place"] == "Table" and beat["pose"] == "insert"
    row.update(action="Glide down the slide, feet first.")
    assert brainstorm._boards(req, [card["film"]], result, card=card)[1]["shots"][2]["place"] == "Park"


@pytest.mark.parametrize("form", ["presenter", "launch"])
def test_local_camera_assignments_match_the_kit_and_the_three_endings(form):
    props = {"format":form, "topic":"Show how this cup works", "resources":"A mug and a table"}
    assert all("screen" not in brainstorm._cameras(props, k) for k in brainstorm.ANGLES)
    digital = dict(props, topic="Show a search in my app", resources="A laptop")
    endings = set()
    for angle in brainstorm.ANGLES:
        cameras = brainstorm._cameras(digital, angle)
        steps = brainstorm.SEQUENCES[form][angle]
        schema = brainstorm._schema(2, single=True, focused=True, sequence=steps, cameras=cameras)
        props = schema["properties"]["beats"]["properties"]
        assert props[steps[2]]["properties"]["source"]["enum"] == [1]
        assert [props[key]["properties"]["pose"]["enum"] for key in steps] == [[name] for name in cameras]
        for key, camera in zip(steps, cameras):
            assert props[key]["properties"]["action"]["type"] == ("object" if camera == "screen" else "string")
        endings.add(cameras[-1])
    assert len(endings) == 3


def test_progress_counts_ideas_and_retries_and_clears_after_a_failure(peer, monkeypatch):
    from myzing.creative import live
    card, _ = handoff.selected(REF, 7.2, 10)
    session = live.Session(selection=card)
    def failed(body, *, on_step, opened, pending):
        assert opened == card
        assert not pending
        assert session.model.locked()
        on_step(2, 1)
        assert session.pitch == {"idea":2, "attempt":1}
        on_step(2, 2)
        assert session.pitch == {"idea":2, "attempt":2}
        raise ValueError("No answer")
    monkeypatch.setattr(brainstorm, "generate", failed)
    with pytest.raises(ValueError, match="No answer"):
        session.post("/api/brainstorm", spec(card))
    assert not session.model.locked() and session.pitch is None


@pytest.mark.parametrize("change", ["retry", "topic", "moment", "new session"])
def test_retry_after_exhausted_third_idea_reuses_only_matching_valid_pitches(peer, monkeypatch, change):
    from myzing.creative import live
    card, _ = handoff.selected(REF, 7.2, 10)
    session = live.Session(selection=card)
    req = spec(card)
    monkeypatch.setattr(brainstorm.vision, "_local_file", lambda *_: "fixture.gguf")
    monkeypatch.setattr(brainstorm.shutil, "which", lambda _: "llama-completion")
    seen = []
    roles = brainstorm.SEQUENCES["sketch"]

    def run(cmd, **kwargs):
        schema = json.loads(Path(cmd[cmd.index("-jf")+1]).read_text("utf8"))
        order = tuple(schema["properties"]["beats"]["required"])
        key = next(k for k in roles if roles[k] == order)
        seen.append(key)
        story = choices()[key]
        story["title"] += f" draft {len(seen)}"
        if key == "wildcard" and len(seen) <= 5:
            story["beats"][0]["action"] = "Pick up the phone and dial."
        story["beats"] = dict(zip(order, story["beats"]))
        return SimpleNamespace(returncode=0, stdout=json.dumps(story))

    monkeypatch.setattr(brainstorm.proc, "run", run)
    with pytest.raises(ValueError, match="retry idea 3"):
        session.post("/api/brainstorm", req)
    assert seen == ["observation", "reversal", "wildcard", "wildcard", "wildcard"]
    assert not session.model.locked() and session.pitch is None
    if change == "topic":
        req["topic"] = "A break on the night shift"
    if change == "moment":
        req["focus"] = {"start":38.4}
    if change == "new session":
        session = live.Session(selection=card)
    boards = session.post("/api/brainstorm", req)["boards"]
    assert seen[5:] == (["wildcard"] if change == "retry" else list(roles))
    assert boards[0]["product"].endswith(" draft 1" if change == "retry" else " draft 6")
    assert all(b["focus"]["selection"] == req["focus"] for b in boards)
    assert not session.pending_ideas
    session.post("/api/brainstorm", req)
    assert seen[-3:] == list(roles)


def test_assistant_error_identifies_the_one_pitch_to_correct(peer):
    from myzing.creative import live
    card, _ = handoff.selected(REF, 7.2, 10)
    session = live.Session(selection=card)
    packet = session.post("/api/brief", spec(card))
    answer = choices()
    result = session.post("/api/answer", dict(packet=packet, answer=answer))
    answer["reversal"]["beats"][1]["action"] = "Grab the phone and hold it up."
    with pytest.raises(ValueError, match="Idea 2 .*reversal.*only phone"):
        session.post("/api/answer", dict(packet=packet, answer=answer))
    answer["reversal"] = choices()["reversal"]
    assert session.post("/api/answer", dict(packet=packet, answer=answer)) == result
