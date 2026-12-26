"""Clips come out at the level social video plays at, whatever the episode's level was."""
from __future__ import annotations

import subprocess

import pytest
from PIL import Image

from myzing.audio.loudness import recommend_gain
from myzing.audio.models import Loudness
from myzing.factory import export, render, volume
from myzing.factory.tools import FactoryError, ffmpeg

pytestmark = pytest.mark.ffmpeg
CHAIN = "apad,afade=t=out:st=7.70:d=0.3"
# Bursts of sound with gaps and one louder moment a second, roughly as uneven as speech.
TONES, GAPS = "(0.5*sin(2*PI*180*t)+0.3*sin(2*PI*900*t))", "lt(mod(t,0.7),0.5)"
TALK = f"'{TONES}*(0.45+0.55*lt(mod(t,1),0.05))*{GAPS}'"
SPIKES = f"'{TONES}*(0.25+0.75*lt(mod(t,1),0.02))*{GAPS}'"


def sound(path, expression, gain):
    # .mkv keeps the samples as they are: AAC changes peaks over full scale, by an amount that differs between FFmpeg versions
    codec = ["pcm_f32le"] if path.suffix == ".mkv" else ["aac", "-b:a", "192k"]
    subprocess.run([ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"aevalsrc={expression}:s=48000:d=8",
                    "-af", f"volume={gain}dB", "-c:a", *codec, str(path)], check=True)
    return path


def encoded(tmp_path, source, chain):
    out = tmp_path / "out.m4a"
    subprocess.run([ffmpeg(), "-v", "error", "-y", "-i", str(source), "-af", chain, "-t", "8", "-c:a", "aac", "-b:a", "192k", str(out)],
                   check=True)
    return volume.measure(out, "anull", 8)


@pytest.mark.parametrize("gain", [-14, -6, 0, 8])
def test_a_quiet_or_loud_episode_ends_at_the_same_level(tmp_path, gain):
    source = sound(tmp_path / "cut.mp4", TALK, gain)
    got = encoded(tmp_path, source, volume.level(source, CHAIN, 8))
    assert abs(got.integrated_lufs - volume.TARGET) <= 1 and got.true_peak_dbtp <= -1


def test_what_the_limiter_takes_away_is_made_up_for(tmp_path):
    source = sound(tmp_path / "cut.mp4", SPIKES, -6)
    start = volume.measure(source, CHAIN, 8)
    once = recommend_gain(start, target_lufs=volume.TARGET, target_dbtp=volume.PEAK).ffmpeg_filter
    assert volume.measure(source, f"{CHAIN},{once}", 8).integrated_lufs < volume.TARGET - volume.CLOSE
    assert abs(volume.measure(source, volume.level(source, CHAIN, 8), 8).integrated_lufs - volume.TARGET) <= volume.CLOSE


def test_a_clip_at_the_right_level_is_left_alone(tmp_path):
    even = f"'{TONES}*{GAPS}'"
    source = sound(tmp_path / "cut.mp4", even, 0)
    source = sound(tmp_path / "right.mp4", even, volume.TARGET - volume.measure(source, CHAIN, 8).integrated_lufs)
    assert volume.level(source, CHAIN, 8) == CHAIN


def test_peaks_over_the_limit_come_down_at_the_right_level_too(tmp_path):
    source = sound(tmp_path / "cut.mkv", SPIKES, 0)
    source = sound(tmp_path / "right.mkv", SPIKES, volume.TARGET - volume.measure(source, CHAIN, 8).integrated_lufs)
    start = volume.measure(source, CHAIN, 8)
    assert abs(start.integrated_lufs - volume.TARGET) <= volume.CLOSE and start.true_peak_dbtp > 0
    got = encoded(tmp_path, source, volume.level(source, CHAIN, 8))
    assert abs(got.integrated_lufs - volume.TARGET) <= 1 and got.true_peak_dbtp <= -1


def test_peaks_leave_room_for_what_aac_adds(tmp_path, monkeypatch):
    """At the right level and just over the ceiling is not good enough: encoding can push it past -1."""
    for peak, same in ((volume.PEAK, True), (volume.PEAK + .1, False)):
        monkeypatch.setattr(volume, "measure", lambda *a: Loudness(volume.TARGET, 3.0, peak))
        assert (volume.level(tmp_path / "cut.mp4", CHAIN, 8) == CHAIN) is same


@pytest.mark.parametrize("duration", [.1, .25, .35, .45, .8])
def test_a_very_short_clip_does_not_fail(tmp_path, duration):
    source = sound(tmp_path / "cut.mp4", TALK, -6)
    chain = render.audio_filter({"duration": duration})
    encoded(tmp_path, source, volume.level(source, chain, duration))


@pytest.mark.parametrize("damage", ["no sound", "not a video"])
@pytest.mark.parametrize("make", ["render", "export"])
def test_sound_that_cannot_be_measured_stops_before_anything_is_written(tmp_path, monkeypatch, make, damage):
    d = tmp_path / "clip01"
    d.mkdir()
    if damage == "no sound":
        subprocess.run([ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=s=64x64:d=1", str(d / "cut.mp4")], check=True)
    else:
        (d / "cut.mp4").write_bytes(b"damaged")
    (d / "clip.mp4").write_bytes(b"finished earlier")
    before = sorted(p.name for p in d.iterdir())
    monkeypatch.setattr(render, "scene_data", lambda *a, **k: {"duration": 8, "fps": 1, "W": 64, "H": 64, "shots": [], "words": []})
    monkeypatch.setattr(render, "check_brief", lambda *a: None)
    monkeypatch.setattr(render, "capture", lambda *a, **k: pytest.fail("drew frames first"))
    with pytest.raises(FactoryError, match=r"could not measure the sound of clip01/cut.mp4(.|\n)*(matches no streams|Invalid data)"):
        render.render(d) if make == "render" else export.export(d)
    assert [n for n in sorted(p.name for p in d.iterdir()) if n != "out"] == before and (d / "clip.mp4").read_bytes() == b"finished earlier"


def test_a_report_ffmpeg_cuts_short_is_a_factory_error(tmp_path, monkeypatch):
    monkeypatch.setattr(volume, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, b"", b"no summary here"))
    with pytest.raises(FactoryError, match="could not measure the sound"):
        volume.level(tmp_path / "cut.mp4", CHAIN, 8)


def test_silence_is_left_alone(tmp_path):
    assert volume.level(sound(tmp_path / "cut.mp4", "0", 0), CHAIN, 8) == CHAIN


def test_a_nearly_silent_clip_is_not_turned_into_hiss(tmp_path):
    source = sound(tmp_path / "cut.mp4", TALK, -40)
    before = volume.measure(source, CHAIN, 8).integrated_lufs
    assert encoded(tmp_path, source, volume.level(source, CHAIN, 8)).integrated_lufs <= before + 20.5


def test_only_the_part_that_plays_is_measured(tmp_path):
    """The closing card is silent, so sound cut off there must not count."""
    loud_end = sound(tmp_path / "cut.mp4", f"{TALK[:-1]}*(0.4+0.6*gt(t,5))'", 0)
    chain = "atrim=end=5.000,afade=t=out:st=4.850:d=0.15,apad"
    got = encoded(tmp_path, loud_end, volume.level(loud_end, chain, 8))
    assert abs(got.integrated_lufs - volume.TARGET) <= 1


@pytest.mark.parametrize("quiet", [-14, 0])
def test_the_rendered_clip_and_the_exported_sound_have_the_level(tmp_path, monkeypatch, quiet):
    d = tmp_path / "clip01"
    d.mkdir()
    sound(d / "cut.mp4", TALK, quiet)
    data = {"duration": 8, "fps": 1, "W": 64, "H": 64, "shots": [], "words": []}

    def capture(data, file, frames, *, layer=None, **kwargs):
        frames.mkdir(exist_ok=True)
        for i in range(1, 241):
            Image.new("RGB", (64, 64)).save(frames / f"{i:05d}.{'png' if layer else 'jpg'}")
        if "samples" in kwargs:
            (frames / "captions.json").write_text("[]", encoding="utf-8")

    monkeypatch.setattr(render, "scene_data", lambda *a, **k: data)
    monkeypatch.setattr(render, "check_brief", lambda *a: None)
    monkeypatch.setattr(render, "capture", capture)
    monkeypatch.setattr(export, "compare", lambda *a: (_ for _ in ()).throw(InterruptedError))
    clip = volume.measure(render.render(d), "anull", 8)
    with pytest.raises(InterruptedError):       # the sound is written by then
        export.export(d, out=tmp_path / "export")
    for got in (clip, volume.measure(tmp_path / "export" / "audio.wav", "anull", 8)):
        assert abs(got.integrated_lufs - volume.TARGET) <= 1 and got.true_peak_dbtp <= -1
