"""An offline film library. Publish a complete record with one directory rename."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
import os
import re
import shutil
import tempfile
import time

from myzing import storage
from myzing.match.process import run_lock
from myzing.project.api import hash_file

from . import evidence, frames, moments, sound, sources

FILM_ID = re.compile(r"[0-9a-f]{16}")
MOMENT_ID = re.compile(r"[0-9a-f]{12}")


def folder():
    return storage.workspace_root() / "creative"


def lock():
    return run_lock(folder(), folder=".write", busy_message="Another creative save is finishing. Retry shortly.")


def export_path(path):
    """A user export must never be mistaken for an internal review or feedback."""
    path = path.expanduser().resolve()
    root = folder().resolve()
    if (path in (root, root / "feedback.json", root / "index.html", root / "storyboard.html")
            or any(path.is_relative_to((root / sub).resolve()) for sub in ("films", ".write", ".inbox", ".jobs"))):
        raise ValueError("Choose an export path outside the library's internal files.")
    return path


def film_dir(film_id):
    if not isinstance(film_id, str) or not FILM_ID.fullmatch(film_id):
        raise ValueError("Use a film ID from 'zing creative list'.")
    path = folder() / "films" / film_id
    if path.is_symlink() or not path.resolve().is_relative_to(folder().resolve()):
        raise ValueError("Film folder is outside this library.")
    return path


def load(film_id):
    d = film_dir(film_id)
    record = evidence.read(d / "film.json")
    if (not isinstance(record, dict) or record.get("version") != 1 or record.get("id") != film_id
            or not isinstance(record.get("sha256"), str) or record["sha256"][:16] != film_id):
        raise ValueError(f"Invalid film record for {film_id}.")
    saved = d / "uoink.json"
    if saved.is_file():
        extra = evidence.read(saved)
        if (not isinstance(extra, dict) or extra.get("sha256") != record["sha256"]
                or not isinstance(extra.get("ref"), str) or not extra["ref"].startswith("uoink://item/")
                or not isinstance(extra.get("speech"), list) or not isinstance(extra.get("credit"), dict)):
            raise ValueError(f"Uoink evidence no longer matches {film_id}.")
        record["uoink"] = extra["ref"]
        record["ref"] = record["ref"] or extra["ref"]
        if not record.get("credit") and extra["credit"]:
            record["credit"] = extra["credit"]
        # The reader may send a corrected transcript for this exact kept
        # movie. A background inbox import may only fill a missing track.
        corrected = (extra.get("corrected") is True and record["ref"] == extra["ref"]
                     and record.get("speech_source") == "uoink")
        if (not record["speech"] or corrected) and extra["speech"]:
            record.update(speech_source="uoink", speech=extra["speech"])
            record["warnings"] = [w for w in record["warnings"] if not w.startswith("No timed speech available.")]
            record["observed"] = moments.detect(record)
    scan = d / "ocr.json"
    if scan.exists():
        overlay = evidence.read(scan)
        if (not isinstance(overlay, dict) or overlay.get("sha256") != record["sha256"]
                or not isinstance(overlay.get("screen"), list)):
            raise ValueError(f"Saved OCR no longer matches {film_id}.")
        record["screen"] = overlay["screen"]
        record["warnings"] = [w for w in record["warnings"] if not w.lower().startswith(
            ("caption ocr", "saved screenshot ocr", "screenshot ocr", "no raw screen", "this study has caption"))]
        record["warnings"].extend(overlay["warnings"])
        record["observed"] = moments.detect(record)
    audio = d / "sound.json"
    if audio.is_file():
        track = evidence.read(audio)
        if (not isinstance(track, dict) or track.get("sha256") != record["sha256"]
                or not isinstance(track.get("cues"), list) or not isinstance(track.get("credit"), dict)):
            raise ValueError(f"Sound cues no longer match {film_id}.")
        record.update(cues=track["cues"], credit=track["credit"] or record.get("credit", {}))
    for cue in record.get("cues", []):
        label = cue["label"].lower()
        record["observed"].append(moments.moment(
            record, "sound", cue["start"], cue["end"], f"Possible {label}",
            f"The local audio model flagged {label}. Listen before using this cue.",
            adapt="Check where the sound starts and what action it punctuates.",
            tags=["audio-cue", label.replace(" ", "-")], status="candidate", at=cue["at"]))
    notes = d / "director.json"
    record["director"] = evidence.read(notes) if notes.exists() else {}
    review = record["director"]
    if notes.exists() and (not isinstance(review, dict) or review.get("sha256") != record["sha256"]
            or not isinstance(review.get("moments"), list)
            or any(not isinstance(m, dict) or m.get("status") != "director" for m in review["moments"])):
        raise ValueError(f"Director notes no longer match {film_id}.")
    draft = d / "draft.json"
    record["draft"] = {}
    if draft.is_file():
        from . import director
        try:
            proposed = director.validate(record, evidence.read(draft, 500_000), status="draft")
            # Keep the original IDs available to validate a repeated import.
            # Every reader (including packet, search and the player) sees only
            # the outstanding suggestions. Never rewrite the model's file.
            record["_draft_ids"] = [m["id"] for m in proposed["moments"]]
            proposed["moments"] = director.pending(proposed["moments"], review)
            record["draft"] = proposed
        except (ValueError, OSError) as exc:
            record["warnings"].append(f"Draft unavailable. {exc}")
    return record


def rescan(film_id):
    """Retry OCR from saved pictures without touching the source, notes or votes."""
    film = load(film_id)
    d = film_dir(film_id)
    warnings = []
    if film["movie"]:
        from myzing.study import captions
        observations = []
        result = captions.read_captions(d / "media.mp4", film["duration"], local_models_only=True,
                                        observations_out=observations)
        if not observations or not result.provenance.get("ocr_backend"):
            raise ValueError("Rescan failed. Kept the existing text. " + " ".join(result.warnings[:3]))
        screen = evidence.screen_track(observations, film["duration"])
        warnings = [w for w in result.warnings if w.startswith("caption OCR")]
    elif film["frames"]:
        samples = [(t, d / "frames" / f"{i}.jpg") for i, t in enumerate(film["frames"])]
        screen = frames._scan(samples, film["duration"], warnings)
    else:
        raise ValueError("No saved pictures to scan. Supply a movie or a Uoink save with screenshots.")
    if (not screen and film["screen"]) or any("unavailable" in w.lower() or "failed" in w.lower() for w in warnings):
        raise ValueError("Rescan found no text. Kept the existing scan. " + " ".join(warnings[:2]))
    overlay = dict(sha256=film["sha256"], screen=screen, warnings=warnings)
    with lock():
        if load(film_id)["sha256"] != film["sha256"]:
            raise ValueError("Source changed during OCR. Try again.")
        evidence.save(d / "ocr.json", overlay)
    return load(film_id)


def films():
    base = folder() / "films"
    if not base.is_dir():
        return []
    return [load(path.name) for path in sorted(base.iterdir()) if FILM_ID.fullmatch(path.name)]


def entries(film, *, with_tracks=False):
    director = film.get("director") or {}
    reviewed = director.get("moments", [])
    hidden = set(director.get("dismiss", []))
    # Keep the raw record intact. The same event should only appear once in search.
    def covered(item):
        for note in reviewed:
            if note["end"] <= item["start"] or note["start"] >= item["end"]:
                continue
            if (set(item["tags"]).intersection(note["tags"]) or
                    item["kind"] in ("opening", "ending") and item["kind"] == note["kind"]):
                return True
        return False
    raw = [*film["observed"], *moments.rhythm_changes(film)]
    rows = [*reviewed, *film.get("draft", {}).get("moments", []),
            *(m for m in raw if m["id"] not in hidden and not covered(m))]
    if with_tracks or not rows:
        rows.extend(moments.track_rows(film))
    return sorted(rows, key=lambda m: (m["start"], m["status"] != "director", m["end"]))


def summary(film):
    return {k: film[k] for k in ("id", "title", "author", "duration", "ref", "url", "mode")} | {
        "frames": len(film["frames"]), "director_notes": len(film.get("director", {}).get("moments", [])),
        "draft_notes": len(film.get("draft", {}).get("moments", [])),
        "cadence": moments.cadence(film),
        "moments": len(entries(film)), "warnings": film["warnings"],
    }


def _movie(dest, media):
    # Browser playback and agent review should see the same normalized clock.
    from myzing.study import proc
    from myzing.project.probe import MEDIA_DEMUXERS
    name = "media.mp4"
    if media.suffix.lower() == ".mp4":
        shutil.copyfile(media, dest / name)
    else:
        args = ["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file",
                "-format_whitelist", MEDIA_DEMUXERS, "-enable_drefs", "0", "-use_absolute_path", "0",
                "-i", str(media), "-map", "0:v:0",
                "-map", "0:a:0?", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                "-movflags", "+faststart", str(dest / name)]
        result = proc.run(args, timeout=1200)
        if result.returncode:
            raise ValueError("Could not make an MP4 for playback. " + proc.tail(result.stderr))
    return name


def _make(dest, source, b, media, screen, digest):
    duration = evidence.number(b.meta.duration if b else source.duration, "Duration", minimum=.001)
    if b and source.duration and abs(duration - source.duration) > 1:
        raise ValueError("Kept video duration differs from the Uoink save. Check the source clocks.")
    warnings = list(b.warnings) if b else []
    movie = _movie(dest, media) if media else ""
    if media and hash_file(media) != digest:
        raise ValueError("The video changed while copying. Study it again.")
    has_audio = False
    if movie:
        from myzing.project.probe import probe_file
        has_audio = probe_file(dest / movie).has_audio
    times, sampled_screen = frames.collect(dest, source, dest / movie if movie else None, b, duration)
    speech = source.cues or (evidence.dialogue(b.words) if b else [])
    if not b:
        screen = sampled_screen
    # Persist only the selected measurements below. The temporary breakdown
    # contains the raw fetch URL (possibly signed) or the absolute source path.
    # Caption events are not unfiltered screen observations.
    if b:
        origin = b.meta.source_url
        if origin:
            warnings = [w.replace(origin, source.url or "source media") for w in warnings]
    if not speech:
        source.notes.append("No timed speech available. Check audio before making dialogue claims.")
    title = source.title or (b.meta.title if b else "") or source.url or "Untitled film"
    if b and b.meta.source_url:
        title = title.replace(b.meta.source_url, source.url or "Untitled film")
    film = dict(version=1, id=digest[:16], sha256=digest, source_sha256=source.digest, has_audio=has_audio,
                title=title[:240], author=(source.author or (b.meta.author if b else ""))[:160],
                ref=source.ref, url=source.url, movie=movie, duration=duration,
                mode="video" if movie else ("screenshots" if times else "transcript"),
                frames=times, speech=speech, speech_source="uoink" if source.cues else ("study" if speech else ""),
                screen=screen, cuts=[s.start for s in b.shots[1:]] if b else [],
                transitions=[asdict(t) for t in b.transitions] if b else [],
                sound=asdict(b.audio) if b else {},
                warnings=list(dict.fromkeys(source.notes + [w for w in warnings if not w.startswith(
                    ("persistent on-screen text excluded", "OCR observation"))])))
    if source.automatic:
        film["arrival"] = int(time.time() * 1000)
    if source.credit:
        film["credit"] = source.credit
    if has_audio and (model := os.getenv("ZING_CREATIVE_YAMNET")):
        try:
            film["cues"] = sound.detect(dest / movie, duration, model)
        except (ValueError, OSError, RuntimeError, ImportError) as exc:
            film["warnings"].append(f"Sound cues unavailable ({type(exc).__name__}). Retry with creative sound.")
    film["observed"] = moments.detect(film)
    evidence.save(dest / "film.json", film)
    return film


def update_saved_cues(film, source):
    """Keep measured pictures and director notes when Uoink corrected its own words."""
    with lock():
        current = load(film["id"])
        if (current["mode"] != "video" or current["ref"] != source.ref or
                current["speech_source"] not in ("", "uoink") or not source.cues or
                source.digest not in (current["sha256"], current["source_sha256"]) or
                abs(current["duration"] - source.duration) > 1):
            return current
        if current["speech"] != film["speech"] and current["speech"] != source.cues:
            raise ValueError("The saved transcript changed during the handoff.")
        path = film_dir(film["id"]) / "uoink.json"
        if path.is_symlink() or path.exists() and current.get("uoink") != source.ref:
            raise ValueError("The saved reference belongs to another item.")
        save = dict(sha256=current["sha256"], ref=source.ref, speech=source.cues, corrected=True,
                    credit=path.is_file() and evidence.read(path)["credit"] or source.credit)
        evidence.save(path, save)
        return load(film["id"])


def fill_credit(film, source):
    """Uoink can learn a sound's name after the first save. Never replace a credit the library already has."""
    with lock():
        current = load(film["id"])
        path = film_dir(film["id"]) / "uoink.json"
        if (not source.credit or current.get("credit") or current["ref"] != source.ref or path.is_symlink()
                or path.exists() and current.get("uoink") != source.ref):
            return current
        saved = evidence.read(path) if path.is_file() else dict(sha256=current["sha256"], ref=source.ref, speech=[])
        evidence.save(path, dict(saved, credit=source.credit))
        return load(film["id"])


def capture(value: str | sources.Source, *, breakdown=False, title=None, author=None, url=None, accept=None):
    """Run the same study pipeline as Zing, under a private temporary workspace.

    accept(duration) sees the measured clock first, so a refused moment leaves nothing in the library.
    """
    if breakdown:
        source, b, media, screen = sources.cached(value)
    else:
        source = value if isinstance(value, sources.Source) else sources.resolve(value)
        b, media, screen = None, None, []
    if title:
        source.title = title.strip()
    if author:
        source.author = author.strip()
    if url is not None:
        source.url = sources.link(url)
        if not source.url:
            raise ValueError("Source credit must be a public HTTP(S) link without credentials.")
    if source.digest:
        for existing in films():
            if source.digest in (existing["source_sha256"], existing["sha256"]):
                return existing, False
    if source.video and source.digest and os.environ.get("ZING_LOCAL_MEDIA_IN_PLACE") == "1":
        raise ValueError("Creative study stores a playable copy. In-place media mode prevents this import.")
    root = folder()
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root, prefix=".study-") as temp:
        if source.video and not breakdown:
            b, media, screen = evidence.measure(source.video, Path(temp), storage.workspace_root(),
                                                skip_speech=bool(source.cues))
            if not source.digest:
                from myzing.study.ingest import _read_info_json
                source.credit = sound.credit(_read_info_json(media.parent))
            if source.digest and b.provenance.get("source_sha256") != source.digest:
                raise ValueError("The video changed during study. Try again after the copy finishes.")
        digest = hash_file(media) if media else source.digest
        target = film_dir(digest[:16])
        if target.exists():
            return _same(target, digest), False
        stage = Path(temp) / "complete"
        stage.mkdir()
        made = _make(stage, source, b, media, screen, digest)
        if accept and not accept(made["duration"]):
            raise ValueError("The moment is outside the measured movie.")
        with lock():
            target.parent.mkdir(exist_ok=True)
            if target.exists():
                return _same(target, digest), False
            stage.rename(target)
    return load(target.name), True


def _same(target, digest):
    stored = load(target.name)
    if stored["sha256"] != digest:
        raise ValueError("Film identity collision. No changes made.")
    return stored


def packet(film):
    d = film_dir(film["id"])
    return {
        "instructions": (Path(__file__).parents[1] / "_data/creative/director.md").read_text("utf-8"),
        "film": summary(film), "sha256": film["sha256"],
        "media": str(d / "media.mp4") if film["movie"] else None,
        "sheets": [str(d / f"sheet-{n // frames.PER_SHEET + 1}.jpg")
                   for n in range(0, len(film["frames"]), frames.PER_SHEET)],
        "frames": film["frames"], "screen": film["screen"], "speech": film["speech"],
        "cuts": film["cuts"], "transitions": film["transitions"], "sound": film["sound"],
        "sound_credit": film.get("credit", {}), "possible_sounds": film.get("cues", []),
        "observed": [*film["observed"], *moments.rhythm_changes(film)],
        "existing_notes": film["director"], "draft": film.get("draft", {}),
        "answer": {"sha256": film["sha256"], "summary": "", "moments": [], "dismiss": []},
    }
