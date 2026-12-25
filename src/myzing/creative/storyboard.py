"""Portable directions for filming a new scene. Reference frames never enter the edit."""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path

from . import direction, evidence, focus as selections, library, sources

FPS = 30
FORMATS = ("launch", "sketch", "presenter", "custom")
# A creator can start from a blank scene or one of the bundled scripts. This
# sentinel cannot collide with a film digest or earn a technique a vote.
ORIGINAL = "original"
ORIGINAL_RECORD = dict(film=ORIGINAL, author="", name="Your shoot", url="", image="", at=None,
                       start=0, end=0, title="Original scene", what="Film this beat with your own footage.",
                       why="", kind="story", tags=[], shot=None)
# Blocking defaults are editable shooting suggestions, never claims about the source.
SETUPS = {
    "present": ("Talk to camera", "Desk", "Set the lens at eye level. Sit on the right third and leave the left third clear.",
                "Look down at the proof, then back to the lens.", "Cut on the first glance down."),
    "desk": ("Work at a desk", "Desk", "Lock a side angle at seated chest height. Keep the chair and the screen in frame.",
             "Sit down, then reach for the keyboard.", "Match the hand position in the next frame."),
    "call": ("Answer a call", "Desk", "Show the open laptop on the left and your face on the right. Lock the camera.",
             "Pick up the phone. Freeze when you hear the question.", "Leave the chair before the cut."),
    "walk": ("Walk across frame", "Path", "Set a wide, fixed side view at waist height. Leave space in front of your feet.",
             "Enter from the left. Cross the frame at a brisk walk and leave on the right.", "Cut as the near foot lands."),
    "slide": ("Slide into place", "Park", "Film the low end of the slide in profile. Leave room for the feet on the right.",
              "Start seated. Glide into frame, feet first. Keep a straight face.", "Match the downward motion to a chair."),
    "screen": ("Show the screen", "Screen recording", "Record a clean window. Enlarge the one result the viewer needs to read.",
               "Start before the click and show the result.", "Hold the result for a full read."),
    "insert": ("Prop close-up", "Table", "Frame the hands and one object from above. Check for glare.",
               "Bring the object into the center of frame.", "Cut on contact with the table."),
    "reach": ("Break the frame", "One room", "Keep the camera still. Mark one eyeline just beyond the right edge.",
              "Look at the mark, lean out of frame and return with a prop.", "Hold a beat after you return."),
    "react": ("Hold a reaction", "One room", "Place the lens at eye level. Frame shoulders and face. Lock exposure.",
              "Stay silent. Let your eyes move first. Resist the smile.", "Leave a half beat before the reply."),
    "meeting": ("Wait for a reply", "Desk", "Place the camera just above the laptop. Leave the keyboard and both hands in view.",
                "Hold your finger above the trackpad. Check two faces on the screen.", "Let the silence last a beat."),
    "thumb": ("Ask for a sign", "Desk", "Keep the same laptop angle. Leave space beside your face for a hand.",
              "Raise one thumb and give a small, encouraging nod.", "Hold until someone answers."),
    "mug": ("Raise the mug", "Desk", "Keep your face, the mug and the laptop edge in the same frame.",
            "Lift the mug to cheek height. Count the replies with your eyes.", "Lower it on the last reply."),
    "wave": ("Start again", "Desk", "Lock the same camera angle. Look at the lens instead of the screen.",
             "Lift one hand and start a much brighter greeting.", "Hold the smile a little too long."),
    "focus": ("Set the phone down", "Desk", "Lock a medium shot with space on the desk beside your dominant hand.",
              "Put the phone face down. Keep your eyes on the lens.", "Hold until the next sound."),
    "reply": ("Answer the message", "Desk", "Keep both eyes and the phone in the same frame.",
              "Drop your eyes, then let both thumbs take over.", "Look up the instant you hit send."),
    "record": ("Switch cameras", "Desk", "Leave room for a second lens beside your face.",
               "Raise the phone to eye level. Deliver the line to its lens.", "Cut on the change of eyeline."),
    "peek": ("Steal a look", "Desk", "Include the surface of the desk and the phone in a locked shot.",
             "Lower your cheek to the table. Look under the near edge of the phone.", "Cut as you read it."),
    "pair": ("Two people", "One room", "Frame both faces at the same height. Keep a clear gap between them.",
             "Have one person wait while the other does the work.", "Cut to the listener before the last word."),
    "point": ("Point to proof", "Desk", "Put the speaker on the right. Leave the left half empty for one insert.",
              "Point into the empty space. Wait while the audience reads.", "Clear the insert before the next point."),
    "write": ("Draw a diagram", "Desk", "Angle the tablet away from glare. Leave the left half open for the drawing.",
              "Draw one line. Look back up before adding the next.", "Clear the drawing when the thought ends."),
    "wide": ("Establish the room", "On location", "Plant the camera far enough back to see the floor and the whole action.",
             "Enter the empty frame. Stop beside the key object.", "Cut closer on the first movement."),
    "card": ("End frame", "Title card", "Leave clear space around the one thing the viewer needs to remember.",
             "Show the final result or a short destination.", "Hold long enough to read it once."),
}
FIELDS = {"title": 150, "place": 120, "camera": 500, "action": 600,
          "line": 400, "sound": 350, "text": 180, "cut": 350}
# A screen edit has no camera to place. Its layout is a separate, optional field.
LAYOUT = 500
SCREEN_CAMERA = "No camera. Build this beat on screen."
# Board fields beside the beats. Older boards have none of them.
STORY = ("focus", "treatment", "final_picture")
TAGS = (
    ("meeting", {"video-call", "screen-share"}),
    ("walk", {"walk", "walk-and-talk", "walk-on", "tracking-shot"}),
    ("call", {"incoming-call", "phone-call"}),
    ("write", {"whiteboard", "live-drawing", "handwriting"}),
    ("point", {"proof-inset", "negative-space", "picture-in-picture"}),
    ("pair", {"two-shot", "two-hander"}), ("reach", {"off-screen", "prop-comedy"}),
    ("screen", {"screen-recording", "screenshot", "tweet-screenshot", "message", "product-ui"}),
    ("desk", {"desk", "match-cut", "same-frame"}), ("present", {"direct-address", "talking-head"}),
    ("insert", {"insert", "close-up"}), ("card", {"title-card", "type-only", "end-card"}),
)
ROLES = {"opening": "wide", "camera": "present", "joke": "react", "story": "present",
         "design": "insert", "demo": "screen", "proof": "screen", "transition": "desk",
         "sound": "insert", "ending": "card"}


def default_shot(note):
    tags = set(note["tags"])
    pose = next((pose for pose, match in TAGS if match & tags), ROLES.get(note["kind"], "wide"))
    _, place, camera, _, cut = SETUPS[pose]
    return dict(pick=note["id"], title=note["title"], place=place, pose=pose, camera=camera,
                action=note["adapt"], line="", sound=note["adapt"] if note["kind"] == "sound" else "",
                text="", cut=cut, frames=max(3, min(18000, round((note["end"] - note["start"]) * FPS))),
                continuous=False, flip=False)


def _text(value, field, limit, required=False):
    if not isinstance(value, str) or len(value) > limit or required and not value.strip():
        raise ValueError(f"Check {field}. Use up to {limit} characters.")
    return " ".join(value.split())


def validate(data, valid):
    if (not isinstance(data, dict) or data.get("kind") != "zing-storyboard" or data.get("version") != 1
            or data.get("aspect") not in ("16:9", "9:16") or data.get("format") not in FORMATS
            or not isinstance(data.get("shots"), list) or not 1 <= len(data["shots"]) <= 24):
        raise ValueError("Use an exported storyboard with 1 to 24 beats.")
    product = _text(data.get("product"), "title", 200, True)
    shots = []
    for i, raw in enumerate(data["shots"]):
        if (not isinstance(raw, dict) or not isinstance(raw.get("pick"), str) or raw["pick"] not in valid
                or not isinstance(raw.get("pose"), str) or raw["pose"] not in SETUPS
                or type(raw.get("frames")) is not int or not 3 <= raw["frames"] <= 18000
                or type(raw.get("continuous", False)) is not bool or type(raw.get("flip", False)) is not bool
                or i == 0 and raw.get("continuous")):
            raise ValueError(f"Check the reference, pose, take and duration for beat {i+1}.")
        row = {k: _text(raw.get(k, ""), k, n, k in ("title", "camera", "action", "place")) for k, n in FIELDS.items()}
        row.update(pick=raw["pick"], pose=raw["pose"], frames=raw["frames"],
                   continuous=raw.get("continuous", False), flip=raw.get("flip", False))
        if "layout" in raw:
            if raw["pose"] != "screen":
                raise ValueError(f"Only a screen beat has a layout. Check beat {i+1}.")
            row["layout"] = _text(raw["layout"], "screen layout", LAYOUT, True)
        shots.append(row)
    if sum(s["frames"] for s in shots) > 600 * FPS:
        raise ValueError("Keep the shoot under ten minutes or split it into separate boards.")
    board = dict(kind="zing-storyboard", version=1, product=product, aspect=data["aspect"],
                 format=data["format"], shots=shots)
    if "focus" in data or "treatment" in data:
        card = data.get("focus")
        if not isinstance(card, dict) or not any(s["pick"] == card.get("pick") for s in shots):
            raise ValueError("Keep at least one beat from your selected moment.")
        board.update(focus=card, treatment=_text(data.get("treatment"), "adaptation", 400, True))
    if "final_picture" in data:
        board["final_picture"] = _text(data["final_picture"], "final image", 400, True)
    return board


def _picture(film, index, embed):
    if index is None:
        return ""
    root = library.film_dir(film["id"])
    path = root / "frames" / f"{index}.jpg"
    if not embed:
        return f"films/{film['id']}/frames/{index}.jpg"
    # An export leaves this machine. Embed only a still that really sits in the library, never through a link.
    if (not path.is_file() or path.resolve() != root.resolve() / "frames" / f"{index}.jpg"
            or path.stat().st_size > 750_000):
        return ""
    return "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def records(films, selected=None, *, focus=None):
    """Only checked notes carry learned tags. Whole-film picks are prompt context."""
    refs = {ORIGINAL: ORIGINAL_RECORD.copy()} if selected is None or ORIGINAL in selected else {}
    for film in films:
        fid = film["id"]
        if selected is not None and fid not in selected and not any(
                m["id"] in selected for m in film["director"].get("moments", [])):
            continue
        base = dict(film=fid, author=film["author"], name=film["title"], url=sources.link(film["url"]))
        if selected is None and film["mode"] == "video":
            base["media"] = f"films/{fid}/media.mp4"
        for note in [None, *film["director"].get("moments", [])]:
            pick = note["id"] if note else fid
            if selected is not None and pick not in selected:
                continue
            index = note["frame"] if note else (0 if film["frames"] else None)
            if focus and focus["pick"] == pick:
                index = focus["frame"]
            at = film["frames"][index] if index is not None else None
            refs[pick] = {**base, "at": at, "image": _picture(film, index, selected is not None),
                          "start": note["start"] if note else 0,
                          "end": note["end"] if note else film["duration"],
                          "title": note["title"] if note else "Whole film",
                          "what": note["what"] if note else "A source for brainstorming. No technique credited.",
                          "why": note["why"] if note else "", "kind": note["kind"] if note else "story",
                          "tags": note["tags"] if note else [], "shot": default_shot(note) if note else None}
    return refs


def make_plan(board):
    from .plan import _identity
    refs = records([] if _standalone(board) else library.films())
    board = validate(board, refs)
    card = selections.verify(board["focus"], board["shots"]) if "focus" in board else None
    used = [refs[beat["pick"]] for beat in board["shots"]]
    notes = [dict(r, adapt=r["shot"]["action"]) for r in used if r["film"] and r["shot"]]
    selections.check_notes([*([card] if card else []), *notes], board["shots"])
    frames, shots = 0, []
    for beat in board["shots"]:
        ref = refs[beat["pick"]]
        source = dict(film=ref["film"], moment=beat["pick"] if ref["shot"] else "",
                      title=ref["name"], author=ref["author"], start=float(ref["start"]),
                      end=float(ref["end"]), url=ref["url"])
        selected = card and card["pick"] == beat["pick"]
        if selected:
            source.update(start=card["start"], end=card["end"] if card["end"] is not None else card["start"])
        shots.append(dict(start_frame=frames, end_frame=frames + beat["frames"], reference=source,
                          direction=beat["action"], why=card["why"] if selected else ref["why"],
                          kind=ref["kind"], tags=ref["tags"],
                          staging=beat))
        frames += beat["frames"]
    data = dict(version=1, product=board["product"], aspect=board["aspect"], format=board["format"],
                fps=FPS, duration=frames / FPS, shots=shots)
    if card:
        data.update(focus=card, treatment=board["treatment"])
    if "final_picture" in board:
        data["final_picture"] = board["final_picture"]
    return {**data, "id": _identity(data)}


def _standalone(board):
    return (isinstance(board, dict) and isinstance(board.get("shots"), list)
            and all(isinstance(s, dict) and s.get("pick") == ORIGINAL for s in board["shots"]))


def from_plan(plan, refs):
    shots = []
    for s in plan["shots"]:
        if "staging" in s:
            shots.append(s["staging"])
        else:
            shot = refs[s["reference"]["moment"]]["shot"]
            shots.append(dict(shot, action=s["direction"], frames=s["end_frame"] - s["start_frame"]))
    return validate(dict(kind="zing-storyboard", version=1, product=plan["product"],
                         aspect=plan.get("aspect", "16:9"), format=plan.get("format", "custom"), shots=shots,
                         **{k: plan[k] for k in STORY if k in plan}), refs)


def template(name):
    """The editable board and pickup report share the same offline rehearsal clock."""
    folder = Path(__file__).parents[1] / "_data" / "creative"
    style, section = (folder / "rehearsal.html").read_text("utf-8").split("</style>", 1)
    return ((folder / name).read_text("utf-8").replace("__REHEARSAL_STYLE__", style + "</style>")
            .replace("__REHEARSAL__", section.strip()))


def render(refs, *, initial=None, key="library", photos=None, pitches=None, marks=None):
    """The library uses relative frames. Portable boards embed just the selected stills."""
    data = dict(refs=refs, initial=initial, key=key, photos=photos or {}, setups=SETUPS, fields=FIELDS,
                layout=dict(limit=LAYOUT, camera=SCREEN_CAMERA), onSet=direction.ON_SET,
                pitches=pitches or [], marks=marks or {})
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    text = raw.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    # The data goes in last, so nothing a person typed can match a marker.
    return (template("storyboard.html").replace("__PHONE_PAGE__", template("phone.html"))
            .replace("__STORYBOARD_DATA__", text))


def portable(plan, photos=None):
    ids = {s["reference"]["moment"] or s["reference"]["film"] for s in plan["shots"]}
    refs = records([] if ids == {ORIGINAL} else library.films(), ids, focus=plan.get("focus"))
    return render(refs, initial=from_plan(plan, refs), key=plan["id"], photos=photos)


def takes(plan):
    """Performance beats marked continuous stay in the same source file."""
    spans = []
    for s in plan["shots"]:
        if s.get("staging", {}).get("continuous"):
            spans[-1]["end_frame"] = s["end_frame"]
        else:
            spans.append({"start_frame": s["start_frame"], "end_frame": s["end_frame"]})
    return spans


TAKE_TYPES = (".mp4", ".mov", ".m4v", ".mkv", ".webm")


def take_folder(folder, plan, *, allow_missing=False):
    """Only infer shot order from numbered files when it fits this shoot."""
    folder = Path(folder).expanduser().resolve()
    if not folder.is_dir():
        if allow_missing and not folder.exists():
            return folder
        raise ValueError("Choose an existing folder of numbered takes. Check the path before recording again.")

    # A plain camera folder can still be inspected for missing and short takes.
    owner = folder.parent / "plan.json"
    if folder.name.casefold() == "takes" and (owner.exists() or owner.is_symlink()):
        if owner.is_symlink():
            raise ValueError("Choose a Takes folder with a local plan.json, without a link.")
        saved = evidence.read(owner)
        if not isinstance(saved, dict) or saved != plan:
            raise ValueError("This Takes folder belongs to a different plan. Check the shot order. "
                             "Use this plan's Takes folder or assemble with individual clips in the new order.")

    count = len(takes(plan))
    for file in folder.iterdir():
        number = file.name.partition(".")[0]
        if (len(number) == 2 and number.isascii() and number.isdigit() and not 1 <= int(number) <= count
                and file.suffix.lower() in TAKE_TYPES and file.is_file()):
            raise ValueError(f"Take {number} is outside this plan's {count} numbered takes. "
                             "Check the shot order or assemble with individual clips in the new order.")
    return folder


def order_advice(folder, count):
    """After take_folder validates the owner, only that shoot can imply multi-take order."""
    if count < 2 or (folder.name.casefold() == "takes" and (folder.parent / "plan.json").is_file()):
        return ""
    return ("Check the order of these recordings. This folder has no matching shoot plan. "
            "Match the files in the Prepare report and use its --order with --takes, "
            "or supply verified files in edit order (one --clip per take, or the clips list in Creative Assemble).")


def recording_set(plan_id, files):
    """Bind a detached order to the shoot and the exact files, without exposing paths."""
    group = hashlib.sha256(plan_id.encode("utf-8"))
    for file in files:
        if (file.is_symlink() or not file.is_file()
                or file.resolve().is_relative_to((library.folder() / "films").resolve())):
            raise ValueError("Match local camera recordings outside the reference library.")
        item = hashlib.sha256()
        with file.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                item.update(block)
        group.update(hashlib.sha256(file.name.encode("utf-8")).digest())
        group.update(item.digest())
    return group.hexdigest()[:24]


def confirmed_order(plan_id, files, token):
    """Only accept a full permutation of the files shown by Prepare."""
    if not isinstance(token, str) or len(token) > 300:
        raise ValueError("Use the order printed by Prepare.")
    revision, _, text = token.partition(":")
    indices = text.split(",")
    if len(indices) != len(files) or set(indices) != {str(i+1) for i in range(len(files))}:
        raise ValueError("Choose each recording exactly once in the Prepare report.")
    if revision != recording_set(plan_id, files):
        raise ValueError("The plan or recordings changed. Run Prepare again and confirm their order.")
    return [files[int(i)-1] for i in indices]


def candidates(folder, number):
    return [p for p in folder.glob(f"{number:02}.*") if p.suffix.lower() in TAKE_TYPES and p.is_file()]


def numbered(folder, count):
    if not folder.is_dir():
        raise ValueError("Choose a folder of numbered takes.")
    files = []
    for number in range(1, count + 1):
        found = candidates(folder, number)
        if len(found) != 1:
            raise ValueError(f"Supply exactly one take numbered {number:02} in this folder, such as {number:02}.mp4.")
        files.append(found[0])
    return files
