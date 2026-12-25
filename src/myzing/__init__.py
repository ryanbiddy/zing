"""Match your clips to a reference video and make memes from local images."""

import os as _os
import sys as _sys

if _sys.platform == "win32":
    # Zing often starts in a downloaded folder. Without this, Windows would run
    # an ffmpeg.exe that came with the download before the installed one.
    _os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"
    if _sys.version_info < (3, 12):  # shutil.which reads that setting only from 3.12
        import functools as _functools
        import shutil as _shutil

        def _outside_current_folder(which):
            @_functools.wraps(which)
            def find(cmd, mode=_os.F_OK | _os.X_OK, path=None):
                name = _os.fsdecode(cmd)
                path = _os.fsdecode(_os.environ.get("PATH", _os.defpath) if path is None else path)
                if _os.path.dirname(name) or _os.curdir in path.split(_os.pathsep):
                    found = which(name, mode, path)  # the caller named the folder
                else:
                    # Listing "." last stops Python from adding it first.
                    found = which(name, mode, _os.pathsep.join((path, _os.curdir)))
                    if found and _os.path.dirname(found) in ("", _os.curdir):
                        found = None
                return _os.fsencode(found) if found and isinstance(cmd, bytes) else found
            return find

        _shutil.which = _outside_current_folder(_shutil.which)

__version__ = "1.0.0rc1"
