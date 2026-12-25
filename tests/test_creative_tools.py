"""The creative tools start the installed programs and read media as media."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

from myzing.creative import sound
from myzing.project.probe import MEDIA_DEMUXERS


def run_in(folder, code):
    env = {k: v for k, v in os.environ.items()
           if k.upper() != "NODEFAULTCURRENTDIRECTORYINEXEPATH" and not k.upper().startswith("ZING_CREATIVE_")}
    env.update(PATH=str(folder / "nothing-here"), ZING_HOME=str(folder / "home"))
    result = subprocess.run([sys.executable, "-P", "-c", code], cwd=folder, env=env, capture_output=True,
                            text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return result.stdout.split()


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows looks in the current folder")
def test_a_model_program_in_the_current_folder_is_not_used(tmp_path):
    for name in ("llama-completion.exe", "llama-mtmd-cli.exe"):
        shutil.copy(Path(os.environ["SystemRoot"], "System32", "hostname.exe"), tmp_path / name)
    (tmp_path / "model.gguf").write_bytes(b"GGUF")
    (tmp_path / "home" / "creative").mkdir(parents=True)
    code = """if True:
        import os
        from myzing.creative import brainstorm, vision
        os.environ["ZING_CREATIVE_MODEL"] = os.environ["ZING_CREATIVE_PROJECTOR"] = os.path.abspath("model.gguf")
        film = dict(frames=[0], movie="media.mp4", duration=1)
        print(brainstorm.available(film))
        print(brainstorm.available(dict(film, frames=[])))
        vision._passes = lambda *a: [([0], 1, "")]
        vision._infer = lambda program, *a: print("started", program)
        try:
            vision.suggest(film)
        except ValueError as exc:
            print("refused" if "llama-mtmd-cli" in str(exc) else exc)
    """
    assert run_in(tmp_path, code) == ["False", "False", "refused"]


def test_a_module_in_the_current_folder_is_not_used_for_feeds(tmp_path):
    pytest.importorskip("yt_dlp")
    (tmp_path / "yt_dlp.py").write_text("print('planted')", encoding="utf-8")
    code = """if True:
        from myzing.creative import feeds
        from myzing.study import proc
        print(proc.run([*feeds._downloader(), "--version"], timeout=50).stdout)
    """
    (version,) = run_in(tmp_path, code)
    assert version[0].isdigit()


def test_the_sound_pass_names_the_formats_it_accepts(tmp_path, monkeypatch):
    """FFmpeg follows a playlist renamed to .mp4 unless it is told which formats count as media."""
    pytest.importorskip("numpy")
    model = tmp_path / "model.onnx"
    with model.open("wb") as f:
        f.truncate(16093355)
    monkeypatch.setattr(sound, "MODEL_SHA", hashlib.sha256(model.read_bytes()).hexdigest())
    monkeypatch.setitem(sys.modules, "onnxruntime", SimpleNamespace(
        SessionOptions=SimpleNamespace, InferenceSession=lambda *a, **k: None))
    seen = []
    monkeypatch.setattr(sound.proc, "run", lambda cmd, **k: seen.append(cmd) or SimpleNamespace(returncode=1))
    with pytest.raises(ValueError, match="saved audio track"):
        sound.detect(tmp_path / "media.mp4", 2, model)
    (cmd,) = seen
    before = cmd[:cmd.index("-i")]
    assert before[before.index("-format_whitelist") + 1] == MEDIA_DEMUXERS
    assert "concat" not in MEDIA_DEMUXERS and "hls" not in MEDIA_DEMUXERS
