"""Media ingest: URL or local file -> media staged in this run's own folder
plus an honest `VideoMeta`.

Storage (paths, slugs, layout) belongs to `myzing.storage` — this module
never invents paths. Every run gets a new ``gen/<id>/`` folder with one
``media.<ext>``; nothing here opens an earlier run's files for writing, so a
failed run cannot cost the user the video an earlier study kept.

Measurement-critical policy (critique A#5, binding): every downstream
timestamp assumes a constant frame rate, so sources that are VFR (common on
TikTok/IG) or in codecs the measurement stack can't decode reliably are
normalized to CFR H.264 once, here, and the normalized file REPLACES the
staged media. The re-encode is recorded as a warning — we say what we did
to the evidence.

VFR detection is two-tier (F-06): the cheap avg-vs-declared fps gate keeps
catching gross VFR, but locally-VFR H.264 (bursty frame drops on
phone/TikTok sources) can sit well under that 2% while frame-index
timestamps drift past the eval's own ±0.15s cut budget. So h264 sources
that pass the cheap gate get a per-frame PTS delta scan (ffprobe packet
timestamps, demux-only — no decode): normalize when delta variation
exceeds ``_PTS_DELTA_CV_MAX`` or worst frame-index drift exceeds
``_PTS_DRIFT_BUDGET_S``; when normalization is skipped despite measurable
drift — or the scan itself cannot run — the residual risk is recorded as
an explicit warning, never assumed away.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import math
import re
import shutil
import statistics
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from myzing import doctor, storage
from myzing.schemas import VideoMeta
from myzing.urls import has_http_scheme, is_http_url, require_public_host

from . import proc
from .proc import MediaError

# Prefer H.264 mp4 from yt-dlp: it is the one container/codec combo that
# every stage (OpenCV on Windows included) decodes with reliable timestamps.
YTDLP_FORMAT = "bv*[vcodec^=avc1][ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b"

_SAFE_VCODECS = {"h264"}
_VFR_TOLERANCE = 0.02  # relative avg-vs-declared fps disagreement (cheap gate)

# F-06 PTS-delta scan thresholds (documented, deliberate):
# - _PTS_DELTA_CV_MAX: normalize when the coefficient of variation
#   (stddev/mean) of per-frame PTS deltas exceeds 5%. Clean CFR is ~0%;
#   millisecond-timebase rounding jitter (33/34ms at 29.97fps) stays ~1.5-3%;
#   real dropped/duplicated frames blow past 5% on short-form lengths.
# - _PTS_DRIFT_BUDGET_S: normalize when the worst deviation between true PTS
#   and the constant-rate timeline (frame_index/fps, what shots/OCR assume)
#   exceeds the eval's own ±0.15s cut tolerance — on long clips a few drops
#   keep CV low while drift quietly breaks the budget.
# - _PTS_DRIFT_WARN_S: below both normalize thresholds but drifting more
#   than a third of the budget, we skip normalization AND say so — an
#   explicit residual-risk warning instead of silence.
_PTS_DELTA_CV_MAX = 0.05
_PTS_DRIFT_BUDGET_S = 0.15
_PTS_DRIFT_WARN_S = 0.05
_PTS_MIN_SAMPLES = 10  # fewer usable timestamps than this = no verdict


@dataclass
class IngestResult:
    slug: str
    meta: VideoMeta
    media_path: Path              # absolute path to the file measurements run on
    breakdown_dir: Path           # this run's own folder
    warnings: list[str] = field(default_factory=list)
    provenance: dict[str, Any] = field(default_factory=dict)
    study_media: dict[str, Any] = field(default_factory=dict)  # recorded as provenance.study_media
    source_sha256: str | None = None  # a staged local source, as it was copied


def is_url(source: str) -> bool:
    return is_http_url(source)


def detect_platform(source: str) -> str:
    if not is_url(source):
        return "file"
    host = urlparse(source).netloc.lower()
    if "tiktok" in host:
        return "tiktok"
    if "instagram" in host or "instagr.am" in host:
        return "instagram"
    if "youtube" in host or "youtu.be" in host:
        return "youtube"
    if host in ("x.com", "www.x.com", "twitter.com", "www.twitter.com", "t.co"):
        return "x"
    return "url"


def ingest(
    source: str,
    kept_media: str | Path | None = None,
    handoff: dict[str, Any] | None = None,
    ref_start=None, ref_end=None, reference_range=None,
    analysis_seconds=None, analysis_max_side=None,
) -> IngestResult:
    """Workspace routing is storage's job (ContextVar pin via
    use_workspace); ingest never carries roots around.

    ``kept_media`` (A-S6): a locally kept copy of a URL source (uoink
    keep_media). When usable it is staged with a sha256 anchor and ZERO
    network fetch; when missing, unreadable, integrity-mismatched, or
    failing the probe, the fallback to a normal fetch is named in
    warnings AND in contract provenance — never silent.

    ``handoff`` (INTEGRATION-CONTRACT v1, uoink.media.handoff): optional
    dict with ``source_ref``, ``sha256``, ``byte_length``, and/or
    ``state``. When given, the kept file is integrity-verified against
    the expected hash/size BEFORE analysis, and the breakdown gets the
    contract's path-free ``source_handoff`` provenance. Absolute kept
    paths never enter provenance (stable-reference rule) — the sha256
    is the anchor.
    """
    warnings: list[str] = []
    provenance: dict[str, Any] = {}
    if has_http_scheme(source) and not is_url(source):
        raise MediaError(
            f"invalid source URL {source!r}: expected an absolute HTTP(S) "
            "URL with a host, valid port, no whitespace, and no backslash"
        )
    from myzing import reference_range as ranges
    slug = ranges.slug(source, ref_start, ref_end, reference_range,
                       analysis_seconds=analysis_seconds, analysis_max_side=analysis_max_side)
    range_options = (ref_start, ref_end, reference_range, analysis_seconds, analysis_max_side)
    if is_url(source):
        storage.refuse_other_source(slug, source)
    dest = storage.new_generation(slug)
    try:
        return _ingest_into(dest, source, slug, kept_media, handoff, warnings, provenance, range_options)
    except BaseException:
        _drop_if_empty(dest)
        raise


def _drop_if_empty(folder: Path) -> None:
    """Remove a run folder this process made and put nothing in."""
    try:
        folder.rmdir()
    except OSError:
        pass  # it holds something: failed runs are kept, never cleaned up here


def _ingest_into(dest: Path, source, slug, kept_media, handoff, warnings, provenance, range_options) -> IngestResult:
    from myzing import reference_range as ranges
    ref_start, ref_end, reference_range, analysis_seconds, analysis_max_side = range_options
    selecting = any(v is not None for v in range_options)
    in_place = not is_url(source) and os.environ.get("ZING_LOCAL_MEDIA_IN_PLACE") == "1"
    media_sha = source_sha = None  # digests of bytes already read back from this run's folder

    measured_from: list[str | None] = []  # digest of the file a trim was cut from

    def select(original: Path | str) -> Path:
        selected, selection = ranges.select_local(original, dest, ref_start, ref_end, reference_range,
                                                  analysis_seconds=analysis_seconds, max_side=analysis_max_side)
        if selection:
            provenance["reference_range"] = selection
            measured_from.append(selection.get("source_sha256"))
            if selection["analysis_limited"]:
                warnings.append(f"Analysis limited to {selection['end']-selection['start']:g}s of the reference; remaining footage is unmeasured.")
        return Path(selected)

    if is_url(source):
        # Keep the original download separate from the canonical studied media.
        # Otherwise a repeat trim would select from the already-trimmed cache.
        acquired_slug = slug + "-reference-source" if selecting else slug
        if selecting:
            storage.refuse_other_source(acquired_slug, source)
        acquired_dir = storage.new_generation(acquired_slug) if selecting else dest
        try:
            media, info, probed = _acquire_url_media(
                source, acquired_slug, acquired_dir, kept_media, handoff, warnings, provenance
            )
        finally:
            if selecting:
                _drop_if_empty(acquired_dir)
        if provenance.get("media_source") == "kept-media" or (
                provenance.get("source_handoff", {}).get("acquisition") == "kept_media"):
            acquisition = "kept_media"
        else:
            acquisition = "download" if media.parent == acquired_dir else "cache_reuse"
        if selecting:
            if media.parent == acquired_dir:
                if _why_unplayable(media, probed) is None:  # only a playable file is worth keeping
                    storage.publish_source(acquired_slug, source, media)
            media, probed = _claim(select(media), dest), None
        else:
            media = _claim(media, dest)
    else:
        info, probed = {}, None
        if kept_media is not None:
            warnings.append(
                "kept_media ignored: source is already a local file"
            )
        if in_place:
            # Explicit read-only route for media that must not be staged. Never
            # normalize or extract a trim beside the original (or copy it).
            if any(v is not None for v in (ref_start,ref_end,analysis_seconds,analysis_max_side)) or reference_range not in (None,"all"):
                raise MediaError("In-place local study cannot extract a reference trim or analysis copy; use the complete source.")
            media = Path(source).expanduser().resolve()
            if not media.is_file():
                raise MediaError(f"no such file: {media}")
            provenance["local_media"] = {"mode": "read-only-in-place", "copied": False}
            acquisition = "in_place"
            media_sha = source_sha = _digest(media)
        else:
            acquisition = "local_copy"
            original = Path(source)
            selected = select(source) if selecting else original
            if selected.parent == dest:
                media, source_sha = _claim(selected, dest), next(iter(measured_from), None)
            else:
                media, media_sha = _stage_local(selected, dest, storage.find_media(slug))
                source_sha = media_sha

    if probed is None:
        probed = probe(media)
    vstream = _video_stream(probed, media)

    need, why = _needs_normalize(vstream)
    if not need:
        # Cheap gates passed — verify the CFR assumption against real
        # per-frame PTS before trusting frame-index timestamps (F-06).
        need, why = _check_frame_timing(media, warnings)
    if need:
        if in_place:
            raise MediaError("In-place local study needs normalization (" + why + "); source kept unchanged. "
                             "Use a separately authorized normalized source or disable in-place mode for media you may copy.")
        warnings.append(why)
        target_fps = _fps(vstream.get("avg_frame_rate", "0/0")) or 30.0
        media, media_sha = _normalize(media, target_fps), None
        probed = probe(media)
        vstream = _video_stream(probed, media)

    if _first_stream(probed, "audio") is None:
        warnings.append(
            "no audio stream: transcription and audio measurements will be skipped"
        )

    duration = _duration(probed, vstream)
    meta = VideoMeta(
        source_url=source if is_url(source) else str(Path(source).resolve()),
        platform=detect_platform(source),
        author=str(info.get("uploader") or info.get("channel") or ""),
        title=str(info.get("title") or ("" if is_url(source) else Path(source).stem)),
        duration=duration,
        width=int(vstream.get("width", 0) or 0),
        height=int(vstream.get("height", 0) or 0),
        fps=round(_fps(vstream.get("avg_frame_rate", "0/0")), 3),
        # Relative to this run's folder; storage.place_in_generation makes it
        # relative to the breakdown folder, which survives being moved.
        media_path=str(media) if in_place else media.name,
    )
    study_media = {
        "layout": 2, "generation": dest.name, "file": media.name, "acquisition": acquisition,
        "byte_length": media.stat().st_size, "mtime_ns": media.stat().st_mtime_ns,
        "sha256": media_sha or _digest(media),
    }
    # Last, on the exact file every measurement reads: refuse one that does not
    # play or did not reach the disk before anything can name or reuse it.
    _check_plays(media, duration, vstream)
    if in_place:
        study_media["external"] = True
    elif is_url(source) and not (storage.breakdown_dir(slug) / "breakdown.json").exists():
        # First study of this URL: if a later stage fails, the next try finds this download.
        storage.publish_source(slug, source, media)
    else:
        storage.flush_media(media)
    return IngestResult(
        slug=slug, meta=meta, media_path=media, breakdown_dir=dest,
        warnings=warnings, provenance=provenance,
        study_media=study_media, source_sha256=source_sha,
    )


# -- fetch / stage ----------------------------------------------------------

def _acquire_url_media(
    source: str,
    slug: str,
    dest: Path,
    kept_media: str | Path | None,
    handoff: dict[str, Any] | None,
    warnings: list[str],
    provenance: dict[str, Any],
) -> tuple[Path, dict, Any | None]:
    """A-S6 acquisition policy for URL sources: kept file first (verified,
    zero fetch), honest fallback to fetch with the reason in warnings AND
    contract provenance. Returns (media, info_json, probed-or-None) —
    probed is non-None when the kept file already passed ffprobe, so
    ingest never probes twice."""
    media = None
    probed = None
    fallback_reason: str | None = None
    if kept_media is not None:
        media, fallback_reason = _stage_kept(
            kept_media, dest, warnings, provenance, handoff, storage.find_media(slug)
        )
    elif handoff is not None and handoff.get("state") in (
        "not_kept", "missing"
    ):
        fallback_reason = str(handoff["state"])
    if media is not None:
        try:
            probed = probe(media)
            vstream = _video_stream(probed, media)
            _check_plays(media, _duration(probed, vstream), vstream)
        except MediaError as exc:
            warnings.append(
                f"kept media failed probe ({exc}) - falling back to fetch"
            )
            provenance.clear()
            fallback_reason = "integrity_mismatch"
            # Our own copy of the bad bytes, in this run's folder: take it out
            # of the way of the download.
            try:
                media.unlink()
            except OSError:
                pass
            media = probed = None
    if media is None:
        if kept_media is None:
            media = _fetch(source, slug, dest, warnings)
        else:
            # The caller named a file to study and it was unusable. Fetch the
            # real source; answering from an older cached video would be a guess.
            unusable = warnings[-1].removesuffix(" - falling back to fetch")
            try:
                media = download(source, dest)
            except MediaError as exc:
                raise MediaError(f"{exc}\nThe kept copy was not usable either: {unusable}. "
                                 "Any earlier study of this video is unchanged.") from exc
        info = _read_info_json(media.parent)
        if handoff is not None and fallback_reason is not None:
            provenance["source_handoff"] = {
                "contract": "uoink.media.handoff",
                "version": 1,
                "source_ref": str(handoff.get("source_ref", "")),
                "acquisition": "source_refetch",
                "refetch": True,
                "reason": fallback_reason,
            }
    else:
        info = {}
    return media, info, probed


def _stage_kept(
    kept: str | Path,
    dest: Path,
    warnings: list[str],
    provenance: dict[str, Any],
    handoff: dict[str, Any] | None = None,
    current: Path | None = None,
) -> tuple[Path | None, str | None]:
    """A-S6: stage an already-kept media file instead of refetching.

    Returns (staged path, None) on success, or (None, contract reason)
    with a named warning when the kept file cannot be used — the caller
    then fetches normally. Provenance stays path-free (the contract's
    stable-reference rule): the sha256 is the anchor; warnings name only
    the basename.
    """
    src = Path(kept)
    name = src.name
    if not src.is_file():
        warnings.append(
            f"kept media unavailable ({name}) - falling back to fetch"
        )
        return None, "missing"
    try:
        size = src.stat().st_size
        sha = _digest(src)
        expected_sha = (handoff or {}).get("sha256")
        expected_len = (handoff or {}).get("byte_length")
        sha_matches = (
            expected_sha is None
            or isinstance(expected_sha, str) and sha == expected_sha
        )
        length_matches = (
            expected_len is None
            or (
                isinstance(expected_len, int)
                and not isinstance(expected_len, bool)
                and size == expected_len
            )
        )
        if not sha_matches or not length_matches:
            warnings.append(
                f"kept media integrity mismatch ({name}: "
                f"sha/size differ from handoff) - falling back to fetch"
            )
            return None, "integrity_mismatch"
        target = _stage(src, sha, dest, current)
    except OSError as exc:
        warnings.append(
            f"kept media unreadable ({exc}) - falling back to fetch"
        )
        return None, "missing"
    if handoff is not None:
        provenance["source_handoff"] = {
            "contract": "uoink.media.handoff",
            "version": 1,
            "source_ref": str(handoff.get("source_ref", "")),
            "acquisition": "kept_media",
            "refetch": False,
            "sha256": sha,
        }
    else:
        provenance["media_source"] = "kept-media"
        provenance["kept_media_sha256"] = sha
    return target, None


def download_category(text: str) -> str | None:
    text = text.lower()
    for category, phrases in (       # unavailable first: "Sign in to confirm your age" is not a bot check
        ("download_unavailable", ("video unavailable", "private video", "this video has been removed",
                                  "members-only", "age-restricted", "confirm your age")),
        ("download_bot_check", ("confirm you're not a bot", "confirm you’re not a bot", "sign in to confirm")),
        ("download_rate_limited", ("http error 429", "too many requests", "rate-limit", "rate limit")),
        ("ytdlp_missing", ("yt-dlp is not installed",)),
    ):
        if any(phrase in text for phrase in phrases):
            return category
    return None


def _fetch(url: str, slug: str, dest: Path, warnings: list[str]) -> Path:
    existing = storage.find_media(slug, source_url=url)
    if existing is not None:
        problem = _why_unplayable(existing)
        if problem is None:
            warnings.append(f"reusing already-downloaded media: {existing.name}")
            return existing
        warnings.append(f"the saved copy does not play ({problem}); downloaded it again")
    return download(url, dest)


def download(url: str, dest: Path, *, timeout: float = 600, progress: Callable[[float], None] | None = None) -> Path:
    dest = Path(dest)
    ytdlp = doctor.resolve_ytdlp_argv()
    if ytdlp is None:
        raise MediaError(
            "yt-dlp is not installed (no binary on PATH, module not "
            f"importable). Run {doctor._install_command('myzing[study]')}"
        )
    if len(ytdlp) >= 3 and ytdlp[-2:] == ["-m", "yt_dlp"]:
        ytdlp = [*ytdlp[:-1], "myzing.study.downloader"]
    else:
        # Standalone yt-dlp executables use the equivalent CLI option.
        from .downloader import runtime_options
        runtime = next(iter(runtime_options().get("js_runtimes", {})), None)
        if runtime:
            ytdlp = [*ytdlp, "--js-runtimes", runtime]
    cmd = [
        *ytdlp,
        "--no-playlist",
        "-f", YTDLP_FORMAT,
        "--merge-output-format", "mp4",
        "--write-info-json",
        "-o", "media.%(ext)s",
        "-P", str(dest),
        url,
    ]
    try:
        require_public_host(url)
    except ValueError as exc:
        raise MediaError(str(exc)) from None
    dest.mkdir(parents=True, exist_ok=True)
    if progress is None:
        res = proc.run(cmd, timeout=timeout)
    else:
        cmd[-1:-1] = ["--newline", "--progress-template", "download:[zing-progress] %(progress._percent_str)s"]
        res = _download_progress(cmd, timeout, progress)
    if res.returncode != 0:
        raise MediaError(
            f"yt-dlp could not fetch {url} (exit {res.returncode}):\n"
            f"{proc.tail(res.stderr)}"
        )
    media = next((p for p in sorted(dest.iterdir())
                  if p.is_file() and p.stem == "media" and p.suffix.lower() in storage._MEDIA_EXTS), None)
    if media is None:
        raise MediaError(
            f"yt-dlp exited 0 but no media file landed in {dest} - "
            "cannot measure a video we do not have"
        )
    return media


def _download_progress(cmd: list[str], timeout: float, progress) -> subprocess.CompletedProcess:
    with proc._process(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       text=True, encoding="utf-8", errors="replace", bufsize=1) as (process, stop):
        expired = threading.Event()

        def expire():
            expired.set()
            stop()

        timer = threading.Timer(timeout, expire)
        timer.daemon = True
        last = ""
        try:
            timer.start()
            for line in process.stdout:
                last = line.strip() or last
                line = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", line).strip()
                if line.startswith("[zing-progress]"):
                    try:
                        percent = float(line.removeprefix("[zing-progress]").strip().rstrip("%").strip())
                    except ValueError:
                        continue
                    if math.isfinite(percent) and 0 <= percent <= 100:
                        progress(percent)
            process.wait()
            if expired.is_set():
                raise proc.Timeout(cmd, timeout)
            return subprocess.CompletedProcess(cmd, process.returncode, "", last)
        finally:
            timer.cancel()


def _stage_local(source: str | Path, dest: Path, current: Path | None = None) -> tuple[Path, str]:
    src = Path(source)
    if not src.is_file():
        raise MediaError(f"no such file: {src}")
    sha = _digest(src)
    return _stage(src, sha, dest, current), sha


def _stage(src: Path, sha: str, dest: Path, current: Path | None) -> Path:
    """Put ``src`` (whose digest is ``sha``) in this run's folder as media.<ext>.

    When the current study already holds the same bytes they are linked, so
    studying a video again costs no disk. ``current`` is only ever read."""
    target = dest / f"media.{src.suffix.lstrip('.').lower() or 'mp4'}"
    if current is not None and current.stat().st_size == src.stat().st_size and _digest(current) == sha:
        _link(current, target)
    else:
        _copy(src, target)
    if _digest(target) != sha:
        target.unlink()
        raise OSError(f"{src.name} changed while it was being copied; wait for writes to finish and try again")
    return target


def _claim(media: Path, dest: Path) -> Path:
    """Make a file this run may measure its own ``media.<ext>``: rename what is
    already in the run's folder, link what an earlier run downloaded."""
    target = dest / f"media{media.suffix.lower()}"
    if media.parent == dest:
        if media != target:
            storage._replace(media, target)
        return target
    _link(media, target)
    info = media.with_name("media.info.json")
    if info.is_file():
        shutil.copyfile(info, dest / info.name)
    return target


def _link(existing: Path, target: Path) -> None:
    try:
        os.link(existing, target)
    except OSError:  # another drive, or a filesystem without hard links
        _copy(existing, target)


def _digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            sha.update(chunk)
    return sha.hexdigest()


def _copy(src: Path, target: Path) -> None:
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".media-", suffix=".part", delete=False) as stream:
        temporary = Path(stream.name)
    try:
        shutil.copy2(src, temporary)
        os.replace(temporary, target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


# yt-dlp's sidecar carries the full format/thumbnail/subtitle inventory
# and is genuinely large — 606 KB observed on a 62-min upload, so any cap
# must be set from data, not intuition. 8 MiB is ~13x the largest seen and
# converts a pathological sidecar into an honest skip (metadata is
# optional; the study proceeds without it).
INFO_JSON_SIZE_LIMIT = 8 * 1024 * 1024


def _read_info_json(dest: Path) -> dict:
    path = dest / "media.info.json"
    if not path.is_file():
        return {}
    if path.stat().st_size > INFO_JSON_SIZE_LIMIT:
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


# -- probe / normalize ------------------------------------------------------

def probe(path: Path) -> dict:
    try:
        res = proc.run(
            ["ffprobe", "-v", "error", "-print_format", "json",
             "-show_format", "-show_streams", str(path)], timeout=60,
        )
    except subprocess.TimeoutExpired:
        raise MediaError("ffprobe timed out after 60 seconds (TimeoutExpired)") from None
    if res.returncode != 0:
        raise MediaError(f"ffprobe failed on {path.name}:\n{proc.tail(res.stderr)}")
    try:
        return json.loads(res.stdout)
    except json.JSONDecodeError as e:
        raise MediaError(f"ffprobe produced unparseable output for {path.name}") from e


def _why_unplayable(media: Path, probed: dict | None = None) -> str | None:
    """The reason ``media`` cannot be studied, or None when it plays."""
    try:
        probed = probed or probe(media)
        vstream = _video_stream(probed, media)
        _check_plays(media, _duration(probed, vstream), vstream)
    except (proc.ToolMissing, proc.Timeout):
        raise  # says nothing about the file
    except MediaError as exc:
        return str(exc)
    return None


def _check_plays(media: Path, duration: float, vstream: dict) -> None:
    """Raise MediaError unless the video has a length, a size, and a picture
    that decodes at its start and near its end. Decodes two frames, not the file."""
    name = media.name
    if not (math.isfinite(duration) and duration > 0):
        raise MediaError(f"{name} has no measurable duration")
    if not (int(vstream.get("width", 0) or 0) > 0 and int(vstream.get("height", 0) or 0) > 0):
        raise MediaError(f"{name} has no picture size")
    if not _shows_picture(media, 0.0):
        raise MediaError(f"{name} does not play: no picture can be decoded at its start")
    late = duration - 1.0
    if late <= 0 or _shows_picture(media, late):
        return
    # No frame in the last second is also normal for a very low frame rate or
    # sound that outlasts the picture. Then the file still has data up to its
    # end, and its last frame decodes.
    last_frame, end = _packet_extent(media)
    # A little early, because containers disagree on where time zero is.
    if last_frame is None or end < late or not _shows_picture(media, max(0.0, last_frame - 0.1)):
        raise MediaError(f"{name} does not play to its end: no picture can be decoded near {late:.1f}s "
                         f"of {duration:.1f}s. The file may be cut short; get a complete copy")


def _shows_picture(media: Path, at: float) -> bool:
    res = proc.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{at:.3f}", "-i", str(media), "-map", "0:v:0",
                    "-an", "-sn", "-dn", "-frames:v", "1", "-f", "framemd5", "-"], timeout=120)
    return any(line.strip() and not line.startswith("#") for line in res.stdout.splitlines())


def _packet_extent(media: Path) -> tuple[float | None, float]:
    """(start of the last video frame, end of the last packet of any stream),
    in seconds from the first packet."""
    res = proc.run(["ffprobe", "-v", "error", "-show_entries", "packet=codec_type,pts_time,duration_time",
                    "-of", "csv=p=0", str(media)], timeout=300)
    first, last_frame, end = None, None, 0.0
    for line in res.stdout.splitlines():
        kind, _, times = line.strip().partition(",")
        try:
            start, length = ([float(t) for t in times.split(",") if t not in ("", "N/A")] + [0.0])[:2]
        except ValueError:
            continue  # a packet without a time
        first = start if first is None else min(first, start)
        end = max(end, start + length)
        if kind == "video":
            last_frame = start if last_frame is None else max(last_frame, start)
    first = first or 0.0
    return (None if last_frame is None else last_frame - first), end - first


def _first_stream(probed: dict, kind: str) -> dict | None:
    for stream in probed.get("streams", []):
        if stream.get("codec_type") == kind:
            return stream
    return None


def _video_stream(probed: dict, media: Path) -> dict:
    vstream = _first_stream(probed, "video")
    if vstream is None:
        raise MediaError(f"{media.name} has no video stream - nothing to study")
    return vstream


def _needs_normalize(vstream: dict) -> tuple[bool, str]:
    codec = str(vstream.get("codec_name", ""))
    if codec not in _SAFE_VCODECS:
        return True, (
            f"source codec '{codec}' is not reliable for frame-accurate "
            "measurement here; re-encoded to H.264"
        )
    avg = _fps(vstream.get("avg_frame_rate", "0/0"))
    declared = _fps(vstream.get("r_frame_rate", "0/0"))
    if avg > 0 and declared > 0 and abs(declared - avg) / avg > _VFR_TOLERANCE:
        return True, (
            f"variable frame rate detected (average {avg:.2f} fps vs declared "
            f"{declared:.2f}); normalized to constant frame rate so timestamps "
            "stay trustworthy"
        )
    return False, ""


def _check_frame_timing(media: Path, warnings: list[str]) -> tuple[bool, str]:
    """F-06: per-frame PTS delta scan for locally-VFR sources the cheap
    avg-vs-declared gate cannot see. Returns (normalize?, reason) and
    appends residual-risk warnings itself when normalization is skipped
    but the CFR assumption is not fully verified."""
    pts, problem = _read_packet_pts(media)
    if problem:
        warnings.append(
            f"could not verify constant frame timing ({problem}); timestamps "
            "assume CFR - residual risk: a variable-frame-rate source would "
            "drift frame-index timestamps beyond the ±0.15s eval budget "
            "without detection"
        )
        return False, ""
    cv, drift = _pts_delta_stats(pts)
    if cv > _PTS_DELTA_CV_MAX or drift > _PTS_DRIFT_BUDGET_S:
        return True, (
            f"variable frame timing detected (per-frame PTS delta variation "
            f"{cv:.1%}, worst frame-index drift {drift:.3f}s vs thresholds "
            f"{_PTS_DELTA_CV_MAX:.0%} / {_PTS_DRIFT_BUDGET_S:.2f}s); "
            "normalized to constant frame rate so timestamps stay trustworthy"
        )
    if drift > _PTS_DRIFT_WARN_S:
        warnings.append(
            f"frame-timing jitter detected (per-frame PTS delta variation "
            f"{cv:.1%}, worst frame-index drift {drift:.3f}s) is under the "
            "normalization thresholds, so normalization was skipped - "
            f"residual risk: frame-index timestamps may sit up to "
            f"{drift:.3f}s off true PTS (eval cut budget is ±0.15s)"
        )
    return False, ""


def _read_packet_pts(media: Path) -> tuple[list[float], str]:
    """All video packet presentation timestamps, sorted into presentation
    order (demux-only; no decode). Returns ([], problem) when no verdict
    is possible — the caller must warn, not guess."""
    res = proc.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "packet=pts_time", "-of", "csv=p=0", str(media)],
        timeout=300,
    )
    if res.returncode != 0:
        return [], f"ffprobe packet scan failed: {proc.tail(res.stderr)}"
    pts: list[float] = []
    for line in res.stdout.splitlines():
        token = line.strip().strip(",")
        if not token or token.upper() == "N/A":
            continue
        try:
            pts.append(float(token))
        except ValueError:
            continue
    if len(pts) < _PTS_MIN_SAMPLES:
        return [], f"only {len(pts)} usable packet timestamp(s)"
    # Packets arrive in decode order; B-frames land out of presentation
    # order. Sort so reordering is never mistaken for VFR.
    pts.sort()
    return pts, ""


def _pts_delta_stats(pts: list[float]) -> tuple[float, float]:
    """(cv, worst_drift) for sorted presentation timestamps.

    cv: coefficient of variation (stddev/mean) of per-frame PTS deltas —
    0 for clean CFR, small for timebase rounding, large for real VFR.
    worst_drift: max |true PTS - constant-rate timeline| where the
    constant-rate timeline steps by the median delta (the nominal frame
    duration downstream frame-index math assumes)."""
    deltas = [b - a for a, b in zip(pts, pts[1:])]
    mean = sum(deltas) / len(deltas)
    if mean <= 0:
        return float("inf"), float("inf")  # duplicate PTS everywhere: broken
    variance = sum((d - mean) ** 2 for d in deltas) / len(deltas)
    cv = math.sqrt(variance) / mean
    step = statistics.median(deltas)
    drift = max(abs(t - (pts[0] + i * step)) for i, t in enumerate(pts))
    return cv, drift


def _normalize(media: Path, fps: float) -> Path:
    """Re-encode to CFR H.264 and replace this run's own staged media, so
    its folder holds one ``media.mp4``.
    The original is refetchable (URL) or still at the user's source path
    (local copy), so nothing irreplaceable is discarded."""
    tmp = media.with_name("media_normalizing.mp4")
    cmd = [
        "ffmpeg", "-nostdin", "-y", "-i", str(media),
        "-fps_mode", "cfr", "-r", f"{fps:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
        "-c:a", "aac", "-b:a", "192k",
        str(tmp),
    ]
    res = proc.run(cmd, timeout=900)
    if res.returncode != 0:
        tmp.unlink(missing_ok=True)
        raise MediaError(
            f"ffmpeg failed to normalize {media.name} (exit {res.returncode}):\n"
            f"{proc.tail(res.stderr)}"
        )
    if not tmp.is_file():
        raise MediaError("ffmpeg exited 0 but produced no normalized file")
    final = media.with_name("media.mp4")
    tmp.replace(final)
    if media != final:
        media.unlink()
    return final


# -- parsing helpers --------------------------------------------------------

def _fps(rate: str) -> float:
    """Parse ffprobe rational rates like '30000/1001'; 0.0 when unknown."""
    num, _, den = str(rate).partition("/")
    try:
        n = float(num)
        d = float(den) if den else 1.0
    except ValueError:
        return 0.0
    return n / d if d else 0.0


def _duration(probed: dict, vstream: dict) -> float:
    from myzing.project.probe import video_duration
    return video_duration(vstream, probed.get("format", {})) or 0.0
