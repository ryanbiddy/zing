"""Zing often runs inside a downloaded folder. Programs and modules lying there must not run."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[1] / "src" / "myzing"


def run_in(folder, code):
    env = {k: v for k, v in os.environ.items() if k.upper() != "NODEFAULTCURRENTDIRECTORYINEXEPATH"}
    env["PATH"] = str(folder / "nothing-here")
    result = subprocess.run([sys.executable, "-P", "-c", code], cwd=folder, env=env, capture_output=True,
                            text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return result.stdout.split()


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows looks in the current folder")
def test_a_program_in_the_current_folder_is_not_used(tmp_path):
    shutil.copy(Path(os.environ["SystemRoot"], "System32", "hostname.exe"), tmp_path / "ffprobe.exe")
    tools = tmp_path / "tools"
    tools.mkdir()
    shutil.copy(tmp_path / "ffprobe.exe", tools / "ffprobe.exe")
    code = """if True:
        import myzing, shutil, subprocess
        from myzing.study import proc
        assert shutil.which("ffprobe") is None and shutil.which("ffprobe.exe") is None
        assert shutil.which(b"ffprobe") is None and shutil.which("ffprobe", path="missing") is None
        assert shutil.which("ffprobe", path=r"%s").lower().endswith(r"tools\\ffprobe.exe")
        assert shutil.which(b"ffprobe", path=%r).lower().endswith(b"ffprobe.exe")
        assert shutil.which(r".\\ffprobe.exe") and shutil.which("ffprobe", path=".")  # the caller named the folder
        for run in (proc.run, subprocess.run):
            try:
                run(["ffprobe", "-version"])
            except (FileNotFoundError, proc.ToolMissing):
                print("refused")
    """ % (tools, os.fsencode(tools))
    assert run_in(tmp_path, code) == ["refused", "refused"]


def test_a_module_in_the_current_folder_is_not_used(tmp_path):
    pytest.importorskip("yt_dlp")
    (tmp_path / "yt_dlp.py").write_text("print('planted')", encoding="utf-8")
    code = """if True:
        import subprocess
        from myzing import doctor
        print(subprocess.run([*doctor.resolve_ytdlp_argv(), "--version"], capture_output=True, text=True).stdout)
    """
    (version,) = run_in(tmp_path, code)
    assert version[0].isdigit()


def test_every_python_child_skips_the_current_folder():
    starts = [(path.name, line) for path in SOURCE.rglob("*.py") for line in path.read_text(encoding="utf-8").splitlines()
              if re.search(r"""["']-m["'], *(["'](yt_dlp|myzing)|__name__)""", line)
              and "ytdlp[-2:]" not in line]
    assert len(starts) >= 5
    assert not [start for start in starts if not re.search(r"""["']-P["'], *["']-m["']""", start[1])]
