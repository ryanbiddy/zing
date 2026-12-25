"""Zing workspace storage: where breakdowns live on disk.

Layout (workspace root is ``~/.zing``, overridable via the ``ZING_HOME``
environment variable — read at call time, never cached at import):

    <root>/
      breakdowns/
        <slug>/
          breakdown.json      # the Breakdown, canonical
          breakdown.md        # human-readable render (optional)
          gen/<id>/           # one private folder per study run
            media.<ext>       # the analyzed media file
            frames/           # keyframes and hook stills
            caption-geometry.json, breakdown.md
            breakdown.json    # the run's record, kept here once a newer run is current
          derived/<id>/       # measured from that run later: audio map, fonts, thumbnails

Rules this module enforces (the rest of the codebase relies on them):

- A study run writes only inside its own new ``gen/<id>/`` folder. It
  becomes the current study when ``commit_study()`` replaces
  ``breakdown.json``, which names its files as ``gen/<id>/...``. A run that
  fails or is killed before that leaves the earlier study as it was, video
  included. Nothing here deletes a study's folder.
- A reader opens a study once (``open_study()``) and takes every field and
  file from that ``StudySnapshot``, so a re-study that lands in between
  cannot mix two videos in one answer. Work with several steps keeps the
  snapshot's ``generation`` and opens the same run again by it.
- A finished run is never added to. What is measured from it later goes in
  ``StudySnapshot.derived``, which belongs to that run alone.
- Studies made before this layout keep ``media.<ext>`` and ``frames/``
  beside ``breakdown.json``. They are read as they are and never rewritten.
- Storage owns slugs. ``slug_for()`` is deterministic: the same URL or the
  same file always maps to the same slug, so re-studying is an update, not
  a duplicate. No other lane invents slugs or paths.
- Re-study preserves judgment. ``save_breakdown()`` carries an existing
  ``judgment`` forward when the incoming Breakdown has none — judgment is
  the user's AI's work, Zing cannot regenerate it. The prior json is kept
  as ``breakdown.json.bak``.
- ``save_judgment()`` merges at the top level only: each top-level key is a
  section (e.g. "study") and is replaced wholesale. No deep merge.
"""

from __future__ import annotations

import contextvars
import errno
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Callable, Iterator
from urllib.parse import parse_qs, urlparse

from myzing.schemas import Breakdown, StyleProfile

ENV_VAR = "ZING_HOME"

# F-15: per-context workspace override. The ZING_HOME env var is process-
# global, so mutating it (the old _workspace_override pattern in study/api)
# races under the MCP job pattern where studies run in worker threads. A
# ContextVar is isolated per thread/async context: set it with
# use_workspace() and every storage call in that context resolves against
# it — no env mutation, no cross-thread bleed.
_WORKSPACE_OVERRIDE: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "zing_workspace_override", default=None
)

_SLUG_MAX = 80
_MEDIA_EXTS = (
    ".mp4", ".mpeg", ".mpg", ".webm", ".mov", ".mkv", ".avi", ".m4v", ".ts",
)

# The slug contract (everything slug_for() produces): lowercase ascii
# letters/digits/hyphens, starting with a letter or digit. slug_for()'s
# longest possible output is ~90 chars (an 80-char sanitized stem plus a
# platform prefix or content hash); 100 leaves headroom without letting
# junk through.
SLUG_MAX_LEN = 100
_SLUG_RE = re.compile(r"[a-z0-9][a-z0-9-]*")


class SlugError(ValueError):
    """A slug failed validation: path traversal attempt, characters outside
    the slug contract, or a value that resolves outside the workspace."""


class StudyBusy(OSError):
    """Another process holds this study's record, or its folder cannot be locked."""


class StudyReplaced(ValueError):
    """A newer study took this one's place while the caller was working."""


def workspace_root() -> Path:
    """The Zing workspace directory (not created by this call).

    Resolution order: use_workspace() context override, then ZING_HOME,
    then ``~/.zing``.
    """
    ctx = _WORKSPACE_OVERRIDE.get()
    if ctx:
        return Path(ctx).expanduser()
    override = os.environ.get(ENV_VAR, "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".zing"


def resolve_workspace(root: Path | None = None) -> Path:
    """Resolve a CLI/MCP workspace once, before passing it to inner code.

    Pin the result with use_workspace() or pass it to the engine's
    workspace argument. Nested boundaries reuse an already pinned absolute
    root. Storage accessors then use that path unchanged.
    """
    if root is None:
        pinned = _WORKSPACE_OVERRIDE.get()
        if pinned is not None and Path(pinned).is_absolute():
            return Path(pinned)
    return (root if root is not None else workspace_root()).expanduser().resolve()


@contextmanager
def use_workspace(root: Path | str) -> Iterator[Path]:
    """Pin the workspace for the current thread/context (F-15).

    Thread-safe replacement for mutating ZING_HOME: other threads and the
    enclosing context are unaffected. Nests; restores on exit.
    """
    token = _WORKSPACE_OVERRIDE.set(str(root))
    try:
        yield Path(root)
    finally:
        _WORKSPACE_OVERRIDE.reset(token)


def breakdowns_root() -> Path:
    return workspace_root() / "breakdowns"


def profiles_root() -> Path:
    return workspace_root() / "profiles"


def _validate_name(name: str, root: Path, kind: str) -> str:
    """Shared name validator (F-02, SECURITY): slugs and profile names.

    Names are storage-owned, never paths. MCP tool arguments are
    AI-generated and may be influenced by untrusted video text, so every
    public name boundary must reject anything that could resolve outside
    its ``root``. Raises :class:`SlugError` (a ``ValueError``) unless
    ``name`` matches the slug contract AND ``root/name`` resolves strictly
    inside ``root``. Returns the name unchanged on success.
    """
    if not isinstance(name, str):
        raise SlugError(f"{kind} must be a string, got {type(name).__name__}")
    if not name.strip():
        raise SlugError(f"{kind} must not be empty")
    if len(name) > SLUG_MAX_LEN:
        raise SlugError(
            f"{kind} is too long ({len(name)} chars, max {SLUG_MAX_LEN})"
        )
    if "/" in name or "\\" in name:
        raise SlugError(f"{kind} must not contain path separators: {name!r}")
    if "." in name:
        # covers '.', '..', '..\\..'-style segments and hidden/dotted names;
        # slug_for() never emits a dot
        raise SlugError(f"{kind} must not contain '.': {name!r}")
    if (
        PurePosixPath(name).is_absolute()
        or PureWindowsPath(name).is_absolute()
        or PureWindowsPath(name).drive
    ):
        raise SlugError(f"{kind} must not be an absolute or drive path: {name!r}")
    if not _SLUG_RE.fullmatch(name):
        raise SlugError(
            f"{kind} {name!r} is outside the naming contract (lowercase "
            "letters, digits, and hyphens, starting with a letter or digit)"
        )
    # Belt and braces: even a contract-shaped name must land inside the
    # workspace once the filesystem has its say (symlinks, junctions, …).
    try:
        resolved = (root / name).resolve()
        resolved.relative_to(root.resolve())
    except ValueError:
        raise SlugError(
            f"{kind} {name!r} resolves outside its workspace directory"
        ) from None
    except OSError as e:
        raise SlugError(f"{kind} {name!r} cannot be resolved: {e}") from None
    return name


def validate_slug(slug: str) -> str:
    """The canonical breakdown-slug validator (F-02, SECURITY)."""
    return _validate_name(slug, breakdowns_root(), "slug")


def validate_profile_name(name: str) -> str:
    """Profile names follow the slug contract (S2: 'validate profile names
    like slugs') and must resolve inside profiles_root()."""
    return _validate_name(name, profiles_root(), "profile name")


def breakdown_dir(slug: str) -> Path:
    """The directory for ``slug``. Validates the slug (see ``validate_slug``);
    every path this module hands out funnels through here."""
    validate_slug(slug)
    return breakdowns_root() / slug


# ---------------------------------------------------------------------------
# Slugs
# ---------------------------------------------------------------------------

def _sanitize(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text[:_SLUG_MAX].strip("-") or "video"


def _hash8(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:8]


def _file_slug(path: Path) -> str:
    stem = _sanitize(path.stem)
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            head = f.read(1024 * 1024)
        digest = _hash8(head + str(size).encode())
    except OSError:
        # Unreadable/missing file: still deterministic, keyed on the name.
        digest = _hash8(str(path.name).encode())
    return f"{stem}-{digest}"


def _url_identity(url: str) -> tuple[str, str] | None:
    """(platform, id exactly as the platform wrote it) for a recognized URL."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    host = parsed.netloc.lower().removeprefix("www.")
    parts = [p for p in parsed.path.split("/") if p]

    def on(domain: str) -> bool:  # the site or a subdomain, not a name that merely ends the same
        return host == domain or host.endswith("." + domain)

    if on("tiktok.com"):
        if "video" in parts:
            i = parts.index("video")
            if i + 1 < len(parts):
                return "tiktok", parts[i + 1]
        if parts:  # vm.tiktok.com/<code> short links
            return "tiktok", parts[-1]
    elif host in ("youtu.be",) and parts:
        return "youtube", parts[0]
    elif on("youtube.com"):
        if parts and parts[0] in ("shorts", "embed", "live") and len(parts) > 1:
            return "youtube", parts[1]
        vid = parse_qs(parsed.query).get("v", [""])[0]
        if vid:
            return "youtube", vid
    elif on("instagram.com"):
        if parts and parts[0] in ("reel", "reels", "p", "tv") and len(parts) > 1:
            return "instagram", parts[1]
    elif on("x.com") or on("twitter.com"):
        # /user/status/<id>, /i/status/<id> — same status id must map to
        # the same slug whether shared as x.com or twitter.com.
        if "status" in parts:
            i = parts.index("status")
            if i + 1 < len(parts):
                return "x", parts[i + 1]
    return None


def slug_for(url_or_path: str) -> str:
    """Deterministic slug for a video source (URL or local file path).

    URLs map to ``<platform>-<video id>`` when the id is recognizable
    (tiktok, youtube incl. shorts/youtu.be, instagram reel/post), else
    ``<domain>-<url hash>``. Local files map to ``<stem>-<content hash>``
    so the same file re-studied lands in the same place.
    """
    s = url_or_path.strip()
    parsed = urlparse(s)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        identity = _url_identity(s)
        if identity is not None:
            return f"{identity[0]}-{_sanitize(identity[1])}"
        host = parsed.netloc.lower().removeprefix("www.")
        domain = _sanitize(host.split(":")[0])
        return f"{domain}-{_hash8(s.encode())}"

    return _file_slug(Path(s))


# ---------------------------------------------------------------------------
# Media placement
# ---------------------------------------------------------------------------

GENERATIONS = "gen"
DERIVED = "derived"
SOURCE_RECORD = "source.json"  # a kept download that later trims are cut from
_GENERATION_RE = re.compile(r"[0-9a-f]{8}")


def new_generation(slug: str) -> Path:
    """Create and return a private folder for one study run. Never reused."""
    root = breakdown_dir(slug) / GENERATIONS
    root.mkdir(parents=True, exist_ok=True)
    while True:
        folder = root / secrets.token_hex(4)
        try:
            folder.mkdir()
            return folder
        except FileExistsError:
            continue


def generation_of(record: Breakdown | dict[str, Any]) -> str | None:
    """The run a stored record describes; None for studies made before runs
    had their own folder. A damaged marker is an error, never "old"."""
    provenance = record.get("provenance") if isinstance(record, dict) else record.provenance
    marker = provenance.get("study_media") if isinstance(provenance, dict) else None
    if marker is None:
        return None
    generation = marker.get("generation") if isinstance(marker, dict) else None
    if not isinstance(generation, str) or not _GENERATION_RE.fullmatch(generation):
        raise ValueError("breakdown.json has a damaged study_media section - study the video again")
    return generation


def study_folder(folder: Path, record: Breakdown | dict[str, Any]) -> Path:
    """Where the files measured with ``record`` live, given its study folder."""
    generation = generation_of(record)
    return folder / GENERATIONS / generation if generation else folder


def _recorded_file(folder: Path, name: Any, size: Any) -> Path | None:
    """The file a record names, or None when it is gone or another size.

    Also None for an in-place local study: that file is the user's original,
    not Zing's copy, and must never be linked or reused as a cache."""
    if not isinstance(name, str) or not name or Path(name).is_absolute():
        return None
    path = folder / name
    try:
        return path if path.is_file() and path.stat().st_size == size else None
    except OSError:
        return None


def _still_the_video(path: Path | None, marker: dict[str, Any]) -> Path | None:
    """``path`` if it still holds the recorded bytes. Size and date settle it
    for an untouched file; a changed date (a moved library) costs one read."""
    try:
        if path is None or not path.is_file():
            return None
        found = path.stat()
        if found.st_size != marker.get("byte_length"):
            return None
        if found.st_mtime_ns == marker.get("mtime_ns") or "sha256" not in marker:
            return path
        return path if _sha256(path) == marker["sha256"] else None
    except OSError:
        return None


def study_media(slug: str, b: Breakdown) -> Path | None:
    """The video ``b`` was measured from, or None if it is gone or changed."""
    return _media_of(breakdown_dir(slug), b)


def _media_of(folder: Path, b: Breakdown) -> Path | None:
    if generation_of(b) is None:
        return _root_media(folder, b.meta.media_path)
    marker = b.provenance["study_media"]
    return _still_the_video(_recorded_file(folder, b.meta.media_path, marker.get("byte_length")), marker)


@dataclass(frozen=True)
class StudySnapshot:
    """One run of one study, opened once: its record and where its files are.

    A run's files are never changed or removed by a later study, so every
    answer built from one snapshot describes one video.
    """
    path: Path              # breakdowns/<slug>/breakdown.json
    record: dict[str, Any]  # breakdown.json as it was read
    breakdown: Breakdown
    generation: str | None  # None: made before runs had their own folder
    sha256: str             # of the record as it was read

    @property
    def slug(self) -> str:
        return self.folder.name

    @property
    def folder(self) -> Path:
        return self.path.parent

    @property
    def run_folder(self) -> Path:
        return study_folder(self.folder, self.breakdown)

    @property
    def derived(self) -> Path:
        """Where files measured from this study later belong (may not exist yet)."""
        return self.folder / DERIVED / (self.generation or "legacy")

    @property
    def geometry(self) -> Path | None:
        """The text boxes measured with this record, if it has any."""
        path = self.run_folder / "caption-geometry.json"
        return path if path.is_file() else None

    @property
    def media(self) -> Path | None:
        """Zing's own copy of the studied video, or None if gone or changed."""
        return _media_of(self.folder, self.breakdown)

    @property
    def source_video(self) -> Path | None:
        """The studied video, also when it is the user's original (a study
        made with ZING_LOCAL_MEDIA_IN_PLACE). To read, never to keep or link."""
        if (media := self.media) is not None:
            return media
        named = Path(self.breakdown.meta.media_path)
        if not self.breakdown.meta.media_path or not named.is_absolute():
            return None
        if self.generation is None:
            return named if named.is_file() else None
        return _still_the_video(named, self.breakdown.provenance["study_media"])


def open_study(slug: str, generation: str | None = None) -> StudySnapshot:
    """Open the current study of ``slug``, or the run ``generation`` of it.

    Raises FileNotFoundError when there is no study, StudyReplaced when that
    run is not one a reader could have opened.
    """
    return open_record(breakdown_dir(validate_slug(slug)) / "breakdown.json", generation)


def open_record(path: Path | str, generation: str | None = None) -> StudySnapshot:
    """``open_study`` for a breakdown.json named by its path."""
    path = Path(path)
    folder = path.parent
    if folder.parent.name == GENERATIONS and _GENERATION_RE.fullmatch(folder.name):
        folder, generation = folder.parent.parent, generation or folder.name  # a kept earlier run
        path = folder / path.name
    if generation is not None and not _GENERATION_RE.fullmatch(str(generation)):
        raise ValueError(f"not a study run: {generation!r}")
    raw, problem = _read_bytes(path), None
    if raw is None and generation is None:
        raise FileNotFoundError(f"no breakdown for slug '{folder.name}' (looked in {path})")
    try:
        record = _record_from(raw, path.name) if raw is not None else {}
        current = generation_of(record)
    except ValueError as exc:
        if generation is None:
            raise
        problem, current = exc, None
    if generation is not None and generation != current:
        raw = _read_bytes(folder / GENERATIONS / generation / path.name)
        if raw is None:
            if problem is not None:
                raise problem
            raise StudyReplaced(f"'{folder.name}' was studied again; its earlier study {generation} cannot be opened")
        record = _record_from(raw, path.name)
        if generation_of(record) != generation:
            raise ValueError(f"the kept record of study {generation} describes another study")
    return StudySnapshot(path, record, Breakdown.from_dict(record), generation_of(record),
                         hashlib.sha256(raw).hexdigest())


def media_target(slug: str, ext: str) -> Path:
    """Where media sits for a study without its own run folder (dir is
    created): ``media.<ext>``. Study runs never write here."""
    ext = ext.lstrip(".").lower() or "mp4"
    d = breakdown_dir(validate_slug(slug))
    d.mkdir(parents=True, exist_ok=True)
    return d / f"media.{ext}"


def served_view(folder: Path, record: dict[str, Any]) -> tuple[Path, dict[str, Any]]:
    """(base folder, record) with the record's paths relative to that base.

    ``base / "frames"`` is then this study's own frames folder, for new and
    old studies alike. ``record`` is a Breakdown dict and is changed in place.
    """
    generation = generation_of(record)
    if generation is None:
        return folder, record
    prefix = f"{GENERATIONS}/{generation}/"
    record["meta"]["media_path"] = record["meta"]["media_path"].removeprefix(prefix)
    for shot in record.get("shots", []):
        shot["keyframe"] = shot["keyframe"].removeprefix(prefix)
    geometry = record["provenance"].get("caption_geometry")
    if isinstance(geometry, dict) and isinstance(geometry.get("file"), str):
        geometry["file"] = geometry["file"].removeprefix(prefix)
    return study_folder(folder, record), record


def _root_media(d: Path, named: Any = "") -> Path | None:
    """Media of a study without a run folder: the file its record names, else
    the first ``media.*`` beside it."""
    if not d.is_dir():
        return None
    if isinstance(named, str) and named and not Path(named).is_absolute() and (d / named).is_file():
        return d / named
    for p in sorted(d.iterdir()):
        if p.is_file() and p.stem == "media" and p.suffix.lower() in _MEDIA_EXTS:
            return p
    return None


def find_media(slug: str, source_url: str | None = None) -> Path | None:
    """The current media file for ``slug``, or None if absent.

    Callers that already loaded the breakdown use ``study_media`` so both
    come from the same record. With ``source_url``, refuse a record of another
    video: the check and the file then come from one read of one record.
    """
    d = breakdown_dir(validate_slug(slug))
    try:
        record = _read_record(d)
        kept = _read_record(d, SOURCE_RECORD) if record is None else None
    except ValueError:
        # Unreadable record: a study with run folders cannot say which is current.
        return None if (d / GENERATIONS).is_dir() else _root_media(d)
    if source_url:
        refuse_other_source(slug, source_url, record or kept or {})
    try:
        if record is not None and generation_of(record) is not None:
            marker = record["provenance"]["study_media"]
            return _still_the_video(_recorded_file(d, record.get("meta", {}).get("media_path"),
                                                   marker.get("byte_length")), marker)
    except ValueError:  # a damaged run marker
        return None
    if kept is not None:
        return _still_the_video(_recorded_file(d, kept.get("file"), kept.get("byte_length")), kept)
    meta = (record or {}).get("meta")
    return _root_media(d, meta.get("media_path") if isinstance(meta, dict) else "")


def resolve_relpath(slug: str, rel: str) -> Path:
    """Absolute path for a breakdown-relative path (media_path, keyframes).

    The contract stores paths relative to the breakdown's own directory so a
    breakdown folder survives being moved or synced; this is the one place
    that joins them back. Absolute inputs pass through unchanged.
    """
    p = Path(rel)
    if p.is_absolute():
        return p
    return breakdown_dir(slug) / p


# ---------------------------------------------------------------------------
# Study job status (status.json in the slug dir)
# ---------------------------------------------------------------------------
# Binding B#2 ruling (2026-07-18): study runs as a background job; state
# lives ON DISK so a crashed helper leaves honest state, never an
# in-memory-only lie. States: running | done | failed.

def _replace(source, target, attempts: int = 50):
    for attempt in range(attempts):
        try:
            os.replace(source, target)
            return
        except PermissionError:                      # Windows readers may briefly hold the old file open
            if attempt == attempts - 1:
                raise
            time.sleep(min(0.002 * (1 + attempt // 50), 0.05))


def _write_atomic(path: Path, data: str | bytes, *, patient: bool = False, flush: bool = False) -> None:
    import tempfile
    mode, encoding = ("wb", None) if isinstance(data, bytes) else ("w", "utf-8")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode=mode, encoding=encoding, dir=path.parent,
                                         suffix=".part", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
            if flush:
                stream.flush()
                os.fsync(stream.fileno())
        if patient:
            _replace(temporary, path, 700)          # about 10 s of retries
        else:
            _replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _copy_backup(source: Path, backup: Path) -> None:
    backup.unlink(missing_ok=True)  # a symlinked backup is replaced, never written through
    shutil.copyfile(source, backup)


@contextmanager
def file_lock(path: Path, busy: str, *, wait_s: float, required: bool = True) -> Iterator[None]:
    """Hold an operating-system lock on ``path``, across processes and threads.

    Released when the holder exits or is killed. Raises StudyBusy(``busy``)
    after ``wait_s``. With ``required=False``, storage that has no file locks
    is used without one instead of refused.
    """
    from myzing.model_fetch import _try_lock, _unlock

    path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + wait_s
    with path.open("a+b") as stream:
        while not (held := _try_lock(stream)):
            if held is None and not required:
                break
            if time.monotonic() >= deadline:
                raise StudyBusy(busy)
            time.sleep(0.01)
        try:
            yield
        finally:
            if held:
                _unlock(stream)


_STATUS_THREADS = threading.Lock()  # still keeps this process's writes apart where files cannot be locked


def change_status_at(d: Path, change: Callable[[dict[str, Any]], dict[str, Any] | None]) -> dict[str, Any]:
    """Read ``d/status.json``, merge in what ``change(current)`` returns and
    save, as one step for every thread and process. None changes nothing.
    Returns the status as it now stands.
    """
    with _STATUS_THREADS, file_lock(
            d / ".status.lock", f"the job status in {d.name} is held by another process; try again",
            wait_s=10.0, required=False):
        try:
            current = _read_record(d, "status.json") or {}
        except ValueError:
            current = {}  # damaged: the next write replaces it
        fields = change(dict(current))
        if fields is None:
            return current
        current.update(fields)
        _save_status(d, current)
        return current


def start_status_at(d: Path, *, unless: Callable[[dict[str, Any]], bool] = lambda current: False,
                    **fields: Any) -> tuple[str | None, dict[str, Any]]:
    """Make a new job the owner of ``d/status.json``: (its id, the status).

    The id is None, and nothing changed, when ``unless(current)`` says the job
    already there is live. Two processes cannot both get an id for that job.
    """
    job_id = secrets.token_hex(8)
    status = change_status_at(d, lambda current: None if unless(current) else {**fields, "job_id": job_id})
    return (job_id if status.get("job_id") == job_id else None), status


def write_status_at(d: Path, job_id: str | None = None, **fields: Any) -> Path:
    """Merge fields into ``d/status.json`` (created if absent) — the
    generic on-disk job state used by study AND render jobs (S4).

    With ``job_id``, only while that job still owns the file: a worker that
    was given up on and replaced cannot report over the newer job.
    """
    change_status_at(d, lambda current: None if job_id and current.get("job_id") != job_id else fields)
    return d / "status.json"


def _save_status(d: Path, status: dict[str, Any]) -> None:
    """Replace ``d/status.json``.

    ATOMIC (main-red regression, 2026-07-19): ``write_text`` truncates
    before writing, so a concurrent reader could observe a torn file and
    treat the job as having no status at all (the D-4 retry loop made
    that window hittable in CI). Temp-file + ``os.replace`` means readers
    see either the old state or the new — never a partial one.
    """
    path = d / "status.json"
    payload = json.dumps(status, ensure_ascii=False, indent=2) + "\n"
    import tempfile

    handle, tmp_name = tempfile.mkstemp(
        prefix=".status-", suffix=".json", dir=d
    )
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as f:
            f.write(payload)
        _replace(tmp_name, path)
    except OSError:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def read_status_at(d: Path, *, filename: str = "status.json") -> dict[str, Any] | None:
    """``d/status.json`` as a dict, or None when genuinely absent.

    Transient failures retry briefly (main-red regression, 2026-07-19):
    on Windows, opening the file during a concurrent ``os.replace`` can
    raise a sharing violation — that means "being updated", not "gone",
    and answering None there is how per-slug error detail once vanished
    from a failure report. FileNotFoundError stays an immediate None.
    """
    import time as _time

    path = d / filename
    for attempt in range(20):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            if attempt == 19:
                return None  # honestly unreadable after ~40ms of trying
            _time.sleep(0.002)
    return None


def write_status(slug: str, **fields: Any) -> Path:
    """Merge fields into the slug's status.json (created if absent)."""
    return write_status_at(breakdown_dir(slug), **fields)


def read_status(slug: str) -> dict[str, Any] | None:
    """The slug's study status, or None when absent/unreadable."""
    return read_status_at(breakdown_dir(slug))


def renders_root() -> Path:
    return workspace_root() / "renders"


def render_dir(render_id: str) -> Path:
    """The directory for one render job (validated like a slug)."""
    _validate_name(render_id, renders_root(), "render id")
    return renders_root() / render_id


# ---------------------------------------------------------------------------
# Breakdown persistence
# ---------------------------------------------------------------------------

LOCK_WAIT_S = 30.0
_LOCKS_WORK: set[str] = set()  # workspaces where a second handle was refused


@contextmanager
def record_lock(slug: str) -> Iterator[Path]:
    """Hold the one writer lock on a study's record, across processes.

    The operating system releases it when the holder exits or is killed.
    Held for a load, a change and a replace; a commit also re-reads its
    video. Never held while downloading, measuring or calling a peer.
    """
    from myzing.model_fetch import _try_lock, _unlock

    d = breakdown_dir(slug)
    path = d / ".commit.lock"
    busy = (f"study '{slug}' is being saved by another process, or its folder does not support "
            "file locks; nothing was changed - try again, and keep the Zing workspace on a local disk")
    with file_lock(path, busy, wait_s=LOCK_WAIT_S):
        root = str(breakdowns_root())
        if root not in _LOCKS_WORK:
            with path.open("a+b") as second:
                if _try_lock(second):
                    _unlock(second)
                    raise StudyBusy(
                        f"{root} is on storage that ignores file locks, so two Zing processes could "
                        "overwrite each other; nothing was changed - use a workspace on a local disk"
                    )
            _LOCKS_WORK.add(root)
        yield d


def _read_record(d: Path, name: str = "breakdown.json") -> dict[str, Any] | None:
    """A stored record as a dict, or None when there is none.

    Raises ValueError for a damaged file and OSError for one that stays
    unreadable, so neither is ever mistaken for "no study here".
    """
    raw = _read_bytes(d / name)
    return None if raw is None else _record_from(raw, name)


READ_WAIT_S = 5.0


def _read_bytes(path: Path) -> bytes | None:
    """The file's bytes, None when it is absent. Windows refuses to open a
    file that is being replaced or scanned, so that is retried for a while."""
    deadline, pause = time.monotonic() + READ_WAIT_S, 0.002
    while True:
        try:
            return path.read_bytes()
        except (FileNotFoundError, NotADirectoryError):
            return None
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(pause)
            pause = min(pause * 1.5, 0.05)


def _record_from(raw: bytes, name: str) -> dict[str, Any]:
    data = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"{name} is not a JSON object")
    return data


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def refuse_other_source(slug: str, source_url: str, record: dict[str, Any] | None = None) -> None:
    """Two URLs can share a folder: YouTube ids differ by letter case, folder
    names do not. Refuse the second instead of replacing the first study."""
    mine = _url_identity(source_url)
    if mine is None:
        return
    if record is None:
        try:
            d = breakdown_dir(slug)
            record = _read_record(d) or _read_record(d, SOURCE_RECORD)
        except ValueError:
            return  # damaged: it names no source to protect
    meta = (record or {}).get("meta")
    stored = meta.get("source_url") if isinstance(meta, dict) else (record or {}).get("source_url")
    other = _url_identity(stored) if isinstance(stored, str) else None
    if other is not None and other[0] == mine[0] and other != mine:
        raise ValueError(
            f"source_conflict: '{slug}' already holds a study of {stored}, a different video whose id "
            "gives the same folder name. That study is unchanged; study this one in another --workspace"
        )


def flush_media(media: Path) -> None:
    """Push a run's new video to disk, or raise OSError. Only before another
    run can find the file: a shared video is never opened for writing."""
    if media.stat().st_nlink <= 1:
        _flush(media)


def _flush(path: Path) -> None:
    """fsync one of this run's own files. A disk that reports it could not keep
    the bytes stops the study; a filesystem without fsync does not."""
    mode = path.stat().st_mode
    if not mode & stat.S_IWUSR:  # copied from a read-only original
        path.chmod(mode | stat.S_IWUSR)
    with path.open("rb+") as stream:
        try:
            os.fsync(stream.fileno())
        except OSError as exc:
            if exc.errno not in (errno.EINVAL, errno.ENOSYS, errno.ENOTSUP):
                raise OSError(exc.errno, f"could not save {path.name} to disk ({exc.strerror or exc}); "
                              "any earlier study is unchanged", str(path)) from exc


def publish_source(slug: str, source_url: str, media: Path) -> None:
    """Make a finished download the one later runs of ``source_url`` reuse."""
    flush_media(media)
    with record_lock(slug) as d:
        refuse_other_source(slug, source_url)
        record = {"schema": 1, "source_url": source_url, "file": media.relative_to(d).as_posix(),
                  "byte_length": media.stat().st_size}
        _write_atomic(d / SOURCE_RECORD, json.dumps(record, indent=2) + "\n", flush=True)


def _check_run(d: Path, record: dict[str, Any]) -> None:
    """Every file the record names exists in its own run folder, and the
    video still has the bytes that were measured (and that ingest played)."""
    meta = record["meta"]
    if not (meta["duration"] > 0 and meta["width"] > 0 and meta["height"] > 0):
        raise ValueError("the studied video has no measurable length or picture size")
    folder = study_folder(d, record)
    media, marker = record["meta"]["media_path"], record["provenance"]["study_media"]
    if marker.get("external"):
        path = Path(media) if Path(media).is_file() else None
    else:
        path = _recorded_file(d, media, marker.get("byte_length"))
    if path is None or (path.parent != folder and not marker.get("external")):
        raise ValueError("the studied video is missing or changed size during the study")
    if _sha256(path) != marker.get("sha256"):
        raise ValueError("the studied video changed during the study; wait for writes to finish and study it again")
    named = [shot["keyframe"] for shot in record["shots"] if shot.get("keyframe")]
    if "caption_geometry" in record["provenance"]:
        named.append((folder / "caption-geometry.json").relative_to(d).as_posix())
    for name in named:
        if not (d / name).is_file() or folder not in (d / name).parents:
            raise ValueError(f"a file this study names is missing: {name}")


def _flush_folder(folder: Path, media: str) -> None:
    """Push the run's files to disk before a record names them. The video is
    left out: ingest flushed it, and other runs may share it now."""
    for path in folder.rglob("*"):
        if path.is_file() and path.name != media:
            _flush(path)


def place_in_generation(b: Breakdown, folder: Path) -> None:
    """Point a finished run's relative paths at its own folder."""
    prefix = f"{GENERATIONS}/{folder.name}/"
    if not Path(b.meta.media_path).is_absolute():
        b.meta.media_path = prefix + b.meta.media_path
    for shot in b.shots:
        if shot.keyframe:
            shot.keyframe = prefix + shot.keyframe
    if isinstance(geometry := b.provenance.get("caption_geometry"), dict) and geometry.get("file"):
        geometry["file"] = prefix + geometry["file"]


def commit_study(b: Breakdown, slug: str, markdown: str) -> Path:
    """Make a finished run (see ``new_generation``) the current study.

    Replacing breakdown.json is the only step that changes what readers see.
    If anything raises before or during it, the earlier study is untouched.
    Nothing after it can fail the study or remove a file.
    """
    slug = validate_slug(slug)
    folder = study_folder(breakdown_dir(slug), b)
    (folder / "breakdown.md").write_text(markdown, encoding="utf-8")
    _flush_folder(folder, b.provenance["study_media"]["file"])
    with record_lock(slug) as d:
        json_path = d / "breakdown.json"
        try:
            prior = _read_record(d)
            damaged = False
        except ValueError:
            prior, damaged = None, True
        if prior is not None:
            refuse_other_source(slug, b.meta.source_url, prior)
            _carry_judgment(b, prior)
        payload = b.to_json(indent=2) + "\n"
        _check_run(d, json.loads(payload))
        if damaged:
            shutil.copyfile(json_path, d / f"breakdown.json.damaged-{folder.name}")
        elif prior is not None:
            _keep_record(d, json_path, prior)
            _copy_backup(json_path, d / "breakdown.json.bak")
        _write_atomic(json_path, payload, patient=True, flush=True)
        try:
            _write_atomic(d / "breakdown.md", markdown)
        except OSError as exc:
            b.warnings.append(f"study saved, but the breakdown.md copy could not be updated: {exc}; "
                              f"read {GENERATIONS}/{folder.name}/breakdown.md")
    return d


def _keep_record(d: Path, json_path: Path, prior: dict[str, Any]) -> None:
    """Leave the record that is about to be replaced in its own run's folder,
    where work that started with that run can still open it. Written once it
    stops changing, and before the new record is visible."""
    try:
        generation = generation_of(prior)
    except ValueError:
        return  # damaged marker: no reader could have opened it
    if generation is not None and (d / GENERATIONS / generation).is_dir():
        _write_atomic(d / GENERATIONS / generation / json_path.name, json_path.read_bytes(), flush=True)


def _carry_notes(b: Breakdown, prior: dict[str, Any], earlier: str) -> None:
    """Notes other Zing features added to the earlier study: which project
    reference it was, and its Uoink receipt. They describe one video, so they
    stay in place only when this run studied the same bytes; otherwise they
    are kept as history. Both say which run they were written about."""
    provenance = prior.get("provenance") if isinstance(prior.get("provenance"), dict) else {}
    if provenance.get("note_history"):
        b.provenance["note_history"] = list(provenance["note_history"])
    studied = (b.provenance.get("study_media") or {}).get("sha256")
    before = provenance.get("study_media") if isinstance(provenance.get("study_media"), dict) else {}
    origins = provenance.get("note_origin") if isinstance(provenance.get("note_origin"), dict) else {}
    for name in ("project_reference", "engagement"):
        note = provenance.get(name)
        if not isinstance(note, dict) or note == b.provenance.get(name):
            continue
        origin = origins.get(name, earlier)
        if name not in b.provenance and studied and studied in (before.get("sha256"), note.get("sha256")):
            b.provenance[name] = note
            b.provenance.setdefault("note_origin", {})[name] = origin
        else:
            b.provenance.setdefault("note_history", []).append({"generation": origin, name: note})


def _carry_judgment(b: Breakdown, prior: dict[str, Any]) -> None:
    """Judgment is the user's AI's work; a re-study keeps it and says which
    run it was written about."""
    provenance = prior.get("provenance") if isinstance(prior.get("provenance"), dict) else {}
    try:
        earlier = generation_of(prior) or "legacy"
    except ValueError:
        earlier = "unknown"
    _carry_notes(b, prior, earlier)
    if provenance.get("judgment_history"):
        b.provenance["judgment_history"] = provenance["judgment_history"]
    if b.judgment or not isinstance(prior.get("judgment"), dict) or not prior["judgment"]:
        return
    b.judgment = prior["judgment"]
    known = provenance.get("judgment_origin")
    known = known if isinstance(known, dict) else {}
    b.provenance["judgment_origin"] = {
        section: known.get(section, {"generation": earlier, "bound": False}) for section in b.judgment}


def save_breakdown(
    b: Breakdown, slug: str | None = None, markdown: str | None = None
) -> Path:
    """Write a whole Breakdown that has no run folder; returns its directory.

    For records made without the study engine (fixtures, seeded examples).
    The engine uses ``commit_study``; everything else that touches a stored
    study uses ``annotate_study`` or ``save_judgment``.

    - ``slug`` defaults to ``slug_for(meta.source_url)``; an explicit slug
      is caller input and gets the full ``validate_slug`` treatment.
    - If a previous breakdown.json exists it is kept as breakdown.json.bak,
      and its ``judgment`` is carried forward when ``b.judgment`` is empty.
    - ``markdown``, when given, is written as breakdown.md.
    """
    slug = validate_slug(slug) if slug else slug_for(b.meta.source_url)
    with record_lock(slug) as d:
        _save_whole(d, b, markdown)
    return d


def _save_whole(d: Path, b: Breakdown, markdown: str | None = None) -> str:
    json_path = d / "breakdown.json"
    if json_path.exists():
        if not b.judgment:
            try:
                prior = json.loads(json_path.read_text(encoding="utf-8"))
                if prior.get("judgment"):
                    b.judgment = prior["judgment"]
            except (OSError, ValueError):
                pass  # corrupt prior file: nothing to preserve
        _copy_backup(json_path, d / "breakdown.json.bak")

    written = _write_breakdown_json(d, b)
    if markdown is not None:
        _write_atomic(d / "breakdown.md", markdown)
    return written


def _write_breakdown_json(d: Path, b: Breakdown) -> str:
    """Serialize breakdown.json; returns the sha256 of the file it wrote."""
    payload = (b.to_json(indent=2) + "\n").encode("utf-8")
    _write_atomic(d / "breakdown.json", payload)
    return hashlib.sha256(payload).hexdigest()


def load_breakdown(slug: str) -> Breakdown:
    """Load a stored Breakdown. Raises FileNotFoundError with the looked-up
    path when the slug has no breakdown (the caller turns this into an
    actionable message)."""
    return open_study(slug).breakdown


def annotate_study(slug: str, b: Breakdown, **provenance: Any) -> str:
    """Add provenance to the stored study that ``b`` came from; returns the
    sha256 of the breakdown.json it wrote.

    Only these fields change, on the record as it is now, so a judgment saved
    meanwhile survives. Raises StudyReplaced if a newer study is current: a
    note about one video never lands on another.
    """
    b.provenance.update(provenance)
    with record_lock(slug) as d:
        try:
            stored = _read_record(d)
            newest = generation_of(stored) if stored else None
        except ValueError:
            stored = newest = None
        if generation_of(b) is None and newest is None:  # not from the engine: no run to match
            if stored and stored.get("judgment"):        # saved since ``b`` was loaded, or the same
                b.judgment = stored["judgment"]
            return _save_whole(d, b)
        if generation_of(b) != newest:
            raise StudyReplaced(f"'{slug}' was studied again meanwhile; the newer study is unchanged")
        current = Breakdown.from_dict(stored)
        current.provenance.update(provenance)
        origins = current.provenance.get("note_origin")
        if isinstance(origins, dict):  # a note written now is about this run
            current.provenance["note_origin"] = {k: v for k, v in origins.items() if k not in provenance}
        return _write_breakdown_json(d, current)


def save_judgment(slug: str, judgment: dict[str, Any], generation: str | None = None,
                  then: Callable[[Path, Breakdown], None] | None = None) -> Breakdown:
    """Merge judgment into a stored Breakdown and persist it.

    Top-level keys are sections; each provided section replaces the stored
    one wholesale (no deep merge — deep merges rot silently). Returns the
    updated Breakdown.

    ``generation`` names the run the judgment is about. If a re-study has
    replaced that run, the judgment goes to ``provenance.judgment_history``
    instead of becoming advice about the new video.

    ``then(folder, breakdown)`` runs after the save and before any other
    writer, for a file that must match the judgment it was made from.
    """
    if not isinstance(judgment, dict):
        raise TypeError(f"judgment must be a dict of sections, got {type(judgment).__name__}")
    validate_slug(slug)
    load_breakdown(slug)  # an unknown slug must not create a folder
    with record_lock(slug) as d:
        b = load_breakdown(slug)
        current = generation_of(b)
        if generation and generation != current:
            b.provenance.setdefault("judgment_history", []).append(
                {"generation": generation, "judgment": judgment})
        else:
            b.judgment.update(judgment)
            if current:
                b.provenance.setdefault("judgment_origin", {}).update(
                    {section: {"generation": current, "bound": bool(generation)} for section in judgment})
        _write_breakdown_json(d, b)
        if then is not None:
            then(d, b)
    return b


def retained_runs() -> tuple[int, int]:
    """(folders, bytes) of study runs that no current record names: earlier
    studies, and runs that failed or were killed, with what was measured from
    them later. Bytes shared with a current study through a hard link are not
    counted."""
    kept: dict[tuple[int, int], int] = {}
    current: set[tuple[int, int]] = set()
    folders = 0
    for d in sorted(breakdowns_root().glob("*")):
        root = d / GENERATIONS
        if not root.is_dir():
            continue
        named = None
        try:
            if (record := _read_record(d)) is not None:
                named = generation_of(record)
            elif (kept_source := _read_record(d, SOURCE_RECORD)) is not None:
                named = PurePosixPath(str(kept_source.get("file"))).parent.name
        except (OSError, ValueError):
            pass
        for folder in root.iterdir():
            folders += folder.name != named
        for path in [*root.rglob("*"), *(d / DERIVED).rglob("*")]:
            try:
                if not path.is_file():
                    continue
                found = path.stat()
            except OSError:
                continue
            if path.relative_to(d).parts[1] == (named or "legacy"):
                current.add((found.st_dev, found.st_ino))
            else:
                kept[found.st_dev, found.st_ino] = found.st_size
    return folders, sum(size for identity, size in kept.items() if identity not in current)


def list_breakdowns() -> list[dict[str, Any]]:
    """Index of stored breakdowns, one summary dict per slug, sorted by slug.

    Never raises on a bad entry: a directory whose breakdown.json is
    missing or corrupt yields ``{"slug": ..., "error": ...}`` so callers
    (MCP, CLI) can report it honestly instead of hiding the whole index.
    """
    root = breakdowns_root()
    if not root.is_dir():
        return []
    index: list[dict[str, Any]] = []
    for d in sorted(root.iterdir()):
        if not d.is_dir():
            continue
        try:
            validate_slug(d.name)
        except SlugError as e:
            # a hand-made or foreign directory: report it, never serve it
            index.append({"slug": d.name, "error": f"invalid slug: {e}"})
            continue
        json_path = d / "breakdown.json"
        if not json_path.is_file():
            status = read_status(d.name)
            if status and status.get("state") in ("running", "failed"):
                entry: dict[str, Any] = {"slug": d.name, "study": status["state"]}
                if status.get("phase"):
                    entry["phase"] = status["phase"]
                if status.get("error"):
                    entry["error"] = status["error"]
                index.append(entry)
            else:
                index.append({"slug": d.name, "error": "no breakdown.json"})
            continue
        try:
            raw = _read_record(d) or {}
            meta = raw.get("meta", {})
            media = (_recorded_file(d, meta.get("media_path"), raw["provenance"]["study_media"].get("byte_length"))
                     if generation_of(raw) else _root_media(d))
            index.append({
                "slug": d.name,
                "platform": meta.get("platform", ""),
                "title": meta.get("title", ""),
                "author": meta.get("author", ""),
                "duration": meta.get("duration", 0.0),
                "source_url": meta.get("source_url", ""),
                "shots": len(raw.get("shots", [])),
                "words": len(raw.get("words", [])),
                "has_media": media is not None,
                "judgment_sections": sorted(raw.get("judgment", {})),
            })
        except (OSError, ValueError, AttributeError, KeyError, TypeError) as e:
            index.append({"slug": d.name, "error": f"unreadable breakdown.json: {e}"})
    return index

# ---------------------------------------------------------------------------
# StyleProfile persistence (S2): profiles/<name>/profile.json
# ---------------------------------------------------------------------------

def profile_dir(name: str) -> Path:
    """The directory for profile ``name`` (validated; see
    validate_profile_name). Every profile path funnels through here."""
    validate_profile_name(name)
    return profiles_root() / name


def save_profile(p: StyleProfile) -> Path:
    """Write a StyleProfile; returns its directory. An existing
    profile.json is kept as profile.json.bak (rebuilds are expected as
    the source set grows — never silently destroy the prior aggregate)."""
    d = profile_dir(p.name)
    d.mkdir(parents=True, exist_ok=True)
    json_path = d / "profile.json"
    if json_path.exists():
        _copy_backup(json_path, d / "profile.json.bak")
    _write_atomic(json_path, p.to_json(indent=2) + "\n")
    return d


def load_profile(name: str) -> StyleProfile:
    """Load a stored StyleProfile. Raises FileNotFoundError with the
    looked-up path when absent (callers turn this into an actionable
    message)."""
    json_path = profile_dir(name) / "profile.json"
    if not json_path.is_file():
        raise FileNotFoundError(
            f"no profile named '{name}' (looked in {json_path})"
        )
    return StyleProfile.from_json(json_path.read_text(encoding="utf-8"))


def list_profiles() -> list[dict[str, Any]]:
    """Index of stored profiles, one summary per name, sorted. Corrupt
    entries yield {"name", "error"} instead of hiding the whole index."""
    root = profiles_root()
    if not root.is_dir():
        return []
    index: list[dict[str, Any]] = []
    for d in sorted(root.iterdir()):
        if not d.is_dir():
            continue
        json_path = d / "profile.json"
        if not json_path.is_file():
            index.append({"name": d.name, "error": "no profile.json"})
            continue
        try:
            raw = json.loads(json_path.read_text(encoding="utf-8"))
            index.append({
                "name": d.name,
                "genre": raw.get("genre", ""),
                "platform": raw.get("platform", ""),
                "sources": len(raw.get("source_slugs", [])),
                "unjudged_sources": len(raw.get("unjudged_source_slugs", [])),
                "judged_sections": sorted(
                    k for k in raw.get("judged", {}) if k != "_meta"
                ),
                "warnings": len(raw.get("warnings", [])),
            })
        except (OSError, ValueError, AttributeError, KeyError, TypeError) as e:
            index.append({"name": d.name, "error": f"unreadable profile.json: {e}"})
    return index
