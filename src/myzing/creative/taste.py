"""Learn from distinct references and the editor's own results, not viral view counts."""

from __future__ import annotations

from collections import defaultdict

from . import evidence, library, moments

METRICS = ("hold-3s", "completion", "click-through", "conversion")
_ANY_RESULT = object()
RUBRIC = ("60% editor choices, 40% above-baseline results for the selected metric. "
          "One vote per film and tag, one result per edit. Each signal starts with "
          "one positive and one negative example. No evidence scores 50. "
          "These are associations across whole edits, not estimates of causal lift.")


def _state():
    path = library.folder() / "feedback.json"
    return evidence.read(path) if path.exists() else {"choices": {}, "results": {}}


def _save(state):
    evidence.save(library.folder() / "feedback.json", state)


def choose(moment_id, choice):
    if choice not in ("keep", "skip", "clear"):
        raise ValueError("Choose keep, skip or clear.")
    with library.lock():
        index = {m["id"]: m for f in library.films() for m in library.entries(f) if m["status"] == "director"}
        if moment_id not in index:
            raise ValueError("Choose a reviewed director note from this library.")
        state = _state()
        if choice == "clear":
            state["choices"].pop(moment_id, None)
        else:
            state["choices"][moment_id] = choice
        _save(state)
    return {"id": moment_id, "choice": choice}


def apply_choices(document):
    """Merge a browser export atomically, refusing stale or unknown selections."""
    if (not isinstance(document, dict) or document.get("kind") != "zing-creative-choices"
            or document.get("version") != 1 or not isinstance(document.get("changes"), list)
            or not 1 <= len(document["changes"]) <= 5000):
        raise ValueError("Use the choices file exported from Patterns.")
    with library.lock():
        valid = {m["id"] for f in library.films() for m in f["director"].get("moments", [])}
        state = _state()
        seen = set()
        changed = 0
        for row in document["changes"]:
            if (not isinstance(row, dict) or set(row) != {"id", "old", "choice"}
                    or not isinstance(row["id"], str) or row["id"] not in valid or row["id"] in seen
                    or any(row[k] not in ("keep", "skip", "clear") for k in ("choice", "old"))):
                raise ValueError("Every choice needs a distinct, current director note from this library.")
            key = row["id"]
            seen.add(key)
            current = state["choices"].get(key, "clear")
            if row["choice"] == current:
                continue
            if row["old"] != current:
                raise ValueError(f"Your choice for {key} changed. Refresh the player and export again.")
            if row["choice"] == "clear":
                state["choices"].pop(key, None)
            else:
                state["choices"][key] = row["choice"]
            changed += 1
        if changed:
            _save(state)
    return {"updated": changed, "unchanged": len(seen) - changed}


def import_feedback(document):
    """Only a verified local plan can earn credit for an exported result."""
    if not isinstance(document, dict) or document.get("kind") != "zing-creative-outcome":
        return apply_choices(document)
    keys = {"version", "kind", "plan", "metric", "actual", "baseline", "previous"}
    if document.keys() != keys or document["version"] != 1:
        raise ValueError("Choose a result file exported from Patterns.")
    return record(document["plan"], document["metric"], document["actual"],
                  document["baseline"], expected=document["previous"])


def record(plan, metric, actual, baseline, *, expected=_ANY_RESULT):
    from .plan import check_plan
    if metric not in METRICS:
        raise ValueError("Choose a supported percentage metric.")
    actual = evidence.number(actual, "actual percent", maximum=100)
    baseline = evidence.number(baseline, "baseline percent", maximum=100)
    with library.lock():
        check_plan(plan)
        tags = sorted({tag for beat in plan["shots"] for tag in beat["tags"]})
        result = dict(edit=plan["id"], tags=tags, metric=metric, actual=actual, baseline=baseline)
        state = _state()
        key = plan["id"] + "/" + metric
        current = state["results"].get(key)
        if current != result:
            before = [current["actual"], current["baseline"]] if current else None
            if expected is not _ANY_RESULT and expected != before:
                raise ValueError("This result changed. Reload Patterns and check the current numbers.")
            state["results"][key] = result
            _save(state)
    return result


class Learning:
    def __init__(self, films, metric="hold-3s"):
        if metric not in METRICS:
            raise ValueError("Unknown outcome metric.")
        state = _state()
        self.metric, self.choices = metric, state["choices"]
        self.recorded = {key: [r["actual"], r["baseline"]] for key, r in state["results"].items()}
        examples = defaultdict(set)
        votes = defaultdict(lambda: defaultdict(set))
        outcomes = defaultdict(list)
        for film in films:
            for item in library.entries(film):
                choice = self.choices.get(item["id"])
                for tag in item["tags"]:
                    if item["status"] == "director":
                        examples[tag].add(film["id"])
                    if choice:
                        votes[tag][film["id"]].add(choice)
        for result in state["results"].values():
            if result["metric"] == metric:
                for tag in result["tags"]:
                    outcomes[tag].append(result["actual"] - result["baseline"])
        self.stats = {}
        for tag in sorted(examples.keys() | votes.keys() | outcomes.keys()):
            keep = sum(v == {"keep"} for v in votes[tag].values())
            skip = sum(v == {"skip"} for v in votes[tag].values())
            values = outcomes[tag]
            wins = sum(d > 0 for d in values)
            ties = values.count(0)
            score = (60 * (1 + keep) / (2 + keep + skip)
                     + 40 * (1 + wins + ties * .5) / (2 + len(values)))
            self.stats[tag] = dict(tag=tag, films=len(examples[tag]), keep=keep, skip=skip,
                                   mixed=len(votes[tag]) - keep - skip, edits=len(values),
                                   above=wins, tied=ties, score=round(score, 2),
                                   mean_delta=round(sum(values) / len(values), 2) if values else None)

    def score(self, item):
        scores = [self.stats[t]["score"] for t in item["tags"] if t in self.stats]
        return round(sum(scores) / len(scores), 2) if scores else 50

    def report(self):
        return {"metric": self.metric, "rubric": RUBRIC,
                "techniques": sorted(self.stats.values(), key=lambda row: -row["score"])}


def search(films, learning, text="", *, kind="", status="", tag="", film_id="", kept=False):
    category, term = moments.query(text)
    result = []
    for film in films:
        if film_id and film_id != film["id"]:
            continue
        include_tracks = kind in moments.TRACKS or bool(term and not kind and not tag and status in ("", "measured"))
        for m in library.entries(film, with_tracks=include_tracks):
            if (kind and m["kind"] != kind or status and m["status"] != status
                    or tag and tag not in m["tags"] or not moments.matches(film, m, category, term)):
                continue
            choice = learning.choices.get(m["id"])
            if kept and choice != "keep":
                continue
            result.append({**m, "film": film["id"], "film_title": film["title"], "author": film["author"],
                           "source": film["url"] or film["ref"], "score": learning.score(m), "choice": choice,
                           "jump": (library.folder() / "index.html").as_uri() + "#" + m["id"]})
    return sorted(result, key=lambda m: (
        m["choice"] == "skip", m["status"] != "director", m["choice"] != "keep",
        -m["score"], m["film_title"], m["start"]))
