import pytest

from myzing.factory import render
from test_factory_caption_craft import words
from test_factory_caption_faces import data
from test_factory_looks import scene


def test_reenact_pack_and_logo_validation():
    pack = render.theme("reenact")
    assert render.check_pack("reenact") == []
    assert pack["cap_font"] == "Lilita One" and pack["cap_glow"] and pack["scenes"]
    assert pack["cap_accents"] == ["#FF2D2D", "#39FF14", "#22E5FF"]
    assert render.check_pack({"logo_pos": "under-captions"}) == []
    assert render.check_pack({"logo_pos": "center"})
    assert render.check_pack({**pack, "cap_accents": []})
    assert render.check_pack({**pack, "logo_opacity": 2})


@pytest.mark.parametrize("shape", ["9x16", "1x1", "16x9"])
def test_glow_pages_stay_fixed_over_scene_and_speaker(shape):
    pack = render.theme("reenact")
    rows = words("We write C++. It costs $12.50. Then go home. See you soon. Here we are.")
    value = data(shape=shape, theme=pack, words=rows, scenesDir="stills", sceneTag=True,
                 scenes=[{"id": "station", "attachment": {"kind": "generated", "width": 720, "height": 1280, "file": "station.png"}}],
                 shots=[{"layout": "solo", "from": 0, "to": .8}, {"layout": "scene", "scene": "station", "from": .8, "to": 6}])
    result = scene(value, """
      D.logo = {pos:'under-captions',h:100,src:'mark.png'};
      $('logo').naturalWidth = 200; $('logo').naturalHeight = 100;
      preparePop();
      const pages = [];
      for (const page of popPages) {
        await window.seek(page[0].from);
        pages.push({top:popTop, svg:$('cap').firstChild.innerHTML});
      }
      const samples = [];
      for (const t of [1.5, 3, .1]) {
        await window.seek(t);
        samples.push({photo:$('sceneStill').style.display, fit:$('scenePhoto').style.objectFit,
          logo:$('logo').style.opacity, left:parseFloat($('logo').style.left),
          width:parseFloat($('logo').style.width), tag:$('sceneTag').style.display,
          zoom:$('scenePhoto').style.transform, visible:$('cap').style.opacity});
      }
      D.sceneTag = false; await window.seek(1.5);
      console.log(JSON.stringify({pages,samples,hidden:$('sceneTag').style.display,lead:popSpec().lead,
        cues:window.captionCues().map(r=>r.text)}));
    """)
    assert len(result["pages"]) >= 3
    for i, page in enumerate(result["pages"]):
        center = value["H"] * (.52 if shape == "9x16" else .76)
        assert page["top"] + result["lead"] == pytest.approx(center)
        assert pack["cap_accents"][i % 3] in page["svg"]
        assert "filter:drop-shadow" in page["svg"]
    assert "C++" in " ".join(result["cues"]) and "$12.50" in " ".join(result["cues"])
    first, later, back = result["samples"]
    assert first["tag"] == first["photo"] == later["photo"] == "block"
    assert back["tag"] == back["photo"] == result["hidden"] == "none"
    assert first["fit"] == ("contain" if shape == "16x9" else "cover")
    assert first["zoom"] != later["zoom"]
    for frame in result["samples"]:
        assert frame["left"] + frame["width"] / 2 == pytest.approx(value["W"] / 2)
        assert frame["logo"] == .35 and frame["visible"] == 1
