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
_RESTRICTED = re.compile(r"(?<![^\W_])(?:nc|nd)(?![^\W_])|\b(?:non|no|not[\s_-]+for)[\s_-]*commercial"
                         r"|no[\s_-]*deriv", re.I)


def restricted(*texts) -> bool:
    """True when any license text or license URL names NC or ND terms."""
    return any(isinstance(text, str) and _RESTRICTED.search(text) for text in texts)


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
