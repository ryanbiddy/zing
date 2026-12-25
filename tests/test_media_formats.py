"""FFmpeg reads a file someone sent as media, never as a list of other files to open."""
import ast
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[1] / "src" / "myzing"
MANIFEST = """<?xml version="1.0"?>
<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" profiles="urn:mpeg:dash:profile:isoff-on-demand:2011"
 type="static" mediaPresentationDuration="PT2S" minBufferTime="PT1S"><Period><AdaptationSet
 mimeType="video/mp4" contentType="video"><Representation id="1" bandwidth="1000"><BaseURL>clip.mp4</BaseURL>
</Representation></AdaptationSet></Period></MPD>"""

# These read what Zing just made, a picture, or a file whose first bytes were checked.
OWN = {"factory/cut.py", "factory/visuals.py", "match/evidence.py", "memes/photo.py", "render/encoding.py",
       "render/hyperframes_adapter.py", "study/ingest.py", "study/transitions.py"}


def programs(tree):
    """Every argument list or call that starts ffprobe."""
    for node in ast.walk(tree):
        parts = node.elts if isinstance(node, ast.List) else node.args if isinstance(node, ast.Call) else []
        first = ast.unparse(parts[0]).lower() if parts else ""
        if "ffprobe" in first and len(parts) > 3:
            yield ast.unparse(node)


def test_every_first_look_at_a_file_names_the_formats_it_accepts():
    found = {(path.relative_to(SOURCE).as_posix(), text) for path in SOURCE.rglob("*.py")
             for text in programs(ast.parse(path.read_text(encoding="utf-8")))}
    assert len(found) > 15
    open_ended = {name for name, text in found if "-format_whitelist" not in text}
    assert open_ended <= OWN
    assert any(name == "study/ingest.py" and "-format_whitelist" in text for name, text in found)


def reads_dash():
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        return False
    return " dash " in subprocess.run(["ffmpeg", "-v", "error", "-demuxers"], capture_output=True, text=True).stdout


def speech(monkeypatch):
    """The factory's own decode step, with the speech model replaced."""
    from types import SimpleNamespace

    from myzing.factory import source
    from myzing.study import transcribe
    heard = SimpleNamespace(words=[SimpleNamespace(text="hi", start=0.0, end=1.0)], warnings=[], provenance={})
    monkeypatch.setattr(transcribe, "transcribe", lambda wav, **options: heard)
    return lambda path: source._speech(path, 0, 1)


def readers(monkeypatch):
    """Each reader, with the error it gives for a file it cannot read."""
    from myzing.audio import media as audio
    from myzing.channels import watch
    from myzing.color import ColorError
    from myzing.color import media as color
    from myzing.factory import learn
    from myzing.factory.tools import FactoryError
    from myzing.layout import media as layout
    from myzing.layout.detector import LayoutError
    from myzing.render import framing, pipeline
    from myzing.render.validation import EDLValidationError
    from myzing.study import ingest, proc
    return [
        (ingest.probe, proc.MediaError), (layout.probe_duration, LayoutError), (color.probe, ColorError),
        (pipeline.probe_media, pipeline.RenderError), (framing.probe_dimensions, EDLValidationError),
        (learn._duration, FactoryError), (watch._duration, subprocess.CalledProcessError),
        (speech(monkeypatch), subprocess.CalledProcessError), (audio.decode_mono, audio.AudioError),
    ]


@pytest.mark.skipif(not reads_dash(), reason="needs an FFmpeg that reads DASH manifests")
def test_a_playlist_renamed_to_mp4_is_refused(tmp_path, monkeypatch):
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=64x36:rate=5:duration=2", "-f", "lavfi",
                    "-i", "sine=duration=2", "-pix_fmt", "yuv420p", "-movflags", "+dash", str(tmp_path / "clip.mp4")],
                   check=True)
    fake = tmp_path / "episode.mp4"
    fake.write_text(MANIFEST, encoding="utf-8")
    opened = subprocess.run(["ffprobe", "-v", "error", str(fake)], capture_output=True)
    assert opened.returncode == 0  # plain FFmpeg follows the manifest to clip.mp4
    for read, refusal in readers(monkeypatch):
        read(tmp_path / "clip.mp4")
        with pytest.raises(refusal):
            read(fake)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs FFmpeg")
def test_less_common_audio_files_still_open(tmp_path):
    from myzing.audio.media import decode_mono
    for ending in ("caf", "au", "w64", "ac3", "wv", "tta", "voc", "sox", "sf", "loas"):
        song = tmp_path / f"song.{ending}"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=1", *(
            {"sf": ["-f", "ircam"], "loas": ["-c:a", "aac", "-f", "latm"]}.get(ending, [])), str(song)], check=True)
        assert len(decode_mono(song)[0]) > 20_000, ending
    # FFmpeg reads these two but cannot write them.
    tone = bytes(range(0, 100, 2)) * 441
    voice = struct.pack(">IIIHBBI", len(tone), 0, 0, 22_050, 1, 0, 65_536)
    body = b"8SVXVHDR" + struct.pack(">I", len(voice)) + voice + b"BODY" + struct.pack(">I", len(tone)) + tone
    (tmp_path / "song.8svx").write_bytes(b"FORM" + struct.pack(">I", len(body)) + body)
    header = (b"NIST_1A\n   1024\nchannel_count -i 1\nsample_rate -i 22050\nsample_n_bytes -i 2\n"
              b"sample_byte_format -s2 01\nsample_coding -s3 pcm\nend_head\n")
    (tmp_path / "song.sph").write_bytes(header.ljust(1024) + tone * 2)
    for name in ("song.8svx", "song.sph"):
        assert len(decode_mono(tmp_path / name)[0]) > 20_000, name
