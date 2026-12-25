"""A first run from a clean workspace to a timed, filmable take."""

from copy import deepcopy
from pathlib import Path
import threading

import pytest

from myzing import mcp_server as mcp
from myzing.creative import actions, examples, evidence, library, plan, prepare, storyboard, taste
from myzing.studio import flow, jobs, models
from myzing.project import probe
from test_creative import _json


@pytest.mark.parametrize("name,count,takes,seconds,aspect", [
    ("park", 7, 7, 19, "16:9"),
    ("mugs", 7, 1, 23.6, "9:16"),
    ("presenter", 6, 3, 20.6, "16:9"),
])
def test_standalone_shoot_never_reads_or_seeds_saves(zing_workspace, tmp_path, capsys, monkeypatch,
                                                       name, count, takes, seconds, aspect):
    monkeypatch.setattr(library, "films", lambda: pytest.fail("accessed saved references"))
    root = tmp_path / "shoot"
    result = _json(capsys, "example", name, "--out", root)
    assert not library.folder().exists()
    assert result["beats"] == count and result["takes"] == takes
    assert result["aspect"] == aspect and result["duration"] == seconds
    data = evidence.read(root / "plan.json")
    plan.check_plan(data)
    assert len(storyboard.takes(data)) == takes
    assert Path(result["takes_folder"]).is_dir() and not list((root / "Takes").iterdir())
    board = evidence.read(Path(result["board"]))
    assert all(s["pick"] == "original" for s in board["shots"])
    for file in ("plan", "shot_list", "storyboard", "rehearsal", "board"):
        text = Path(result[file]).read_text("utf-8")
        assert str(tmp_path) not in text
        assert "uoink://item/" not in text
    html = Path(result["storyboard"]).read_text("utf-8")
    assert ("data:image/webp;base64" in html) == (name != "presenter")
    rehearsal = Path(result["rehearsal"]).read_text("utf-8")
    assert "__REPORT__" not in rehearsal and "Start count-in" in rehearsal
    report = _json(capsys, "prepare", result["plan"])
    assert report["pickups"] == list(range(1, takes+1)) and not report["ready_to_assemble"]
    assert len(report["takes"]) == takes and report["beats"] == count
    assert sum(len(t["beats"]) for t in report["takes"]) == count
    board["shots"][0]["action"] = "Look up from the desk."
    board["shots"][0]["line"] = "Wait </script><script>oops()</script>"
    board["shots"][0]["frames"] += 30
    evidence.save(tmp_path / "rewrite.json", board)
    updated = _json(capsys, "plan", "Original", "--board", tmp_path / "rewrite.json", "--out", tmp_path / "custom")
    new = evidence.read(Path(updated["plan"]))
    assert new["shots"][0]["direction"] == "Look up from the desk."
    assert new["duration"] == pytest.approx(seconds + 1)
    assert Path(updated["takes_folder"]).is_dir()
    assert Path(updated["shot_list"]).is_file()
    revised = Path(updated["rehearsal"]).read_text("utf-8")
    assert "oops()" in revised and "oops()" not in rehearsal
    assert "</script><script>oops" not in revised
    assert new["id"] in revised
    report = _json(capsys, "prepare", updated["plan"], "--out", tmp_path / "rehearsal.html")
    assert "oops()" in Path(report["report"]).read_text("utf-8")
    assert "</script><script>oops" not in Path(report["report"]).read_text("utf-8")
    assert not library.folder().exists()


@pytest.mark.parametrize("name", ["rehearse.html", "Takes"])
def test_plan_preserves_unrelated_shoot_files(zing_workspace, tmp_path, name):
    dest = tmp_path / "existing"
    dest.mkdir()
    (dest / name).write_bytes(b"another project")
    with pytest.raises(ValueError, match="folder"):
        plan.write(storyboard.make_plan(examples.boards()["mugs"]), dest)
    assert (dest / name).read_bytes() == b"another project"
    assert not (dest / "plan.json").exists()


def test_demo_does_not_overwrite_existing_work(zing_workspace, tmp_path):
    root = tmp_path / "shoot"
    root.mkdir()
    (root / "notes").write_text("mine")
    with pytest.raises(ValueError, match="empty"):
        examples.write("park", root)
    target = tmp_path / "other"
    info = examples.write("mugs", target)
    (target / "Takes" / "01.mp4").write_bytes(b"my recording")
    assert examples.write("mugs", target) == info
    with pytest.raises(ValueError):
        examples.write("park", target)
    assert (target / "Takes" / "01.mp4").read_bytes() == b"my recording"
    report = prepare.inspect(evidence.read(Path(info["plan"])), None)
    with pytest.raises(ValueError, match="new"):
        prepare.write(report, Path(info["rehearsal"]))
    with pytest.raises(ValueError, match="outside"):
        examples.write("mugs", library.folder() / ".jobs" / "private")
    with pytest.raises(ValueError, match="outside"):
        examples.write("mugs", library.folder())
    with pytest.raises(ValueError):
        examples.write("invalid", root)


@pytest.mark.parametrize("suffix", [".html", ".json"])
def test_export_lease_covers_check_and_publish(zing_workspace, tmp_path, monkeypatch, suffix):
    folder = tmp_path / "outputs"
    dest = folder / ("latest" + suffix)
    write = prepare.write if suffix == ".html" else actions._output
    module = prepare if suffix == ".html" else evidence
    function = "_write_atomic" if suffix == ".html" else "save"
    original = getattr(module, function)

    def assert_claimed(*args, **kwargs):
        with pytest.raises(ValueError, match="saving here"):
            with plan.claim(folder):
                pytest.fail("Lost the lease before publication")
        return original(*args, **kwargs)

    monkeypatch.setattr(module, function, assert_claimed)
    with plan.claim(folder):
        with pytest.raises(ValueError, match="saving here"):
            write({"owner": "late"}, dest)
    assert not dest.exists()
    write({"owner": "first"}, dest)
    before = dest.read_bytes()
    with pytest.raises(ValueError):
        write({"owner": "late"}, dest)
    assert dest.read_bytes() == before


def test_two_examples_cannot_mix_a_shoot(zing_workspace, monkeypatch, tmp_path):
    root = tmp_path / "new"
    entered, resume = threading.Event(), threading.Event()
    results = []
    original = plan.write_claimed
    def pause(*a, **kw):
        entered.set()
        assert resume.wait(5)
        return original(*a, **kw)
    monkeypatch.setattr(plan, "write_claimed", pause)
    other = threading.Thread(target=lambda: results.append(examples.write("park", root)))
    other.start()
    try:
        assert entered.wait(5)
        with pytest.raises(ValueError, match="saving here"):
            examples.write("mugs", root)
    finally:
        resume.set()
        other.join(5)
    assert results[0]["example"] == "park"
    assert evidence.read(root / "plan.json")["duration"] == 19
    assert evidence.read(root / "zing-storyboard.json") == examples.boards()["park"]


@pytest.mark.parametrize("name", ["studio-session", "studio-job", "studio-result", "Any item"])
def test_studio_never_writes_in_a_selected_save(zing_workspace, tmp_path, name):
    item = tmp_path / name
    item.mkdir()
    side = item / (name + ".json")
    side.write_bytes(b"original save")
    for root in (item, item / "new-project"):
        args = {"path": "h", "project": str(root), "creative_start": "study", "creative_source": str(item)}
        assert not mcp.h_zing_studio(answers=args)["ok"]
        assert not mcp.h_zing_studio_run(args, confirmed=True)["ok"]
        with pytest.raises(ValueError, match="separate"):
            models.save_session(root, models.Session(answers=args))
        assert list(item.iterdir()) == [side] and side.read_bytes() == b"original save"


def test_original_shots_cannot_claim_review_credit(zing_workspace, tmp_path):
    info = examples.write("mugs", tmp_path / "demo")
    data = evidence.read(Path(info["plan"]))
    assert taste.record(data, "hold-3s", 60, 54)["tags"] == []
    assert taste.Learning([]).report()["techniques"] == []
    for injection in (dict(tags=["tweet-screenshot"]), dict(reference=dict(
            data["shots"][0]["reference"], moment="f"*12))):
        bad = deepcopy(data)
        bad["shots"][0].update(injection)
        bad["id"] = plan._identity(bad)
        with pytest.raises(ValueError, match="cannot claim"):
            plan.check_plan(bad)


def _probe(seconds=24, w=1080, h=1920, audio=True, rotation=0):
    stream = {"codec_type": "video", "duration": str(seconds), "width": w, "height": h,
              "side_data_list": [{"rotation": rotation}]}
    return probe.parse_probe({"streams": [stream] + ([{"codec_type": "audio"}] if audio else []),
                              "format": {"duration": "90"}})


def test_prepare_uses_picture_clock_and_checks_start_offsets(zing_workspace, tmp_path, monkeypatch, capsys):
    info = examples.write("mugs", tmp_path / "demo")
    folder, file = Path(info["takes_folder"]), Path(info["plan"])
    (folder / "01.mov").touch()
    data = evidence.read(file)
    monkeypatch.setattr(probe, "probe_file", lambda p: _probe())
    report = _json(capsys, "prepare", file, "--start", .5)
    row = report["takes"][0]
    assert report["pickups"] == [1] and report["setups"] == [{"place": "Desk", "takes": [1]}]
    assert row["state"] == "short" and row["first_missing_beat"] == 7
    assert row["short_by"] == .1 and "0.400s" in row["action"]
    assert "0.400s or earlier" in row["action"]
    with pytest.raises(ValueError, match="through"):
        plan.assemble(data, [folder / "01.mov"], [.5])
    report = prepare.inspect(data, folder, starts=[.4])
    assert report["ready_to_assemble"] and not report["takes"][0]["warnings"]
    edl = plan.assemble(data, [folder / "01.mov"], [.4])
    assert len(edl["clips"]) == 1 and edl["clips"][0]["src_out"] == 24
    assert (edl["width"], edl["height"]) == (1080, 1920)
    for bad in ([-1], [float("nan")], [.4, .4], [True]):
        with pytest.raises(ValueError):
            prepare.inspect(data, folder, starts=bad)
    (folder / "01.mp4").touch()
    row = prepare.inspect(data, folder)["takes"][0]
    assert row["state"] == "ambiguous" and set(row["candidates"]) == {"01.mov", "01.mp4"}
    with pytest.raises(ValueError, match="folder"):
        prepare.inspect(data, file)


def test_pickup_distinguishes_a_late_start_from_a_short_recording(zing_workspace, tmp_path, monkeypatch):
    info = examples.write("mugs", tmp_path / "demo")
    data = evidence.read(Path(info["plan"]))
    folder = Path(info["takes_folder"])
    (folder / "01.mp4").touch()
    monkeypatch.setattr(probe, "probe_file", lambda p: _probe(23.6))
    report = prepare.inspect(data, folder, starts=[1])
    row = report["takes"][0]
    assert row["first_missing_beat"] == 7
    assert "Starting at 1.000s leaves 22.600s" in row["action"]
    assert "take 01 to 0.000s and run Prepare again" in row["action"]
    assert "earlier" not in row["action"]
    assert "joke" in report["reminders"][1] and "product" not in report["reminders"][1]
    assert prepare.inspect(data, folder, starts=[0])["ready_to_assemble"]
    monkeypatch.setattr(probe, "probe_file", lambda p: _probe(23.6128))
    assert "0.012s or earlier" in prepare.inspect(data, folder, starts=[1])["takes"][0]["action"]
    assert prepare.inspect(data, folder, starts=[.012])["ready_to_assemble"]
    monkeypatch.setattr(probe, "probe_file", lambda p: _probe(22.6))
    assert "Record through 23.600s" in prepare.inspect(data, folder)["takes"][0]["action"]


def test_numbered_takes_cannot_shift_to_a_revised_plan(zing_workspace, tmp_path, monkeypatch, capsys):
    info = mcp.h_creative_example("park", str(tmp_path / "old"))
    old = Path(info["takes_folder"])
    board = evidence.read(Path(info["board"]))
    assert "zing-board-export.json" in info["next"]
    board["shots"].pop(2)
    board["shots"][-1]["line"] = "What about another planet?"
    exported = tmp_path / "zing-board-export.json"
    evidence.save(exported, board)
    revised = mcp.h_creative_plan("New order", str(tmp_path / "revised"), board=str(exported))
    assert revised["takes"] == 6 and info["takes"] == 7
    assert board["shots"][-1]["line"] in Path(revised["rehearsal"]).read_text(encoding="utf-8")
    assert board["shots"][-1]["line"] not in Path(info["board"]).read_text(encoding="utf-8")
    monkeypatch.setattr(probe, "probe_file", lambda p: _probe(w=1920, h=1080))
    for n in range(1, 8):
        (old / f"{n:02}.mp4").touch()
    assert mcp.h_creative_prepare(info["plan"])["ready_to_assemble"]
    out = tmp_path / "edit.json"
    for folder, message in [(old, "different plan"), (tmp_path / "typo", "existing folder")]:
        check = mcp.h_creative_prepare(revised["plan"], takes=str(folder))
        assert not check["ok"] and message in check["error"]
        error = _json(capsys, "assemble", revised["plan"], "--takes", folder, "--out", out, code=1)
        assert message in error["error"] and not out.exists()
    files = [str(old / f"{n:02}.mp4") for n in (1, 2, 4, 5, 6, 7)]
    assert mcp.h_creative_assemble(revised["plan"], str(out), clips=files)["ok"]
    assert [Path(c["src"]).name for c in evidence.read(out)["clips"]] == [Path(f).name for f in files]


def test_equal_count_without_the_plan_requires_verified_order(zing_workspace, tmp_path, monkeypatch, capsys):
    original = mcp.h_creative_example("park", str(tmp_path / "original"))
    board = evidence.read(Path(original["board"]))
    board["shots"][0], board["shots"][1] = board["shots"][1], board["shots"][0]
    in_place = mcp.h_creative_plan("New order", str(tmp_path / "original"), board=board)
    assert not in_place["ok"] and "different cut" in in_place["error"]
    revised = mcp.h_creative_plan("New order", str(tmp_path / "revision"), board=board)
    assert original["takes"] == revised["takes"] == 7
    monkeypatch.setattr(probe, "probe_file", lambda p: _probe(w=1920, h=1080))
    loose = tmp_path / "camera"
    loose.mkdir()
    current = Path(revised["takes_folder"])
    for i in range(1, 8):
        (loose / f"{i:02}.mp4").write_bytes(bytes([i]))
        (current / f"{i:02}.mp4").write_bytes(bytes([{1: 2, 2: 1}.get(i, i)]))
    assert mcp.h_creative_prepare(revised["plan"])["ready_to_assemble"]
    assert mcp.h_creative_assemble(revised["plan"], str(tmp_path / "current.json"))["ok"]
    plan = revised["plan"]
    report = mcp.h_creative_prepare(plan, takes=str(loose), out=str(tmp_path / "review.html"))
    assert not report["ready_to_assemble"] and report["pickups"] == []
    assert "Check the order" in report["order_advice"]
    review = (tmp_path / "review.html").read_text(encoding="utf-8")
    assert "Check the order" in review and "Match recordings to shots" in review
    out = tmp_path / "verified.json"
    failure = mcp.h_creative_assemble(plan, str(out), takes=str(loose))
    assert not failure["ok"] and "--clip" in failure["error"] and not out.exists()
    cli = _json(capsys, "assemble", plan, "--takes", loose, "--out", out, code=1)
    assert "Check the order" in cli["error"] and not out.exists()
    token = report["recording_set"] + ":2,1,3,4,5,6,7"
    checked = tmp_path / "checked.json"
    for wrong in ("", token[:-2], token[:-1]+"6", token.replace(":2",":8"), "wrong:2,1,3,4,5,6,7"):
        rejected = mcp.h_creative_assemble(plan, str(checked), takes=str(loose), order=wrong)
        assert not rejected["ok"] and not checked.exists()
    assert mcp.h_creative_assemble(plan, str(checked), takes=str(loose), order=token)["ok"]
    assert [Path(c["src"]).read_bytes()[0] for c in evidence.read(checked)["clips"]] == [2, 1, 3, 4, 5, 6, 7]
    (loose / "01.mp4").write_bytes(b"x")
    changed = mcp.h_creative_assemble(plan, str(out), takes=str(loose), order=token)
    assert not changed["ok"] and "changed" in changed["error"] and not out.exists()
    (loose / "01.mp4").write_bytes(bytes([1]))
    wrong_plan = mcp.h_creative_assemble(original["plan"], str(out), takes=str(loose), order=token)
    assert not wrong_plan["ok"] and "changed" in wrong_plan["error"] and not out.exists()
    monkeypatch.setattr(probe, "probe_file", lambda p: _probe(seconds=0.9 if p.name=="01.mp4" else 12,
                                                              w=1920, h=1080))
    short = mcp.h_creative_prepare(plan, takes=str(loose))
    assert short["order_advice"] and not short["pickups"] and short["takes"][0]["state"] == "unmatched"
    monkeypatch.setattr(probe, "probe_file", lambda p: _probe(w=1920, h=1080))
    ordered = [str(loose / f"{i:02}.mp4") for i in (2, 1, 3, 4, 5, 6, 7)]
    assert mcp.h_creative_assemble(plan, str(out), clips=ordered)["ok"]
    assert [Path(c["src"]).read_bytes()[0] for c in evidence.read(out)["clips"]] == [2, 1, 3, 4, 5, 6, 7]


def test_prepare_distinguishes_an_empty_shoot_from_an_explicit_typo(zing_workspace, tmp_path, capsys):
    info = examples.write("mugs", tmp_path / "original")
    file = tmp_path / "crew-plan.json"
    file.write_bytes(Path(info["plan"]).read_bytes())
    assert _json(capsys, "prepare", file)["pickups"] == [1]
    missing = tmp_path / "Takes"
    assert "existing folder" in _json(capsys, "prepare", file, "--takes", missing, code=1)["error"]
    missing.mkdir()
    assert _json(capsys, "prepare", file, "--takes", missing)["pickups"] == [1]
    (missing / "02.MOV").touch()
    assert "Take 02" in _json(capsys, "prepare", file, code=1)["error"]
    out = tmp_path / "extra.json"
    assert "Take 02" in mcp.h_creative_assemble(str(file), str(out))["error"]
    assert not out.exists()


def test_studio_prepare_accepts_a_plan_before_the_crew_has_any_takes(zing_workspace, tmp_path):
    from myzing.studio.execute import run_confirmed

    example = examples.write("mugs", tmp_path / "original")
    source = tmp_path / "crew" / "plan.json"
    source.parent.mkdir()
    source.write_bytes(Path(example["plan"]).read_bytes())
    args = {"path": "h", "creative_start": "prepare", "creative_plan": str(source),
            "project": str(tmp_path / "check")}
    report = run_confirmed(args)
    assert report["ok"] and Path(report["page"]).is_file()
    assert report["result"] == {"ready_to_assemble": False, "pickups": [1]}
    assert not (source.parent / "Takes").exists()

    # A file occupying the folder name is a real input error.
    (source.parent / "Takes").touch()
    with pytest.raises(ValueError, match="existing folder"):
        run_confirmed({**args, "project": str(tmp_path / "again")})


def test_study_validates_the_staged_copy_before_other_readers(zing_workspace, tmp_path, monkeypatch):
    original = tmp_path / "reference.mp4"
    owner = library.folder()
    original.write_bytes(b"opaque test fixture")
    def restricted(argv, **kw):
        assert argv[0] == "ffprobe"
        assert argv[argv.index("-protocol_whitelist") + 1] == "file"
        assert argv[argv.index("-format_whitelist") + 1] == probe.MEDIA_DEMUXERS
        assert argv[argv.index("-enable_drefs") + 1] == "0"
        copy = Path(argv[-1])
        assert copy != original and copy.is_relative_to(owner)
        assert copy.read_bytes() == original.read_bytes()
        raise probe.proc.MediaError("not a self-contained file")
    monkeypatch.setattr(probe.proc, "run", restricted)
    with pytest.raises(probe.proc.MediaError, match="self-contained"):
        library.capture(str(original))
    assert not library.films()


def test_webm_audio_tail_cannot_fill_a_missing_picture(zing_workspace, tmp_path, monkeypatch):
    info = examples.write("mugs", tmp_path / "demo")
    folder = Path(info["takes_folder"])
    movie = folder / "01.webm"
    movie.touch()
    data = evidence.read(Path(info["plan"]))
    video = dict(codec_type="video", width=1080, height=1920, tags={"DURATION": "00:00:01.000000000"})
    audio = dict(codec_type="audio", tags={"DURATION": "00:00:23.600000000"})
    monkeypatch.setattr(probe, "probe_file", lambda p: probe.parse_probe(
        dict(streams=[video, audio], format={"duration": "23.600000"})))
    report = prepare.inspect(data, folder, cut=movie)
    assert report["pickups"] == [1] and report["takes"][0]["short_by"] == 22.6
    assert report["cut"]["state"] == "mismatch"
    with pytest.raises(ValueError, match="ends at 1.000"):
        plan.assemble(data, [movie])
    video["tags"]["DURATION"] = "not a duration"
    assert prepare.inspect(data, folder)["takes"][0]["state"] == "unreadable"


def test_cut_shape_no_audio_missing_and_turned_phone(zing_workspace, tmp_path, monkeypatch):
    info = examples.write("mugs", tmp_path / "demo")
    folder, file = Path(info["takes_folder"]), Path(info["plan"])
    movie = folder / "01.mp4"
    movie.touch()
    data = evidence.read(file)
    monkeypatch.setattr(probe, "probe_file", lambda p: _probe(23.6, 1920, 1080, rotation=-90))
    result = prepare.inspect(data, folder, cut=movie)
    assert result["cut"]["state"] == "matched" and not result["takes"][0]["warnings"]
    monkeypatch.setattr(probe, "probe_file", lambda p: _probe(25, 1920, 1080, audio=False))
    result = prepare.inspect(data, folder, cut=movie)
    assert len(result["takes"][0]["warnings"]) == 2 and result["ready_to_assemble"]
    assert result["cut"]["state"] == "mismatch" and len(result["cut"]["issues"]) == 2
    assert result["cut"]["warnings"]
    monkeypatch.setattr(probe, "probe_file", lambda p: _probe(23.6, audio=False))
    assert prepare.inspect(data, folder, cut=movie)["cut"]["state"] == "review"
    monkeypatch.setattr(probe, "probe_file", lambda p: probe.parse_probe({"streams": [{"codec_type": "audio"}]}))
    result = prepare.inspect(data, folder, cut=movie)
    assert result["cut"]["state"] == result["takes"][0]["state"] == "unreadable"
    monkeypatch.setattr(probe, "probe_file", lambda p: (_ for _ in ()).throw(RuntimeError("unsafe path")))
    result = prepare.inspect(data, folder, cut=movie)
    assert "unsafe path" not in str(result)
    assert result["pickups"] == [1]


def test_studio_eight_offers_shoot_and_asks_before_writing(zing_workspace, tmp_path):
    root = tmp_path / "production"
    step = mcp.h_zing_studio("8", {"project": str(root)})
    assert step["question"]["id"] == "creative_start"
    assert [o["value"] for o in step["question"]["options"]] == [
        "park", "mugs", "presenter", "study", "library", "prepare"]
    args = dict(step["answers"], creative_start="mugs")
    plan_step = mcp.h_zing_studio(answers=args)
    assert plan_step["plan"]["downloads"] == [] and plan_step["plan"]["confirmation_required"]
    assert not mcp.h_zing_studio_run(args)["ok"] and not root.exists()
    result = mcp.h_zing_studio_run(args, confirmed=True)
    assert result["ok"] and Path(result["page"]) == root / "shoot" / "storyboard.html"
    assert all(Path(p).is_file() for p in result["outputs"])
    assert models.load_session(root).result == result
    assert "creative prepare" in result["next_actions"][-1]
    assert not mcp.h_zing_studio("h", {"creative_start": "bad"})["ok"]
    assert not mcp.h_zing_studio("h", {"creative_start": "study", "creative_source": "https://invalid.test"})["ok"]
    for choice, key in [("study", "creative_source"), ("prepare", "creative_plan")]:
        assert flow.next_step({"path": "h", "creative_start": choice})["question"]["id"] == key
    with jobs.busy_lock(root):
        assert not mcp.h_zing_studio_run(args, confirmed=True)["ok"]
    moved = root.rename(tmp_path / "on-location")
    reopened = models.load_session(moved)
    assert reopened.result["path"] == "h"
    assert Path(reopened.result["page"]) == moved / "shoot" / "storyboard.html"
    assert all(Path(p).is_file() for p in reopened.result["outputs"])
