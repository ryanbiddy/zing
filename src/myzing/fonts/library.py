"""Offline font inventory and explicit, hash-checked provisioning."""

from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import ssl
import sys
import tempfile
from http.client import HTTPException
from pathlib import Path
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

from myzing import storage
from myzing.doctor import _install_command

DATA = Path(__file__).resolve().parents[1] / "_data" / "fonts"
MANIFEST = DATA / "library.json"
INSTALL_HINT = _install_command("myzing[fonts]")
MAX_BYTES = 16 * 1024 * 1024
RERUN = "Fonts already saved are kept; run the same zing fonts fetch command again to get the rest"
# On 2026-12-25 the font host refused about half of all requests for hours, and five
# tries over 15 seconds were not enough for 22 files in a row.
RETRY_SECONDS = 90  # no new try for a file starts later than this after its first
LONGEST_WAIT = 8


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def manifest() -> dict:
    value = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if value.get("version") != 1:
        raise ValueError("unsupported font library version; reinstall Zing")
    return value


def _cache(entry: dict, workspace: Path | None) -> Path:
    root = storage.resolve_workspace(workspace)
    folder = root / "fonts" / entry["id"]
    if not folder.resolve().is_relative_to(root):
        raise ValueError("font cache resolves outside the Zing workspace")
    return folder


def _verified(path: Path, digest: str) -> bool:
    return path.is_file() and sha256(path) == digest


def inventory(workspace: Path | None = None) -> list[dict]:
    """Only verified font/license pairs are available; never scan system fonts."""
    result = []
    for entry in manifest()["fonts"]:
        row = dict(entry, available=False, status="not fetched", path=None)
        folders = [(DATA, "bundled")] if entry["bundled"] else []
        folders.append((_cache(entry, workspace), "fetched"))
        for folder, label in folders:
            font, license_path = folder / entry["file"], folder / entry["license_file"]
            try:
                valid = _verified(font, entry["sha256"]) and _verified(license_path, entry["license_sha256"])
            except OSError:
                valid = False
            if valid:
                row.update(available=True, status=label, path=str(font.resolve()))
                break
            if font.exists() or license_path.exists():
                row["status"] = "corrupt or incomplete; run zing fonts fetch " + entry["id"]
        result.append(row)
    return result


def _temporary(error: Exception) -> bool:
    """Only a server error or a lost connection can clear on its own; a 404 cannot."""
    if isinstance(error, HTTPError):
        return error.code >= 500
    reason = error.reason if isinstance(error, URLError) else error
    # urllib reports an HTTPS proxy's refusal as a plain OSError with the status in its text.
    refusal = re.match(r"Tunnel connection failed: (\d+)", str(reason))
    if refusal:
        return int(refusal[1]) >= 500
    if isinstance(reason, socket.gaierror):  # "no such host" stays; "try again" may clear
        return reason.errno == socket.EAI_AGAIN
    return not isinstance(reason, ssl.SSLCertVerificationError)


def _download(url: str, name: str) -> bytes:
    """Read one whole file. The caller still checks its hash before saving it."""
    start, tries, wait = monotonic(), 0, 1
    while True:
        tries += 1
        try:
            with urlopen(url, timeout=30) as response:
                payload = response.read(MAX_BYTES + 1)
                # A sized read returns short, without an error, when the connection drops.
                if len(payload) <= MAX_BYTES and getattr(response, "length", None):
                    raise ConnectionError(f"the connection dropped after {len(payload)} bytes")
            return payload
        except (OSError, HTTPException) as exc:
            if isinstance(exc, HTTPError):
                exc.close()
            again = _temporary(exc) and monotonic() - start + wait <= RETRY_SECONDS
            if again:
                print(f"zing fonts: {name}: {exc}; trying again in {wait} s", file=sys.stderr, flush=True)
                sleep(wait)
                again = monotonic() - start <= RETRY_SECONDS  # the wait can run long, as when a laptop sleeps
            if not again:
                count = "1 try" if tries == 1 else f"{tries} tries"
                raise OSError(f"could not download {name} from {url} after {count}: {exc}. {RERUN}") from exc
        wait = min(wait * 2, LONGEST_WAIT)


def fetch(ids: list[str], workspace: Path | None = None) -> list[dict]:
    """The only network boundary. Verify BOTH payloads before publishing either."""
    rows = inventory(workspace)
    known = {r["id"] for r in rows}
    unknown = set(ids) - known
    if unknown:
        raise ValueError(f"unknown font(s): {', '.join(sorted(unknown))}; run zing fonts list")
    for row in rows:
        if row["id"] not in ids or row["available"]:
            continue
        folder = _cache(row, workspace)
        folder.mkdir(parents=True, exist_ok=True)
        staged = []
        try:
            for prefix in ("", "license_"):
                destination = folder / row[prefix + "file"]
                if not destination.resolve().is_relative_to(folder.resolve()):
                    raise ValueError("font asset resolves outside its cache folder")
                url = row[prefix + "url"]
                payload = _download(url, f"{row['family']} {'license' if prefix else 'font'} ({row['id']})")
                if len(payload) > MAX_BYTES or hashlib.sha256(payload).hexdigest() != row[prefix + "sha256"]:
                    raise ValueError(f"font asset SHA-256 mismatch: {row['id']} {'license' if prefix else 'font'} "
                                     f"from {url}; no unverified asset installed. {RERUN}")
                with tempfile.NamedTemporaryFile(dir=folder, suffix=".part", delete=False) as stream:
                    staged.append((Path(stream.name), destination))
                    stream.write(payload)
            for temporary, destination in staged:
                os.replace(temporary, destination)
        finally:
            for temporary, _ in staged:
                temporary.unlink(missing_ok=True)
    return [r for r in inventory(workspace) if r["id"] in ids]
