"""Join every project clip to local study evidence, never by basename."""

from __future__ import annotations

import json
from pathlib import Path

from myzing import storage
from myzing.audio.models import AudioMap
from myzing.contracts import json_value
from myzing.project.api import hash_file, load_project, project_status, resolve_path
from myzing.project.paths import previous_roots, relocate
from myzing.schemas import Breakdown
from myzing.timing import interval_problem
from myzing.study.source_map import planning_shots

from .models import ClipStudy
from .asr_repair import repair_words


# Study timestamps are rounded to 1 ms, so an interval ending at the media end
# can sit up to 0.5 ms past a duration that is not a whole millisecond
# (a 3901.38083 s podcast ended its last shot at 3901.381 and was excluded).
ROUNDING = .0005 + 1e-9


def _snap_end(end, duration):
    return duration if duration < end <= duration + ROUNDING else end


def _intervals(items, duration, label):
    if not isinstance(items, list):
        raise ValueError(f"{label} must be an array")
    for item in items:
        item["end"] = _snap_end(item["end"], duration)
        problem = interval_problem(item["start"], item["end"], duration)
        if problem:
            raise ValueError(f"{label}: {problem}")
    return items


def _study_files(project: Path):
    local = {p.parent.name: p.resolve() for p in (project / "breakdowns").glob("*/breakdown.json")}
    cached = {p.parent.name: p.resolve() for p in (storage.resolve_workspace() / "breakdowns").glob("*/breakdown.json")}
    return sorted({**cached, **local}.values(), key=str)


def inventory(project: str | Path, *, repair_asr: bool = True,
              study_runs: dict[str, str] | None = None) -> tuple[list[ClipStudy], list[str]]:
    """No model, decoder, or network. Studies may live in the project or ZING_HOME.

    Path matches use the study's original source URL/path, or its resolved media
    path. A recorded source_sha256 can also match renamed footage. Staged media
    checksums are not confused with original-source checksums after normalization.
    ``study_runs`` pins studies in the project's own library to one run each.
    """
    root = Path(project).expanduser().resolve()
    roots = previous_roots(root)
    manifest = load_project(root)
    live = {a["id"]: a for a in project_status(root)["assets"]}
    studies, notes = [], []
    for path in _study_files(root):
        try:
            pinned = (study_runs or {}).get(path.parent.name) if path.is_relative_to(root) else None
            opened = storage.open_record(path, pinned)
            # Malformed word times belong to the derived repair boundary;
            # all other study fields remain strict JSON values.
            json_value({**opened.record, "words": []})
            b = opened.breakdown
            if type(b.schema_version) is not int or b.schema_version != 1:
                raise ValueError("study schema_version must be 1")
            if not isinstance(b.meta.source_url, str) or not isinstance(b.meta.media_path, str):
                raise ValueError("study source and media path must be strings")
            if not isinstance(b.provenance, dict):
                raise ValueError("study provenance must be an object")
            # A pinned run is finished whatever a later study of the video does.
            status = None if pinned else storage.read_status_at(path.parent)
            studies.append((path, opened, status))
        except (OSError, ValueError, TypeError, KeyError) as exc:
            notes.append(f"Unreadable study {path}: {exc}; run zing study again.")
    result = []
    for asset in sorted(manifest.assets, key=lambda a: a.id):
        if not asset.probe or not any(s.get("codec_type") == "video" and not
                                     s.get("disposition", {}).get("attached_pic")
                                     for s in asset.probe.streams):
            continue
        source = resolve_path(asset.path, root)
        item = ClipStudy(asset.id, str(source), asset.sha256,
                         asset.probe.duration or 0, "needs_study")
        result.append(item)
        row = live[asset.id]
        if asset.state != "ready" or row["state"] in {"missing", "unsupported"} or row["needs_scan"]:
            item.status = "needs_scan"
            item.warnings.append(f"{asset.id}: missing, changed, or unsupported media; run zing project scan.")
            continue
        if hash_file(source) != asset.sha256:
            item.status = "needs_scan"
            item.warnings.append(f"{asset.id}: content differs from inventory; run zing project scan.")
            continue
        paths = {str(resolve_path(p, root)) for p in
                 [asset.path, asset.original_path, *asset.previous_paths]}
        exact, by_hash = [], []
        for path, opened, status in studies:
            b = opened.breakdown
            measured_path = Path(relocate(b.meta.media_path, root, roots))
            if not measured_path.is_absolute():
                measured_path = path.parent / measured_path
            source_hash = b.provenance.get("source_sha256")
            if relocate(b.meta.source_url, root, roots) in paths or str(measured_path.resolve()) in paths:
                exact.append((path, opened, status))
            elif source_hash == asset.sha256:
                by_hash.append((path, opened, status))
        local = lambda rows: [row for row in rows if row[0].is_relative_to(root)]
        matches = local(exact) or local(by_hash) or exact or by_hash
        if len(matches) != 1:
            why = "no matching study" if not matches else "multiple matching studies; keep one authoritative study"
            item.warnings.append(f'{asset.id}: {why}. Run zing study "{source}" --raw --workspace "{root}".')
            continue
        path, opened, status = matches[0]
        b = opened.breakdown
        item.study_path = str(path)
        try:
            if status and status.get("state") != "done":
                raise ValueError(f"study state is {status.get('state')!r}; do not use a superseded snapshot")
            if b.provenance.get("source_sha256", asset.sha256) != asset.sha256:
                raise ValueError("study's source checksum is stale")
            if interval_problem(0, b.meta.duration, b.meta.duration):
                raise ValueError("study has no valid duration")
            if abs(b.meta.duration - item.duration) > .05:
                raise ValueError("study duration differs from project probe; rescan and restudy")
            item.duration = min(item.duration, b.meta.duration)
            item.audio_tags = b.provenance.get("audio_tags", {})
            from myzing.captions.timing import mark_study_clamp
            source_words = mark_study_clamp(b.words, b.provenance)
            item.words, item.asr_repair = repair_words(source_words, item.duration, enabled=repair_asr)
            if item.asr_repair["repairs"]:
                item.warnings.append(f"ASR repair {source.name}: {len(item.asr_repair['repairs'])} word timings "
                                     "interpolated within 2s windows; originals and per-word repairs retained in inventory.asr_repair.")
            if item.asr_repair["quarantined"]:
                item.warnings.append(f"ASR quarantine {source.name}: {len(item.asr_repair['quarantined'])} spans "
                                     "excluded; other measured spans remain available. See inventory.asr_repair.")
            if asset.probe.has_audio and not item.words and not item.asr_repair["quarantined"] and not (
                b.provenance.get("vad") and b.audio.speech_ratio == 0
            ):
                raise ValueError("audio has no validated words or measured absence of speech")
            if not b.shots:
                raise ValueError("no measured shots")
            previous = 0.0
            for shot in b.shots:
                shot.end = _snap_end(shot.end, item.duration)
                problem = interval_problem(shot.start, shot.end, item.duration)
                if problem or shot.start < previous:
                    raise ValueError(f"invalid shot intervals: {problem or 'overlap/order'}")
                previous = shot.end
            item.shots = planning_shots(b)
            geometry_path = opened.geometry
            if geometry_path is not None:
                from myzing.study.caption_geometry import CaptionGeometry
                geometry = CaptionGeometry.from_dict(json.loads(geometry_path.read_text(encoding="utf-8-sig")))
                if abs(geometry.duration - b.meta.duration) > .05:
                    raise ValueError("caption geometry duration differs from study")
                item.text_geometry = geometry.to_dict()
            raw = b.provenance.get("raw_mode", {})
            if not isinstance(raw, dict):
                raise ValueError("raw_mode must be an object")
            item.keepers = _intervals(raw.get("keepers", []), item.duration, "raw keepers")
            item.dead_air = _intervals(raw.get("dead_air", []), item.duration, "dead air")
            if "keepers" not in raw:
                item.warnings.append("No raw keeper evidence; selection uses measured shots and words.")
            if raw.get("dead_air_count") and not item.dead_air:
                item.warnings.append("Study reports a dead-air count without intervals; no silence spans inferred.")
            # Optional user-saved map beside a study, in that source's coordinates.
            audio_path = audio_map_path(opened, item.warnings)
            if audio_path is not None:
                audio = AudioMap.from_dict(json.loads(audio_path.read_text(encoding="utf-8-sig")))
                audio_source = Path(relocate(audio.source, root, roots))
                if not audio_source.is_absolute():
                    audio_source = audio_path.parent / audio_source
                media = Path(relocate(b.meta.media_path, root, roots))
                if (str(audio_source.resolve()) not in paths | {str((path.parent / media).resolve())}
                        or audio.truncated):
                    raise ValueError("audio-map source does not match this study or its analysis is truncated")
                item.warnings.extend(audio_duration_notes(audio.duration_seconds, item.duration))
                item.dead_air = clip_dead_air(item.dead_air, min(audio.duration_seconds, item.duration))
                if audio.tags:
                    item.audio_tags = audio.tags.to_dict()
                silence = []
                for segment in audio.segments:
                    if segment.label != "silence" or segment.start >= item.duration:
                        continue
                    row = segment.to_dict()
                    if segment.end > item.duration:
                        # AudioMap duration was checked within 250 ms above.
                        # AAC's decoded tail may exceed the video clock; keep
                        # that raw evidence and clip only the derived silence.
                        row.update(end=item.duration, original={"start": segment.start, "end": segment.end},
                                   method="clip_audio_tail_to_video")
                        item.warnings.append("Audio-map silence clipped to the video duration; decoded audio tail and original interval retained in provenance.")
                    silence.append(row)
                item.dead_air += _intervals(silence, item.duration, "audio-map silence")
            if not item.words and not item.asr_repair["quarantined"]:
                # This clip passed the no-audio/measured-no-speech check above.
                # Audio silence does not establish visually idle screen footage.
                item.dead_air = []
                item.warnings.append("No speech: selection uses measured shots; audio silence is retained as visual footage.")
            if "source_sha256" not in b.provenance:
                item.warnings.append("Study matched by exact source path and duration; historical source checksum unreported.")
            item.warnings.extend(b.warnings)
            item.status = "ready"
        except (ValueError, TypeError, KeyError, OSError) as exc:
            item.words, item.shots, item.keepers, item.dead_air = [], [], [], []
            item.warnings.append(f'{asset.id}: {exc}. Review timestamps or run zing study "{source}" --raw.')
    return result, notes


def audio_map_path(opened: storage.StudySnapshot, warnings: list[str]) -> Path | None:
    """The audio map for this study: its own, else one saved beside
    breakdown.json, unless Zing made that one for an earlier run's video or
    for only part of this one."""
    folder, b = opened.folder, opened.breakdown
    own, beside = opened.derived / "audio-map.json", folder / "audio-map.json"
    if own.is_file():
        return own
    if not beside.is_file():
        return None
    saved = json.loads(beside.read_text(encoding="utf-8-sig"))
    source = saved.get("source")
    measured = (folder / source).resolve() if isinstance(source, str) else None
    zing_copy = measured is not None and measured.is_relative_to(folder.resolve())
    if zing_copy and measured != (folder / b.meta.media_path).resolve():
        warnings.append("Ignored an audio map made for an earlier study of this video; run the audio analysis again to use one.")
        return None
    if zing_copy and saved.get("truncated"):
        warnings.append("Ignored an audio map that covers only part of this video; the rest is unmeasured, not silent.")
        return None
    return beside


def audio_duration_notes(audio_seconds: float, video_seconds: float) -> list[str]:
    """Allow 250 ms of codec/container padding; never extend measured silence.

    A fixed bound works even when frame-rate/codec metadata is unavailable and
    covers ordinary camera frame rounding and AAC padding without accepting
    materially incomplete maps.
    """
    drift = abs(audio_seconds - video_seconds)
    drift_text = (f"is more than 0.250s ({drift:.9f}s)" if drift > .25 + 1e-8 else f"{drift:.3f}s")
    detail = (f"audio {audio_seconds:.3f}s, video {video_seconds:.3f}s; "
              f"measured drift {drift_text}")
    if drift > .25 + 1e-8:
        raise ValueError(f"audio-map duration mismatch ({detail}) exceeds 0.250s tolerance")
    if drift <= 1e-8:
        return []
    tail = ("Uncovered video tail is unmeasured, not inferred silence."
            if audio_seconds < video_seconds else "Audio segments past the video end are clipped.")
    return [f"Audio/video duration drift accepted ({detail}; tolerance 0.250s). {tail}"]


def clip_dead_air(spans: list[dict], measured_end: float) -> list[dict]:
    """Bound derived VAD silence to known audio coverage, keeping originals."""
    result = []
    for span in spans:
        if span["start"] >= measured_end:
            continue
        if span["end"] > measured_end:
            span = {**span, "end": measured_end,
                    "original": {"start": span["start"], "end": span["end"]},
                    "method": "clip_dead_air_to_measured_audio"}
        result.append(span)
    return result
