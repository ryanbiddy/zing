"""Does a license text name NonCommercial (NC) or NoDerivatives (ND) terms?

Four readers, each on its own part of the text: license links, license names, plain bans, and license codes.
A link is cut out before the others look, so a path such as /by/NC-State is never read as a code.
"""
import re
import unicodedata
from urllib.parse import unquote, urlsplit

# NC and ND in the titles Creative Commons publishes for each language, cut to the part that inflects least.
# A space matches up to three characters that are not letters, or nothing: "non commerc" finds NonCommercial.
NAMES = (
    "non commerc(?!iality)|no commerc|no comerc|non comerc|nao comerc|necomerc|nekomerc|niekomerc|non komersial|bukan komersial"
    "|nicht kommerz|niet commerc|net kommers|ikke kommer|icke kommers|ei kaupal|ez komertz|ekki agoð|gayri ticari|qeyri kommers"
    "|mitte arilin|neuzivejte komerc|ne add el|μη εμπορικ|некоммерч|некомерц|некомерс|некамерц|غير تجاري|غیر تجاری"
    "|गैर वाणिज्यिक|অ বাণিজ্যিক|pas d utilisation commerc"
    "|non? deriv|non opere deriv|sin deriv|sem deriv|sin obras? deriv|sem obras? deriv|sen obra deriv|sense obra deriv"
    "|pas d oeuvres? deriv|pas de modif|keine bearbeit|geen afgeleid|gjin oflaat|inga bearbe|ingen bearbe|ei muutoks|nezpracov"
    "|bez utworow zalezn|bez prerad|brez predelav|bez odvoden|bez atvasin|jokiu isvestin|tuletatud teoste keel|lan eratorri"
    "|engin afleidd|tanpa turunan|tiada terbitan|nemodifit|fara deriv|ne valtoztas|turetilemez|torəməsiz|οχι παραγωγ"
    "|без производн|без похідн|без залежн|منع الاشتقاق|غیر مشتق|व्युत्पन्न नहीं|নো ডেরিভ")
CJK_NAMES = "非営利|非商业|非商業|비영리|改変禁止|禁止演绎|禁止改作|변경금지|禁止商|商用利用不可|商用利用禁止|商用不可"
# Bans written as a sentence. This list is best effort. It cannot read every sentence.
_NO = r"(?:not|never|cannot be) (?:be )?(?:allowed|permitted|licen[sc]ed|authori[sz]ed)|prohibited|forbidden|interdite?s?|vietat[oa]"
BANS = (
    rf"commercial(?:e|es)?(?: use| uses| reuse)?(?: is| are| est| sont)?(?: both| strictly)? (?:{_NO})"
    rf"|(?:derivatives?|derivative works?|adaptations?|modifications?|edits)(?: are| is)?(?: strictly)? (?:{_NO})"
    r"|no (?:edits|adaptations?|modifications?|remix(?:es|ing)?)(?: or [a-z]+(?: works?)?)? (?:allowed|permitted)"
    r"|commercial(?: use| uses| reuse)? requires? (?:prior |written |our |express |a |separate )*(?:permission|consent|approval)"
    r"|(?:may|must|can) ?not (?:use|modify|edit|adapt|alter|remix)(?: [a-z]+){0,3} for commerc|(?:may|must|can) ?not (?:modify|edit|adapt|alter|remix)"
    r"|not (?:licen[sc]ed )?for (?:any )?commerc|do not (?:modify|edit|adapt|remix)"
    r"|sin (?:fines|animo) (?:de lucro|comerc)|prohibid[oa] (?:el |su )?uso comerc|proibid[oa] (?:o )?uso comerc"
    r"|vietato l uso commerc|kein(?:e|en|er)? kommerz")
# Wording that allows a use, or says a copy was left unchanged. It is cut out before names and bans are looked for.
FINE = (
    r"(?:both )?non commercial(?: use)? (?:and|or|&|as well as) commercial|(?:both )?commercial(?: use)? (?:and|or|&|as well as) non commercial"
    r"|commercial/non ?commercial|no commercial(?: use)? (?:restrict|limit)\w*|no commercial licen[sc]e (?:is )?(?:required|needed)"
    r"|no (?:derivatives?|derivative works?|modifications?)(?: works?)? (?:(?:were|was|have been) )?"
    r"(?:made|created|required|needed|restrictions?|limits?|limitations?)")


def _fold(text):
    text = "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))
    return re.sub("[‐‑‒–—―─−]", "-", text.replace("œ", "oe").replace("ł", "l").replace("ı", "i"))


def _loose(words):
    return _fold(words).replace(" ", "[^a-z0-9]{0,3}")


_NAME = re.compile(rf"(?<![^\W_])(?:{_loose(NAMES)})|{_fold(CJK_NAMES)}")
_BAN = re.compile(rf"(?<![^\W_])(?:{BANS.replace(' ', '[^a-z0-9]{1,3}')})")
_FINE = re.compile(rf"(?<![^\W_])(?<!attribution[ -])(?<!attribution - )(?:{FINE.replace(' ', '[ -]').replace('non[ -]commercial', 'non[ -]?commercial')})(?! licen)")
_CLAUSE = re.compile(r"([.;,]\s| but | if | unless | provided )")
_REFUSED = re.compile(r"\b(?:not|never|prohibited|forbidden|cannot)\b")
_LINK = re.compile(r"(?:https?:)?//[^\s\"'<>]+|(?<![\w.-])(?:[a-z0-9-]{1,63}\.){1,5}[a-z]{2,20}/[^\s\"'<>]+", re.I)
_HOSTS = {                                                                   # host: folder, what an NC or ND identifier looks like
    "creativecommons.org": ("licenses", r"(?:(?:by|sa)[-_ ]?)*n[cd](?:[-_ ]?(?:by|nc|nd|sa))*|nc-sampling\+"),
    "spdx.org": ("licenses", r"cc-(?:by-)?n[cd](?:-(?:nc|nd|sa))*-\d.*"),
    "rightsstatements.org": ("vocab page", r"(?:no|in)c-nc"),
}
_STATEMENT = re.compile(r"(?<![^\W_])(?:no|in)c-nc(?![^\W_])")             # NoC-NC and InC-NC, from rightsstatements.org
_TOKEN = re.compile(r"[a-zß-ɏ]+|\d+(?:[./]\d+)*|[^\W\d_]")
_CODE = re.compile(r"(?:cc)?by(?:nc|nd|sa)*|cc(?:nc|nd|sa)+|cc|nc|nd|sa")
_MORE = re.compile(r"n[cd](?:nc|nd|sa)*|sa|by(?:nc|nd|sa)*")                 # after another code. NCSA alone is a software license

_LICENSE = {"license", "licence", "licenses", "licences", "lizenz", "licencia", "licenza", "licentie", "licenca"}
_KIND = _LICENSE | {"international", "unported", "generic", "only", "igo", "terms"}        # words that can follow a code
_AFTER = _KIND | {"via", "from", "for", "with", "by", "and", "or", "in", "on", "as", "unless", "per", "to", "at", "photo", "music"}
_PORTS = set("ar au at be br bg ca cl cn cr hr cz dk ec eg ee fi fr de gr gt hk hu ie il it jp lu mt mx nl nz pe ph pl pt pr ro rs "
             "sg za kr es se ch tw th ug uk us vn".split())                    # countries with their own version of the licenses
_PLACE = {"state", "university", "museum", "college", "department", "dept", "records", "public", "zoo", "band", "press", "library"}


def restricted(*texts):
    """True when any license text or license link names NC or ND terms."""
    return any(isinstance(text, str) and _one(text) for text in texts)


def _one(text):
    for link in _LINK.findall(text):
        if _license_link(link):
            return True
    shouted = text.lstrip(" ([").startswith("BY")                               # BY NC applies, not By ND Smith
    text = re.sub(r"creative[\s_-]?commons", " cc ", _fold(_LINK.sub(" | ", text)))
    words = " ".join(text.split())
    plain = "".join(part if _REFUSED.search(part) else _FINE.sub("|", part) for part in _CLAUSE.split(words))
    return bool(_NAME.search(plain) or _BAN.search(plain) or _STATEMENT.search(words) or _codes(words, shouted))


def _license_link(link):
    try:
        parts = urlsplit(link if "//" in link else f"//{link}")
        folder, name = _HOSTS[(parts.hostname or "").removeprefix("www.")]
    except (KeyError, ValueError):
        return False
    path = parts.path.split("/")
    return len(path) > 2 and path[1].lower() in folder.split() and bool(re.fullmatch(name, _fold(unquote(path[2]))))


def _codes(text, shouted=False):
    """Read license codes word by word. gaps[i] is what stands before words[i]."""
    words, gaps, end = [], [], 0
    for m in _TOKEN.finditer(text):
        words.append(m[0])
        gaps.append(text[end:m.start()])
        end = m.end()
    gaps.append(text[end:])
    i = 0
    while i < len(words):
        if not _CODE.fullmatch(words[i]):
            i += 1
            continue
        j = i + 1
        while j < len(words) and _MORE.fullmatch(words[j]) and _joins(words[j - 1], gaps[j], words[j], gaps[j + 1]):
            j += 1
        if _license(words, gaps, i, j, shouted):
            return True
        i = j
    return False


def _joins(before, gap, word, after):
    if (word == "by" and before != "cc"):
        return False
    if before == "cc" and word.startswith("by"):
        return "," not in gap
    if gap.strip() in ("(", "["):
        return after[:1] in (")", "]")
    return gap.strip(" )]") in ("", "-", "_", "/", "·", "•") or gap in (".", ":", "·", "•") or (before == "cc" and gap.strip() == ":")


def _license(words, gaps, i, j, shouted):
    run = words[i:j]
    codes = re.findall("cc|by|nc|nd|sa", " ".join(run))
    after, gap = (words[j] if j < len(words) else ""), gaps[j]
    if codes[-1:] == ["by"] and gap.strip() == "," and after in ("nc", "nd") and "cc" in codes:          # CC BY, NC, SA 4.0
        return bool(j + 1 < len(words) and _CODE.fullmatch(words[j + 1]) or _version(words, gaps, j + 1)[0])
    if not {"nc", "nd"} & set(codes):
        return False
    before = words[i - 1] if i else ""
    lead = gaps[i]
    version, rest = _version(words, gaps, j)
    kind = after in _KIND and not gap.strip(" -")
    stops = not after or bool(gap.strip(" -_"))
    if gap in (".", "@") and after:                                                                       # NC.gov
        stops = False
    glued = any(re.fullmatch("[-_/.:·•]?", gaps[k]) for k in range(i + 1, j)) or any(len(w) > 2 for w in run)
    label = before in _LICENSE and lead.strip() in (":", "=")
    place = after in _PLACE and gap == " " and not glued and not label and len(set(codes) - {"cc"}) < 3        # CC BY NC State
    if not lead.strip(" -_()[]{}*\"'") and not i and j + bool(version) >= len(words) and not gaps[-1].strip(" -_()[]{}*\"'."):
        return True                                                                                        # the whole text
    if "cc" in codes and ("by" in codes or glued):
        return not place
    if "cc" in codes:
        return version or kind or stops
    if glued and (len(codes) > 2 or not after or version or kind or not re.fullmatch("[-_/.]", gap)):    # not by-nd-studios
        return True
    credit = bool(before) and not lead.strip() and before not in _LICENSE | {"under", "a", "the"}         # Photo by NC
    if codes[0] == "by":
        if credit:
            return before in ("licensed", "licenced") and (version or len(codes) > 2)
        said = label or before == "under" or (not i and shouted)
        return version or kind or stops or len(codes) > 2 or after in _AFTER or (said and not place)
    if len(codes) > 1:                                                                                     # NC SA 4.0
        return version
    if version:                                                                                            # ND 4.0, but not ND 2.5 miles
        return rest
    if label:                                                                                              # License: NC
        return not place
    if before == "attribution" and lead.strip() in ("", "-", "/"):                                       # Attribution - NC - ShareAlike
        return not after or gap.strip() in ("-", "/")
    return after in _LICENSE and gap == " " and (len(words) == j + 1 or words[j + 1] == "only" or bool(gaps[j + 1].strip()))


def _version(words, gaps, j):
    """Whether a Creative Commons version follows, and whether the text then stops or goes on like a license."""
    gap = gaps[j]
    if j < len(words) and words[j] == "v" and gap.strip(" -_") == "" and gaps[j + 1] == "":
        j, gap = j + 1, ""
    if j >= len(words) or gap.strip(" ") not in ("", "-", "_"):
        return False, False
    short = re.fullmatch("[1-4]", words[j]) and (gap == "" or words[j - 1] in ("nc", "nd", "sa") and words[j - 2:j - 1] != [])
    if not re.fullmatch(r"[1-4]\.[0-5]", words[j]) and not short:
        return False, False
    after = words[j + 1] if j + 1 < len(words) else ""
    rest = not after or bool(gaps[j + 1].strip()) or after in _KIND or after in _PORTS
    return True, rest and (gap == "" or "." in words[j])
