"""A run works on the clips it was asked for, and never deletes or overwrites what a person made."""
from hashlib import sha256

import pytest

from myzing.factory import cut, edit, pipeline, render, review, source
from myzing.factory.judge import Judge
from myzing.factory.tools import FactoryError

LINES = [{"s": 0., "e": 4., "text": "We win."}, {"s": 6., "e": 10., "text": "Next time."}]
WORDS = [{"w": "We", "s": 0., "e": 1.}, {"w": "win.", "s": 3., "e": 4.}, {"w": "Next", "s": 6., "e": 7.}, {"w": "time.", "s": 9., "e": 10.}]
PICKS = [{"hook": "one", "start": 0, "end": 4}, {"hook": "two", "start": 6, "end": 10}]


class Reached(Exception):
    pass


@pytest.fixture
def root(tmp_path, monkeypatch):
    """Two clips. The first is settled, planned and edited by hand; its cut is gone. ``cut.cut`` never runs."""
    def cutting(d, media, words, start, end, **kw):
        raise Reached("the cut")

    monkeypatch.setattr(source, "transcribe_moments", lambda *a, **k: pytest.fail("the words are already there"))
    monkeypatch.setattr(cut, "cut", cutting)
    monkeypatch.setattr(review, "build", lambda *a: None)
    monkeypatch.setattr(render, "warn_uhd", lambda *a: None)
    (tmp_path / "talk.mp4").write_bytes(b"")
    for name, value in (("factory", {**pipeline.SETTINGS, "moments": 2}), ("source", {"media": str(tmp_path / "talk.mp4"), "name": "Talk"}),
                        ("transcript", LINES), ("words", WORDS), ("moments", {"scouted": True, "moments": PICKS})):
        pipeline._write(tmp_path / f"{name}.json", value)
    pipeline._moments(tmp_path, Judge(tmp_path), tmp_path / "talk.mp4", {"moments": 2}, lambda m: None)
    d = tmp_path / "clip01"
    d.mkdir()
    edit.text(tmp_path, "clip01", "x", "My own words")
    pipeline._write(d / "words.json", {"words": [{"w": "We", "os": 0, "oe": 1}, {"w": "win.", "os": 1.5, "oe": 2.5}]})
    for name in ("plan", "plan-raw", "context", "word-fixes", "receipt", "visuals/manifest", "visuals/picks"):
        pipeline._write(d / f"{name}.json", {"hook": "by hand"})
    for kind in ("plan", "copy", "pick", "context"):
        Judge(tmp_path).save(f"clip01-{kind}", {"hook": "by hand"})
    pipeline._write(tmp_path / "ratings.json", {"clip01": {"v": "post", "why": "best"}})
    (d / "clip.mp4").write_bytes(b"a finished video")
    return tmp_path


def files(root):
    return {p.relative_to(root).as_posix(): sha256(p.read_bytes()).hexdigest() for p in root.rglob("*")
            if p.is_file() and p.name not in ("status.json", "network.jsonl", "moments.json", "run.lock")}


def run(root, only=None):
    return pipeline.run(root, Judge(root), only=only, say=lambda m: None)


@pytest.mark.parametrize("torn", [None, "{"])
def test_running_one_clip_leaves_the_others_alone(root, torn):
    if torn:
        (root / "clip01" / "cams.json").write_text(torn, encoding="utf-8")
    pipeline._write(root / "words.json", [{**w, "e": 3.8} if w["w"] == "win." else w for w in WORDS])
    before, clip = files(root), pipeline.load_moments(root)["moments"][0]
    assert run(root, only={2})["failed"] == {"clip02": "the cut"}
    assert files(root) == before and pipeline.load_moments(root)["moments"][0] == clip


@pytest.mark.parametrize("settled", [True, False])
def test_a_clip_with_work_is_cut_again_on_the_same_words_and_keeps_it(root, settled):
    if not settled:                                             # as an older version saved it
        data = pipeline.load_moments(root)
        data["moments"][0].pop("heard")
        pipeline._write(root / "moments.json", data)
    before = files(root)
    assert run(root, only={1})["failed"] == {"clip01": "the cut"}
    assert files(root) == before


def test_a_clip_with_work_stops_when_its_words_would_change(root):
    data = pipeline.load_moments(root)
    data["moments"][0].pop("heard")
    pipeline._write(root / "moments.json", data)
    pipeline._write(root / "transcript.json", [{**LINES[0], "text": "We all win."}, LINES[1]])
    pipeline._write(root / "words.json", [WORDS[0], {"w": "all", "s": 1.5, "e": 2.}, *WORDS[1:]])
    before = files(root)
    failed = run(root)["failed"]
    assert "Your edits are kept" in failed["clip01"] and failed["clip02"] == "the cut"
    assert files(root) == before
    for kind in ("plan", "copy"):                               # said in the message: this starts it over
        pipeline.redo(root, f"clip01-{kind}")
    assert run(root)["failed"]["clip01"] == "the cut"


def test_another_clips_transcription_does_not_change_a_settled_clip(root):
    pipeline._write(root / "words.json", [{**w, "w": "lost."} if w["w"] == "win." else w for w in WORDS])
    clip = pipeline.load_moments(root)["moments"][0]
    assert run(root)["failed"]["clip01"] == "the cut"
    assert pipeline.load_moments(root)["moments"][0] == clip and [w["w"] for w in clip["heard"]] == ["We", "win."]


def test_a_torn_file_is_set_aside_not_deleted(tmp_path):
    for n, text in enumerate(("{", "[")):
        (tmp_path / "plan.json").write_text(text, encoding="utf-8")
        assert pipeline._stage(tmp_path / "plan.json") is None and not (tmp_path / "plan.json").exists()
    assert sorted(p.read_text(encoding="utf-8") for p in tmp_path.iterdir()) == ["[", "{"]


def test_trim_and_redo_scout_keep_the_old_version(root):
    clip = files(root / "clip01")
    pipeline.trim(root, "clip01", 0, 5)
    assert not (root / "clip01").exists() and not list((root / "answers").glob("clip01-*"))
    old = root / "versions" / "clip01-1"
    assert files(old).items() >= clip.items() and pipeline._read(old / "rating.json")["why"] == "best"
    assert {p.name for p in (old / "answers").iterdir()} == {f"clip01-{k}.json" for k in ("plan", "copy", "pick", "context")}
    assert pipeline._read(root / "ratings.json") == {}
    (root / "clip01").mkdir()
    (root / "clip01" / "post.json").write_text("{}", encoding="utf-8")
    pipeline.redo(root, "scout")
    assert (root / "versions" / "clip01-2" / "post.json").is_file() and files(old).items() >= clip.items()


def test_trim_changes_nothing_when_the_clip_is_in_use(root, monkeypatch):
    before, data = files(root), pipeline.load_moments(root)

    def locked(self, target):
        raise PermissionError("in use")

    with monkeypatch.context() as patch:
        patch.setattr(type(root), "rename", locked)
        with pytest.raises(FactoryError, match="in use"):
            pipeline.trim(root, "clip01", 0, 5)
    assert files(root) == before and pipeline.load_moments(root) == data


def test_caption_fixes_survive_a_new_cut(root):
    """The times of a word can move by a few milliseconds; the fix is for the word."""
    from myzing.factory import plan
    d = root / "clip01"
    pipeline._write(d / "word-fixes.json", [{"index": 1, "os": 1.4, "oe": 2.4, "heard": "win.", "meant": "Wynn."}])
    plan.finalize(d, {"hook": "Hook", "shots": [{"from": 0, "layout": "solo"}]}, {})
    assert [w["w"] for w in pipeline._read(d / "words.json")["words"]] == ["We", "Wynn."]
