"""Joining punctuation-led transcript pieces."""
import re
import unicodedata

BROKEN = "\ufffd"   # what a decoder leaves where bytes were not a character: a box on screen, never something said


def readable(text: str) -> str:
    """The text without the marks left by characters that failed to decode. Empty when nothing else was there."""
    return re.sub(r"[ \t]{2,}", " ", text.replace(BROKEN, "")).strip() if BROKEN in text else text


def readable_all(value):
    """The same cleaning for every text in a saved plan: titles, quotes, lists and labels."""
    if isinstance(value, str):
        return readable(value)
    if isinstance(value, list):
        return [readable_all(v) for v in value]
    return {k: v if k == "path" else readable_all(v) for k, v in value.items()} if isinstance(value, dict) else value


def readable_words(words: list[dict]) -> list[dict]:
    """A saved clip's words without broken characters. The time of a word that was only that goes to the one before."""
    out: list[dict] = []
    for word in words:
        text = readable(word["w"])
        if text:
            out.append({**word, "w": text})
        elif out:
            out[-1]["oe"] = word["oe"]
    return out


def joins_previous(text: str, *, raw: bool = False) -> bool:
    piece = text.strip()
    if not piece:
        return False
    if raw:
        return not text[0].isspace() and unicodedata.category(piece[0])[0] in "PS"
    return piece[0] in ".,%'’-:;!?)]" and piece not in {"-", "--", "—", "–", "...", "…"}
