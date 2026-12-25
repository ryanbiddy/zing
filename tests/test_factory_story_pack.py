"""Story pack discovery and command contracts, without rendering or media probes."""
from __future__ import annotations

import argparse
import asyncio
import json

import pytest

from myzing.factory import command, pipeline, render


def test_story_pack_is_listed_and_keeps_desk_defaults(zing_workspace, capsys):
    assert command.run(["packs"]) == 0
    assert "story" in json.loads(capsys.readouterr().out)
    assert render.check_pack("story") == []
    theme = render.theme("story")
    assert theme["look"] == "story"
    assert theme["motion"] == "still" and theme["captions"] == "band"
    assert theme["cap_upper"] is False
    assert pipeline.SETTINGS["pack"] == "desk"
    assert pipeline.LAUNCH["pack"] == "launch"


@pytest.mark.parametrize("pack", ["story", "custom-pack"])
def test_factory_cli_accepts_story_and_user_packs(pack):
    parser = argparse.ArgumentParser()
    command._new_settings(parser)
    assert parser.parse_args(["--pack", pack]).pack == pack


def test_factory_mcp_passes_story_to_project_settings(tmp_path, monkeypatch):
    from myzing import mcp_server

    calls = []

    def create(project, media, **settings):
        calls.append(settings)
        return {"project": str(project)}

    monkeypatch.setattr(pipeline, "init", create)
    result = mcp_server.h_factory_new(str(tmp_path / "talk"), str(tmp_path / "episode.mp4"), rights="unknown", pack="story")
    assert result["ok"] is True
    assert calls[0]["pack"] == "story"


def test_factory_mcp_schema_advertises_story_and_accepts_user_packs():
    from myzing import mcp_server

    tools = asyncio.run(mcp_server.build_server().list_tools())
    tool = next(t for t in tools if t.name == "factory_new")
    schema = tool.model_dump(by_alias=True)["inputSchema"]
    pack = schema["properties"]["pack"]
    assert "story" in tool.description
    assert "enum" not in pack
    assert any(option.get("type") == "string" for option in pack["anyOf"])
