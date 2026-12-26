"""Joining punctuation-led transcript pieces."""
import json
import re
import unicodedata

BROKEN = "\ufffd"   # what a decoder leaves where bytes were not a character: a box on screen, never something said


def readable(text: str) -> str:
    """The text without the marks left by characters that failed to decode. Empty when nothing else was there."""
    return re.sub(r"[ \t]{2,}", " ", text.replace(BROKEN, "")).strip() if BROKEN in text else text


def held(end: float, start: float, stop: float) -> float:
    """When the item before ends, once one from start to stop is dropped: its time was speech, unless a pause came first."""
    return max(end, stop) if start - end <= .5 else end


def readable_all(value, keep=("path",)):
    """The same cleaning for every text in a saved file. Nothing is removed from a list, so indexes into it still hold."""
    if isinstance(value, str):
        return readable(value)
    if isinstance(value, list):
        return [readable_all(v, keep) for v in value]
    return {k: v if k in keep else readable_all(v, keep) for k, v in value.items()} if isinstance(value, dict) else value


# saved files whose text reaches a screen, a page or a prompt
SAVED = {"plan.json", "plan-raw.json", "words.json", "words-heard.json", "post.json", "receipt.json", "context.json",
         "brief_check.json", "moments.json", "transcript.json", "requests.json"}


def load_saved(path, text: str):
    """A project file's JSON. One saved before Zing dropped broken characters is cleaned here; the file itself stays."""
    data = json.loads(text)
    if path.name not in SAVED or not any(mark in text for mark in (BROKEN, "\\ufffd", "\\uFFFD")):
        return data
    return readable_all(data, ("path", "source", "media") if path.name == "words.json" else ("path",))


def readable_words(words: list[dict]) -> list[dict]:
    """A saved clip's words without the ones that were only a broken character. The clip keeps its length."""
    out: list[dict] = []
    for word in words:
        text = readable(word["w"])
        if text.strip():
            out.append({**word, "w": text})
        elif out:
            last = word is words[-1]                    # the clip was cut to end here
            out[-1]["oe"] = max(out[-1]["oe"], word["oe"]) if last else held(out[-1]["oe"], word["os"], word["oe"])
    return out


def joins_previous(text: str, *, raw: bool = False) -> bool:
    piece = text.strip()
    if not piece:
        return False
    if raw:
        return not text[0].isspace() and unicodedata.category(piece[0])[0] in "PS"
    return piece[0] in ".,%'’-:;!?)]" and piece not in {"-", "--", "—", "–", "...", "…"}
