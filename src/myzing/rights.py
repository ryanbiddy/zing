"""One rights rule for the footage, pictures and music Zing edits.

NonCommercial (NC) and NoDerivatives (ND) licenses are refused unless the user
records who gave permission. Rights nobody can name are used only when someone
says "unknown", and the receipt repeats it. A label records a claim. It does not
grant rights.
"""
from __future__ import annotations

import re

RIGHTS = ("own", "licensed", "permission", "unknown")
NAMED = ("cleared", "attribution")                  # license text that allows reuse and changes
RECORD = "Record who gave permission and when, for example \"Jane Doe, email, 2026-12-01\""
SAY_RIGHTS = ("Say who holds the rights to this source. Add {} own, licensed, permission or unknown. "
              "Unknown is allowed, and every receipt will show it.")
# NC and ND also spell places and names ("Charlotte, NC"), so a code counts only inside a license code.
_CODE = re.compile(r"(?<![^\W_])(?:(?:cc|by|nc|nd|sa)[\s_./:-]*)+(?=\d|[^\w]|_|$)", re.I)
_WORDS = re.compile(
    r"\bno[\s_]+commercial(?![\s_-]+(?:restriction|limit))|\bnon[\s_-]*commerci|\bnocomm?ercial|\bno[\s_-]comercial"
    r"|\bnot[\s_-]+for[\s_-]+commerc|\b(?:n[aã]o)[\s_-]*comercial|\bpas[\s_-]+d.[\s_-]*utilisation[\s_-]+commerc"
    r"|\bnicht[\s_-]*kommerz|\bniet[\s_-]*commerc"
    r"|\bnon?[\s_-]*(?:opere[\s_-]+)?deriv|\bs(?:in|em)[\s_-]*(?:obras?[\s_-]*)?deriv|\bpas[\s_-]+de[\s_-]+modif"
    r"|\bkeine[\s_-]+bearbeit|\bgeen[\s_-]+afgeleid", re.I)


def restricted(*texts) -> bool:
    """True when any license text or license URL names NC or ND terms."""
    for text in texts:
        if not isinstance(text, str):
            continue
        text = text.replace("_", " ")
        if _WORDS.search(text):
            return True
        for run in _CODE.finditer(text):
            codes = re.findall(r"cc|by|nc|nd|sa", run[0].lower())
            if not {"nc", "nd"} & set(codes):
                continue
            joined = re.search(r"by[./-]?(?:nc|nd)|(?:nc|nd)[./-]?(?:sa|nc|nd)", run[0], re.I)
            if "cc" in codes or joined or run[0].strip(" ./:-") == text.strip(" ./:-0123456789"):
                return True
    return False


def brief(text) -> str:
    """At most 300 characters of a license text, always including the NC or ND terms if it has any."""
    text = str(text or "")
    if restricted(text[:300]) or not restricted(text):
        return text[:300]
    parts = (text[i:i + 300] for i in range(0, len(text), 150))
    return next((part for part in parts if restricted(part)), "NonCommercial or NoDerivatives terms")


def recheck(record) -> str:
    """Apply the rule to a saved project, which may be older than the rule or edited by hand."""
    record = record if isinstance(record, dict) else {}
    permission = record.get("permission") or ""
    said = isinstance(permission, str) and permission.strip()
    return settle(record.get("license") or "", rights=record.get("rights") or (None if said else "unknown"),
                  permission=permission, record="permission")


def settle(license="", *, named="unknown", rights=None, permission="", say="rights", record="permission") -> str:
    """The rights label a receipt keeps, or a ValueError that says what to add.

    named is what the license text itself allows (see NAMED). say and record are
    the caller's names for the two statements, such as --rights and --permission.
    """
    if rights is not None and rights not in RIGHTS:
        raise ValueError(f"{say} must be one of {', '.join(RIGHTS)}")
    if not isinstance(permission, str) or len(permission) > 300:
        raise ValueError(f"{record} must be text of up to 300 characters")
    if permission.strip():
        if rights == "unknown":
            raise ValueError(f"{record} records permission, so {say} cannot be unknown")
        rights = rights or "permission"
    if restricted(license):
        if rights != "own" and not permission.strip():
            raise ValueError("NC, ND and unknown licenses are refused without recorded permission. "
                             f"{license.strip()[:100]!r} does not let you edit and publish this. "
                             f"{RECORD} in {record}, or use something else")
        return rights
    if rights:
        return rights
    if named in NAMED:
        return named
    raise ValueError(f"NC, ND and unknown licenses are refused. If nobody knows who holds the rights, say so with "
                     f"{say} \"unknown\" and the receipt will show it. Otherwise give {', '.join(RIGHTS[:3])}")
