"""The source clock and the new screen edit have different jobs."""
import pytest

from myzing.creative import brainstorm, direction, library


@pytest.mark.parametrize("topic,control", [
    ("Uoink finds a line in a transcript", "Find a line"),
    ("Zing finds callbacks in my sketch library", "Moments"),
])
def test_local_writer_styles_real_controls_only(topic, control):
    spec = dict(format="launch", topic=topic, resources="screen only", focus={"moment": "abcdef123456"})
    rows = [dict(film="F1", examples=[], focus=dict(adapt="Answer one question at a time."),
                 edit_track={"cuts": [2.5], "screen_samples": [[1, "Dinner poll"]]})]
    demo = brainstorm._search_demo(spec)
    for angle in brainstorm.ANGLES:
        seq = direction.search_sequence(demo, angle)
        prompt, schema = direction.style_request(seq, brainstorm.prompt(spec, rows, angle=angle))
        assert "Dinner poll" not in prompt and control in prompt and "2.5" in prompt
        assert "abcdef123456" not in prompt
        assert set(schema["properties"]["beats"]["required"]) == set(seq)
        story = direction.style_board(seq, dict(title=angle, treatment="Style the transition",
            beats={key: dict(layout="Centered", sound="Click", action="Invent a poll") for key in seq}))
        shots = [dict(action=b["action"], camera=b["layout"]) for b in story["beats"]]
        assert "poll" not in str(shots)
        direction.check_search(demo, shots)
    with pytest.raises(ValueError, match="real"):
        direction.check_search(demo, [dict(action="Open the poll", camera="Wide")])


def test_screen_recording_does_not_require_a_laptop_prop():
    spec = dict(format="launch", resources="screen only, app recordings")
    idea = dict(treatment="Show results", final_picture="The laptop screen holds the match.",
                beats=[dict(action="Reveal the card", pose="screen", sound="Click")])
    brainstorm._check_kit(spec, idea)
    idea["beats"][0]["sound"] = "Sample from reference 1"
    with pytest.raises(ValueError, match="fresh sound"):
        brainstorm._check_kit(spec, idea)


def test_notes_cannot_leak_across_overlay_cards():
    with pytest.raises(ValueError, match="directing note"):
        brainstorm._check_dialogue({"adapt": "Repeat the opening line to a different listener"}, [
            dict(text="Repeat the opening line", line="", action=""),
            dict(text="to a different listener", line="", action="")])


def test_picture_and_music_after_selected_line(tmp_path, monkeypatch):
    Image = pytest.importorskip("PIL.Image")
    monkeypatch.setattr(library, "film_dir", lambda fid: tmp_path)
    frames = tmp_path / "frames"
    frames.mkdir()
    for i, colour in enumerate(["grey", "orange", "blue"]):
        Image.new("RGB", (64, 36), colour).save(frames / f"{i}.jpg")
    film = dict(mode="video", id="x", duration=25, frames=[0, 5.7, 20],
                cues=[dict(start=5.3, end=10, label="Music")],
                screen=[dict(start=5.8, end=6, text="You")], cuts=[5.7, 21])
    card = dict(start=0, end=5.2)
    track = direction.track(film, card)
    assert track["palette_samples"] == [[0, "near monochrome"], [5.7, "colour"]]
    assert track["audio_candidates"] == [[5.3, 10, "Music"]]
    assert track["screen_samples"] == [[5.8, "You"]]
    assert track["cuts"] == [5.7]
    assert card["end"] == 5.2
    assert direction.track(dict(mode="transcript"), card) is None


def test_busy_screen_text_keeps_the_samples_around_the_selection(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "film_dir", lambda fid: tmp_path)
    ticks = [round(i * .125, 3) for i in range(64)]
    film = dict(mode="video", id="x", duration=8, frames=[], cuts=ticks,
                cues=[dict(start=t, end=t + .1, label=f"Hit {t}") for t in ticks],
                screen=[dict(start=t, end=t + .125, text=f"Frame {t}") for t in ticks],
                director=dict(moments=[dict(start=t, end=t + .1, what=f"Note {t}") for t in ticks]))
    track = direction.track(film, dict(start=5, end=None))
    for key, limit in (("screen_samples", 16), ("audio_candidates", 12), ("checked", 10)):
        times = [r[0] for r in track[key]]
        assert len(times) == limit and times == sorted(times) and times[0] < 5 <= times[-1] and 5 in times
    assert len(track["cuts"]) == 32 and 5 in track["cuts"] and track["cuts"] == sorted(track["cuts"])
    assert [r[0] for r in direction.track(film)["screen_samples"]] == ticks[:16]


def test_edit_only_packet_and_shot_fields():
    spec = dict(resources="Screen-only, chat mockup", format="launch", topic="Find the line")
    packet = brainstorm.packet(spec, [dict(film="F1", examples=[], edit_track={"cuts": [2]})], ["a"])
    assert packet["edit_tracks"]["F1"]["cuts"] == [2]
    fields = packet["schema"]["properties"]["observation"]["properties"]["beats"]["items"]
    assert {"layout", "overlay"} <= set(fields["required"])
    assert fields["properties"]["pose"]["enum"] == ["screen"]
    beats = [dict(action="Slide the question into the chat.", exit="Bubble settles.", overlay="Where?",
                  line="", sound="Cut the hiss", pose="screen", seconds=3, source=1,
                  layout="Lower left third") for _ in range(4)]
    answer = {"observation": dict(title="Find it", beats=beats, final_picture="A time range")}
    def board():
        return brainstorm._boards(spec, ["a"], answer, partial=True)[0]
    shot = board()["shots"][0]
    assert (shot["layout"], shot["text"], shot["frames"]) == ("Lower left third", "Where?", 90)
    for key in ("layout", "exit", "sound"):
        beats[0][key] = ""
        with pytest.raises(ValueError):
            board()
        beats[0][key] = beats[1][key]
    beats[1]["pose"] = "desk"
    with pytest.raises(ValueError, match="screen-only"):
        board()
