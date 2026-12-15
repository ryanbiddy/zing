"""Read only the public launch gallery. Never execute scripts or follow a poster URL."""

from __future__ import annotations

import json
import re
import urllib.request
from html.parser import HTMLParser

from myzing.urls import open_no_redirect

HOME = "https://lowkey.so/"
_SLUG = re.compile(r"[a-z0-9][a-z0-9.-]{0,99}")
_VIDEO = re.compile(r"https://stream\.mux\.com/[A-Za-z0-9]{8,100}\.m3u8")
_MAX = 5_000_000


class _Flight(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.in_script = False

    def handle_starttag(self, tag, attrs):
        self.in_script = tag == "script"

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_script = False

    def handle_data(self, data):
        if self.in_script and data.startswith("self.__next_f.push("):
            try:
                value, _ = json.JSONDecoder().raw_decode(data[len("self.__next_f.push("):])
            except (ValueError, RecursionError):
                return
            if isinstance(value, list) and len(value) == 2 and value[0] == 1 and isinstance(value[1], str):
                self.parts.append(value[1])


def parse(page: str) -> list[dict]:
    parser = _Flight()
    parser.feed(page)
    body = "".join(parser.parts)
    decoder = json.JSONDecoder()
    found = {}
    # Decode actual film objects, never run the page's JavaScript. The public
    # gallery can split a single object over multiple streamed script tags.
    for marker in re.finditer(r'\{"id":"\d+","slug":', body):
        try:
            item, _ = decoder.raw_decode(body, marker.start())
        except (ValueError, RecursionError):
            continue
        if not all(isinstance(item.get(k), str) for k in ("companySlug", "slug", "company", "title", "videoUrl")):
            continue
        company, slug = item["companySlug"], item["slug"]
        if not (_SLUG.fullmatch(company) and _SLUG.fullmatch(slug) and _VIDEO.fullmatch(item["videoUrl"])):
            continue
        source = item.get("sourceUrl")
        if not isinstance(source, str) or not re.fullmatch(r"https://(?:x|twitter)\.com/\w+/status/\d+", source):
            source = HOME
        ref = f"lowkey:{company}/{slug}"
        title = " ".join(item["title"].split())[:180]
        # React quotes a leading dollar in its stream.
        found[ref] = dict(ref=ref, title=title[1:] if title.startswith("$$") else title,
                          company=" ".join(item["company"].split())[:100], url=source, video=item["videoUrl"])
    if not found:
        raise ValueError("No playable films in the public Lowkey gallery. Try a direct video or a local file.")
    return list(found.values())


def gallery() -> list[dict]:
    request = urllib.request.Request(HOME, headers={"User-Agent": "Zing creative study", "Accept": "text/html"})
    with open_no_redirect(request, timeout=20) as response:
        raw = response.read(_MAX + 1)
    if len(raw) > _MAX:
        raise ValueError("Lowkey gallery exceeds the size limit. Use a local video.")
    return parse(raw.decode("utf-8"))


def resolve(ref: str) -> dict:
    for entry in gallery():
        if entry["ref"] == ref:
            return entry
    raise ValueError("Unknown film. Run 'zing creative catalog' and use its lowkey:company/film reference.")
