"""First shoot, reference library or pickup check from Studio."""

from __future__ import annotations

from pathlib import Path

from myzing.creative import examples, evidence, library, prepare, viewer
from myzing.doctor import _zing_command

from .models import write_json

CHOICES = {
    "park": "Launch a product in 19 seconds. Match a slide in the park to a desk chair.",
    "mugs": "Play the presenter who never starts the demo. Shoot one vertical take.",
    "presenter": "Talk to camera at your desk. Show proof on screen.",
    "study": "Find moments to borrow from a local video or a Uoink save folder.",
    "library": "Pick a moment from my library and write my own version.",
    "prepare": "Check my numbered takes against a saved plan.",
}


def check_destination(a, root):
    """Protect a selected item's sidecar even before Studio first saves the interview."""
    for key in ("creative_source", "creative_plan"):
        if not a.get(key):
            continue
        source = Path(a[key]).expanduser().resolve()
        if ((source.is_dir() and root.is_relative_to(source))
                or source in {root / f"studio-{name}.json" for name in ("job", "result", "session")}):
            raise ValueError("Choose a project folder separate from the Studio input.")


def next_step(a):
    from .flow import default_project, question
    a.setdefault("project", default_project())
    choice = a.get("creative_start")
    facts = {"measured": [], "warnings": [], "unknowns": []}
    if not choice:
        q = question("creative_start", "Where would you like to start?", "park",
                     "Try an example to edit a script and rehearse it on your phone. "
                     "If you use the optional Uoink app, choose Plan my version on a saved line.", facts, CHOICES)
    elif choice == "study" and "creative_source" not in a:
        q = question("creative_source", "Which local video or Uoink item folder?", None,
                     "Zing keeps a local copy for replay. Choose a single item you have permission to study.",
                     facts, required=True)
    elif choice == "prepare" and "creative_plan" not in a:
        q = question("creative_plan", "Where is plan.json?", None,
                     "Put your recordings in the Takes folder beside the plan. Name them 01.mp4, 02.mp4 and so on.",
                     facts, required=True)
    else:
        q = None
    if q:
        return {"status": "question", "question": q.to_dict(), "answers": a}
    root = Path(a["project"])
    check_destination(a, root)
    aspects = []
    if choice in examples.NAMES:
        aspects = [examples.boards()[choice]["aspect"]]
        steps = ["Write an editable storyboard and shot list in the shoot folder.",
                 "Make a timed rehearsal and an empty Takes folder. You film the takes."]
    elif choice == "study":
        steps = [f"Study {a['creative_source']} and save the reference in your local library.",
                 "Open the player to check the timing, write notes and plan your own shots."]
    elif choice == "prepare":
        steps = [f"Read {a['creative_plan']} and inspect video lengths in the adjacent Takes folder.",
                 "Make a list of pickups and group takes by location."]
    else:
        steps = ["Build a local player for saved references, notes, sounds and shoot plans."]
    info = {"version": 1, "path": "h", "title": CHOICES[choice], "project": str(root),
            "output_folder": str(root), "aspects": aspects, "steps": steps, "evidence": facts,
            "estimate": {"seconds": None, "basis": "Depends on the source." if choice in ("study", "prepare")
                         else "No video rendering required."}, "downloads": [], "warnings": [],
            "confirmation_required": True,
            "execution": [{"tool": "zing_studio_run", "arguments": {"answers": a, "confirmed": True},
                           "after": "Confirm first. If started, poll zing_studio_run with the project."}]}
    return {"status": "plan", "plan": info, "answers": a}


def create(a, info):
    root = Path(info["project"])
    choice = a["creative_start"]
    if choice in examples.NAMES:
        detail = examples.write(choice, root / "shoot")
        page = detail["storyboard"]
        outputs = [page, detail["rehearsal"], detail["shot_list"], detail["plan"]]
        actions = [detail["next"], _zing_command(f'creative prepare "{detail["plan"]}" --out "{root / "check.html"}"')]
    elif choice == "prepare":
        path = Path(a["creative_plan"])
        report = prepare.inspect(evidence.read(path), path.parent / "Takes", allow_missing=True)
        page = prepare.write(report, _fresh_report(root))
        detail = {"ready_to_assemble": report["ready_to_assemble"], "pickups": report["pickups"]}
        outputs = [page]
        actions = ([_zing_command(f'creative assemble "{path}" --takes "{path.parent / "Takes"}" --out "{root / "edit.json"}"')]
                   if report["ready_to_assemble"] else [report.get("order_advice") or "Open the report and record the missing beats."])
        if report.get("order_advice"):
            detail["order_advice"] = report["order_advice"]
    else:
        detail = {}
        if choice == "study":
            film, made = library.capture(a["creative_source"])
            detail = {**library.summary(film), "created": made}
        page = str(viewer.build())
        outputs = [page]
        actions = ["Open the player to review references. To follow new saves, run " + _zing_command("creative live") + "."]
    result = {"version": 1, "ok": True, "status": "ready", "path": "h", "project": str(root),
              "page": page, "outputs": outputs, "warnings": detail.get("warnings", []),
              "result": detail, "next_actions": actions}
    write_json(root / "studio-result.json", result)
    return result


def _fresh_report(root):
    name, n = root / "check.html", 2
    while name.exists():
        name = root / f"check-{n}.html"
        n += 1
    return name
