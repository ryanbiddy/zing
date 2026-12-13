"""Doctor repairs the environment that owns the installed Zing command."""
import json
import sys

import pytest

from myzing import __version__, doctor


@pytest.fixture(autouse=True)
def offline(monkeypatch, zing_workspace):
    monkeypatch.setattr(doctor, "_has_module", lambda name: False)
    monkeypatch.setattr(doctor, "_which", lambda name: None)


@pytest.mark.parametrize("prefix,command", [
    ("/home/user/.local/share/pipx/venvs/myzing", "pipx install --force"),
    (r"C:\Users\user\pipx\venvs\myzing", "pipx install --force"),
    ("/home/user/.local/share/uv/tools/myzing", "uv tool install --force"),
    (r"C:\Users\user\AppData\Roaming\uv\tools\myzing", "uv tool install --force"),
    ("/opt/venvs/myzing", "python -m pip install"),
])
@pytest.mark.parametrize("check,extra", [
    ("check_ytdlp", "study"), ("check_scenedetect", "study"),
    ("check_whisper", "study"), ("check_ocr", "study"), ("check_caption_geometry", "study"),
    ("check_fonts", "fonts"), ("check_pillow", "memes"), ("check_layout", "layout"),
    ("check_screen", "screen"), ("check_color", "color"),
    ("check_audio", "audio"), ("check_audio_ml", "audio-ml"),
])
def test_missing_extra_uses_installer(monkeypatch, prefix, command, check, extra):
    monkeypatch.setattr(sys, "prefix", prefix)
    if check == "check_screen":
        monkeypatch.setattr(sys, "platform", "darwin")
    result = getattr(doctor, check)()
    assert f'{command} "myzing[{extra}]=={__version__}"' in result.fix
    assert "or: pip install" not in result.fix


@pytest.mark.parametrize("prefix,expected", [
    ("/opt/pipx/venvs/myzing", 'pipx runpip myzing install -U "yt-dlp[default]"'),
    ("/opt/uv/tools/myzing", 'uv pip install --python "{python}" -U "yt-dlp[default]"'),
    ("/opt/venvs/myzing", 'python -m pip install -U "yt-dlp[default]"'),
])
def test_dependency_update_uses_installer(monkeypatch, prefix, expected):
    from datetime import date
    monkeypatch.setattr(sys, "prefix", prefix)
    monkeypatch.setattr(doctor, "_has_module", lambda name: True)
    monkeypatch.setattr(doctor, "_run_version_cached", lambda cmd: "2020.01.01")
    assert expected.format(python=sys.executable) in doctor.check_ytdlp(date(2026, 11, 9)).fix


def test_source_checkout_adds_locked_extra_without_removing_existing_ones(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "source checkout"
    package = root / "src" / "myzing"
    package.mkdir(parents=True)
    env = root / ".venv"
    env.mkdir()
    (root / "uv.lock").touch()
    (env / "pyvenv.cfg").write_text("home = /opt/python\nuv = 0.9.30\n", encoding="utf-8")
    monkeypatch.setattr(doctor, "__file__", str(package / "doctor.py"))
    # The interpreter can be launched through a different spelling of this path.
    monkeypatch.setattr(sys, "prefix", str(package / ".." / ".." / ".venv"))
    monkeypatch.chdir(tmp_path)
    assert doctor.check_scenedetect().fix == f'uv sync --frozen --inexact --extra study --project "{root}"'
    assert doctor._install_command("myzing[mcp]") == f'uv sync --frozen --inexact --extra mcp --project "{root}"'
    assert doctor._install_command("kokoro-onnx") == f'uv pip install --python "{sys.executable}" kokoro-onnx'
    assert doctor._zing_command("factory answer") == "uv run --frozen zing factory answer"
    # A pip environment in the same checkout still needs its own installer.
    (env / "pyvenv.cfg").write_text("home = /opt/python\n", encoding="utf-8")
    assert doctor._install_command("myzing[study]") == (
        f'python -m pip --python "{sys.executable}" install -e "{root.as_uri()}[study]"'
    )
    assert doctor._zing_command("factory answer") == "zing factory answer"
    assert doctor._install_command("kokoro-onnx") == f'python -m pip --python "{sys.executable}" install kokoro-onnx'


@pytest.mark.parametrize("extras, expected", [(["mcp"], "mcp,study"), (["all"], "all")])
def test_local_uv_tool_keeps_its_source_and_existing_extras(tmp_path, monkeypatch, extras, expected):
    root = tmp_path / "source checkout"
    root.mkdir()
    (root / "pyproject.toml").touch()
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    (tmp_path / "uv-receipt.toml").write_text(
        '[tool]\nrequirements = [{ name = "myzing", extras = ' + json.dumps(extras) +
        ', directory = ' + json.dumps(root.as_posix()) + ' }]\n', encoding="utf-8")
    assert doctor.check_scenedetect().fix == f'uv tool install --force "myzing[{expected}] @ {root.as_uri()}"'


@pytest.mark.parametrize("editable,with_package", [(True, False), (True, True), (False, True)])
def test_uv_tool_repairs_keep_editable_and_with_packages(tmp_path, monkeypatch, editable, with_package):
    root = tmp_path / "source checkout"
    root.mkdir()
    (root / "pyproject.toml").touch()
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    key = "editable" if editable else "directory"
    dependency = ', { name = "tomli", specifier = "==2.2.1" }' if with_package else ""
    (tmp_path / "uv-receipt.toml").write_text(
        '[tool]\nrequirements = [{ name = "myzing", extras = ["mcp"], '
        f'{key} = {json.dumps(root.as_posix())} }}{dependency}]\n', encoding="utf-8")
    command = f'uv pip install --python "{sys.executable}"' if with_package else "uv tool install --force"
    target = (f'--editable "{root.as_uri()}[mcp,study]"' if editable
              else f'"myzing[mcp,study] @ {root.as_uri()}"')
    assert doctor.check_scenedetect().fix == f"{command} {target}"


@pytest.mark.parametrize("receipt", ["broken [", "[tool]\nrequirements = [42]", "[tool]\nrequirements = []"])
def test_damaged_tool_receipt_does_not_break_doctor(tmp_path, monkeypatch, receipt):
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    (tmp_path / "uv-receipt.toml").write_text(receipt, encoding="utf-8")
    assert doctor.check_scenedetect().fix == f'uv tool install --force "myzing[study]=={__version__}"'
