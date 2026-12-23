"""The release must include every change above the previous release."""
import re

import pytest

from test_release_packaging import ROOT, load


def test_resurface_is_a_post_rc1_change():
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    before_rc1 = text.split("\n## 1.0.0rc1\n", 1)[0]
    assert "zing resurface" in before_rc1
    unreleased = re.search(r"^## Unreleased\n(.*?)(?=^## |\Z)", before_rc1, re.M | re.S)
    if unreleased and "zing resurface" in unreleased.group(1):
        with pytest.raises(ValueError, match="Fold Unreleased"):
            load("release_notes").notes("1.0.0rc1", text)


def rc1_notes():
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    start = text.index("\n## 1.0.0rc1\n")
    return load("release_notes").notes("1.0.0rc1", text[start:])


def test_rc1_range_covers_its_notes():
    section = rc1_notes()
    assert "zing resurface" not in section
    end = int(re.search(r"PRs #\d+ through #(\d+)", section).group(1))
    assert end >= max(map(int, re.findall(r"#(\d+)\b", section)))


@pytest.mark.parametrize("item", [
    "Keep original files when a copied match project omits them",
    "Reject invalid review ports",
    "Fit factory text cards",
    "Tighten automatic 9:16 match crops",
    "Keep match projects resumable",
    "zing explain --against",
    "Keep factory captions clear of faces",
    "zing factory serve",
    "Let moment suggestions cross sentence pauses",
    "Check supplied captions with up to five samples",
    "Group factory captions by phrase and pause",
    "Keep full meme and still topics",
    "Keep review headers compact",
    "Keep text cards and slides whole",
    "Add a long episode path",
    "PRs #401 through #611",
    "8.23.1 (#609)",
    "4.3.0 (#608)",
    "the `story` factory pack",
    "a sourced concept explainer with `zing lesson`",
])
def test_rc1_includes_november_9_changes(item):
    assert item in rc1_notes()


@pytest.mark.parametrize("text", [
    "## Unreleased\n- New fix #576\n## 1.0.0rc1\nPRs #401 through #575\n## 0.1.0\nOld.\n",
    "## Unreleased\n## 1.0.0rc1\nPRs #401 through #557\n- Fix #575\n## 0.1.0\nOld.\n",
])
def test_extraction_rejects_unfolded_or_truncated_release(text):
    with pytest.raises(ValueError):
        load("release_notes").notes("1.0.0rc1", text)


def test_previous_release_prs_do_not_extend_current_range():
    text = "## Unreleased\n## 1.0.0rc1\nPRs #401 through #575\n- Fix #575\n## 0.1.0\n- Old #900\n"
    assert "Old" not in load("release_notes").notes("1.0.0rc1", text)
