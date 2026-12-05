"""Story's shipped visual tokens and font assets, without a browser or renderer."""
from __future__ import annotations

from myzing.factory import render


def luminance(color):
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in channels]
    return sum(c * weight for c, weight in zip(linear, (.2126, .7152, .0722)))


def test_story_caption_behavior_inherits_desk(zing_workspace):
    desk, story = render.theme("desk"), render.theme("story")
    fields = {key for key in desk if key.startswith("cap_")}
    fields.update(("captions", "motion", "solo_fill", "progress"))
    assert {key: story[key] for key in fields} == {key: desk[key] for key in fields}
    assert story["cap_ink"] == story["cap_on"] == "#FFFFFF"


def test_story_claim_and_facts_have_readable_contrast(zing_workspace):
    story = render.theme("story")
    for ink, background in (("story_claim_ink", "story_claim_bg"), ("story_ink", "story_bg")):
        light, dark = sorted((luminance(story[ink]), luminance(story[background])), reverse=True)
        assert (light + .05) / (dark + .05) >= 4.5
    red = story["story_claim_bg"]
    assert int(red[1:3], 16) > max(int(red[3:5], 16), int(red[5:7], 16))
    assert story["story_claim_ink"] == "#FFFFFF"


def test_story_serif_is_bundled_and_licensed(zing_workspace):
    story = render.theme("story")
    assert story["story_font"] == "Instrument Serif"
    assert render.check_pack("story") == []
    font = render.data_path("../fonts/InstrumentSerif-Regular.ttf")
    assert font.is_file() and font.stat().st_size > 0
    license_text = render.data_path("../fonts/InstrumentSerif-OFL.txt").read_text(encoding="utf-8")
    assert "SIL OPEN FONT LICENSE Version 1.1" in license_text
    assert "Copyright 2022 The Instrument Serif Project Authors" in license_text
