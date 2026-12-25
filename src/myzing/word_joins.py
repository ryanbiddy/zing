"""Joining punctuation-led transcript pieces."""
import unicodedata

BROKEN = "\ufffd"   # what a decoder leaves where bytes were not a character: a box on screen, never something said


def readable(text: str) -> str:
    """The text without the marks left by characters that failed to decode. Empty when nothing else was there."""
    return " ".join(text.replace(BROKEN, "").split()) if BROKEN in text else text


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
