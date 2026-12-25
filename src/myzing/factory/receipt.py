"""What the shot plan adds to a clip, measured from its local files."""
from __future__ import annotations

import json
from pathlib import Path

from . import scenes
from .render import clip_timeline, theme

KINDS = ("picture", "graphic", "quote", "name tag", "title")


def _read(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def _text(parts) -> str:
    return " ".join(" · ".join(str(p) for p in parts if p is not None and p != "").replace("*", "").split())[:160]


def _graphic(g: dict) -> str:
    kind = g.get("kind")
    if kind in ("quote", "title"):
        return _text([g.get("text")])
    if kind == "endcard":
        return _text([g.get("name"), g.get("line"), g.get("url")])
    if kind == "counter":
        return _text([g.get("title"), f"{g.get('prefix', '')}{g.get('value', '')}{g.get('suffix', '')}", g.get("label")])
    if kind == "list":
        return _text([g.get("title"), *(r.get("text") for r in g.get("items", []))])
    if kind == "funnel":
        return _text([g.get("title"), *(_text([r.get("text", r.get("value")), r.get("label")]) for r in g.get("rows", []))])
    return ""


def _seconds(items: list[dict]) -> float:
    total, end = 0, 0
    for s in sorted(items, key=lambda s: s["from"]):
        total += max(0, s["to"] - max(end, s["from"]))
        end = max(end, s["to"])
    return round(total, 3)


def record_render(d: Path, output: Path, pack: str | dict, data: dict) -> None:
    """Keep credits with each cut, including when a different shape is re-rendered later."""
    from .pipeline import _write
    from .postcopy import disclose_scenes
    record = added(d, pack=data["theme"], scene_rows=data.get("scenes"), scene_tag=data.get("sceneTag"))
    _write(output.with_suffix(".receipt.json"), record)
    post = _read(d / "post.json", None)
    if post is not None:
        post = disclose_scenes(post, record)
        _write(output.with_suffix(".post.json"), post)
    if pack == _read(d.parent / "factory.json", {}).get("pack", "desk") and output.parent == d:
        _write(d / "receipt.json", record)
        if post is not None:
            _write(d / "post.json", post)


def refresh(d: Path) -> None:
    from .pipeline import _write
    _write(d / "receipt.json", added(d))


def added(clipdir: Path, *, pack=None, scene_rows=None, scene_tag=None) -> dict:
    d = Path(clipdir)
    plan = _read(d / "plan.json", {"shots": []})
    words = _read(d / "words.json", {"words": [], "duration": 0})
    cfg = _read(d.parent / "factory.json", {})
    if pack is None:
        pack = theme(cfg["pack"]) if cfg.get("pack") else {}
    if scene_rows is None:
        scene_rows = scenes.inventory(d, plan.get("scenes", [])) if pack.get("scenes") else []
    by_id = {r["id"]: r for r in scene_rows}
    brief = _read(d.parent / "brief.json", {})
    duration, shots, quotes = clip_timeline(plan, words, pack, scene_rows, brief.get("max_seconds"))
    visdir = d / "visuals"
    requests = _read(visdir / "requests.json", []) or _read(d / "plan-raw.json", {}).get("visual_requests", [])
    requests = {r["id"]: r for r in requests}
    manifest = _read(visdir / "manifest.json", {})
    items = []

    def put(a, b, kind, what, source="said in the clip", license="", **details):
        a, b = round(max(0, a), 3), round(min(duration, b), 3)
        spans = [(a, b)]
        for q in quotes if kind != "quote" else []:    # a quote takes over the screen
            spans = [(x, y) for lo, hi in spans for x, y in ((lo, min(hi, q["from"])), (max(lo, q["to"]), hi)) if y > x]
        for a, b in spans:
            if b > a and what:
                items.append({"from": a, "to": b, "kind": kind, "what": what, "source": source, "license": license, **details})

    for q in quotes:
        put(q["from"], q["to"], "quote", _text([" ".join(w["w"] for w in words["words"][q["a"]:q["b"] + 1])]))

    def picture(rid, a, b, *, story=False):
        from .visuals import story_asset, story_record
        v = plan.get("visuals", {}).get(rid)
        if not v or (story and not story_asset(d, rid, v)):
            return
        r = requests.get(rid, {})
        c = story_record(d, rid, v) if story else next((c for c in manifest.get(rid, []) if c.get("path") and v.get("path")
                  and (visdir / c["path"]).resolve() == Path(v["path"]).resolve()), {})
        what = _text([r.get("query") or r.get("entity") or c.get("entity") or c.get("title") or rid])
        source = c.get("source_url") or c.get("credit_text") or v.get("credit") or c.get("file_url") \
            or c.get("creator") or c.get("source") or "unknown"
        put(a, b, "picture", what, source, c.get("license") or v.get("license") or "",
            rights=c.get("rights") or v.get("rights") or "unknown")

    for s in shots:
        a, b = s["from"], s["to"]
        if s.get("layout") == "scene":
            row = by_id[s["scene"]]
            entry = row["attachment"]
            source = entry["source"]
            if entry["kind"] != "photo":
                credit = "generated image, supplied by the user" if entry["kind"] == "generated" else "user's own image"
                source = f"{credit} ({entry['made_with']})"
            put(a, b, "scene", row["prompt"], source, entry["license"], scene_id=row["id"], provenance=entry["kind"],
                made_with=entry["made_with"], sha256=entry["sha256"], rights=entry["rights"],
                **({"permission": entry["permission"]} if entry.get("permission") else {}))
        if s.get("layout") == "split" and s.get("visual") in plan.get("visuals", {}):
            picture(s["visual"], a, b)
        if s.get("layout") == "graphic":
            g = s.get("graphic") or {}
            kind = "title" if g.get("kind") in ("title", "endcard") else "quote" if g.get("kind") == "quote" else "graphic"
            if g.get("kind") == "story":
                put(a, b, "story", _text([g.get("claim")]))
                for f in g.get("facts", []):
                    put(max(a, f["at"]), b, "story", _text([f.get("text")]))
                for rid in dict.fromkeys(g.get(key) for key in ("photo", "logo") if g.get(key)):
                    picture(rid, a, b, story=True)
            else:
                put(a, b, kind, _graphic(g))
        label = s.get("label") or {}
        if label.get("name"):
            put(a, min(b, a + 3.4), "name tag", _text([label["name"]]))
    items.sort(key=lambda s: (s["from"], s["to"], s["kind"]))
    total = _seconds(items)
    kinds = (*KINDS, "scene") if scene_rows else KINDS
    if any(row["kind"] == "story" for row in items):
        kinds = (*kinds, "story")
    tag = cfg.get("scene_tag", True) if scene_tag is None else scene_tag
    source = {"rights": cfg.get("rights") or "unknown",
              **{key: cfg[key] for key in ("license", "permission") if cfg.get(key)}}
    return {**source, "duration": duration, "added": total, "share": round(total / duration, 2) if duration else 0,
            "by_kind": {k: _seconds([s for s in items if s["kind"] == k]) for k in kinds}, "items": items,
            **({"scene_tag": "on" if tag else "off",
                "skipped_scenes": [{"id": r["id"], "reason": r["status"]} for r in scene_rows if r["status"] != "attached"]}
               if scene_rows else {})}
