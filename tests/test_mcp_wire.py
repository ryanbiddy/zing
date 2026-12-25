"""Compare product wire bytes to the pre-port SDK 1 capture."""
import copy
import difflib
import hashlib
import json

import pytest

from mcp_wire import (
    FIXTURES, LEGACY_VERSIONS, MODERN_VERSION, StdioClient, canonical,
    modern_params, normalize, rpc,
)

pytest.importorskip("mcp", reason='install "myzing[mcp]" for wire tests')
GOLDEN = json.loads((FIXTURES / "sdk1.json").read_text(encoding="utf-8"))["exchanges"]

COPY1 = json.loads((FIXTURES / "copy1.json").read_text(encoding="utf-8"))

def without_protect(tool):
    """POLISH1 added an optional protect argument (and one description
    sentence) to still_concepts and meme_render; compare everything else."""
    from myzing.mcp_server import PROTECT_DESCRIPTIONS

    if tool["name"] not in PROTECT_DESCRIPTIONS:
        return tool
    tool = copy.deepcopy(tool)
    assert PROTECT_DESCRIPTIONS[tool["name"]] in tool["description"]
    tool["description"] = tool["description"].replace(PROTECT_DESCRIPTIONS[tool["name"]], "")
    assert "protect" in tool["inputSchema"]["properties"]
    del tool["inputSchema"]["properties"]["protect"]
    return tool


def split_titles(schema):
    """Return a JSON Schema without its titles, and how many it had. A property
    that is itself named "title" is data, so it stays."""
    if isinstance(schema, list):
        parts = [split_titles(item) for item in schema]
        return [part for part, _ in parts], sum(count for _, count in parts)
    if not isinstance(schema, dict):
        return schema, 0
    kept, count = {}, 0
    for key, value in schema.items():
        if key == "title" and isinstance(value, str):
            count += 1
        elif key in {"properties", "$defs"}:
            kept[key] = {}
            for name, item in value.items():
                kept[key][name], found = split_titles(item)
                count += found
        elif key in {"default", "enum", "const", "examples", "required"}:
            kept[key] = value
        else:
            kept[key], found = split_titles(value)
            count += found
    return kept, count


def match_generated_titles(actual_tools, expected_tools):
    """SDK 2.4 stopped generating schema titles ("Slug" for slug). Compare them
    byte for byte when the SDK sends them, and accept only their complete absence."""
    schemas = [(tool, key) for tool in actual_tools for key in ("inputSchema", "outputSchema") if key in tool]
    if any(split_titles(tool[key])[1] for tool, key in schemas):
        return
    for tool in expected_tools:
        for key in ("inputSchema", "outputSchema"):
            if key in tool:
                tool[key] = split_titles(tool[key])[0]


def match_compact_text(actual_content, expected_content):
    """SDK 2.4 writes a tool's JSON text without indentation. Accept that one
    form of the same values in the same order; any other text still differs."""
    for got, want in zip(actual_content, expected_content):
        if want.get("type") != "text" or not want["text"].startswith(("{", "[")):
            continue
        compact = json.dumps(json.loads(want["text"]), separators=(",", ":"), ensure_ascii=False)
        if got.get("text") == compact:
            want["text"] = compact


def assert_wire(actual, expected):
    # The SDK1 capture is immutable historical evidence. MUSIC1/CARD1 add tools;
    # FACTORY1 adds the factory_* tools the same way (tests/test_factory.py).
    # continue comparing every original tool byte, and test the addition via
    # the current registry/stdio pins and test_music.py. POLISH1's protect
    # argument is stripped the same way and tested in test_meme_protect.py.
    # REL1 adds the distribution version to prompt frontmatter. The individual
    # prompt contract/version stays byte-identical to the SDK1 evidence.
    # Release parity is checked separately in test_release_packaging.py.
    from myzing import __version__

    def without_release_stamp(value):
        if isinstance(value, str):
            return value.replace(f"release_version: {__version__}\n", "").replace(
                f"release_version: {__version__}\\n", "")
        if isinstance(value, list):
            return [without_release_stamp(item) for item in value]
        if isinstance(value, dict):
            return {key: without_release_stamp(item) for key, item in value.items()}
        return value

    actual = without_release_stamp(copy.deepcopy(actual))
    if isinstance(actual, dict) and isinstance(actual.get("result"), dict) and "tools" in actual["result"]:
        actual["result"]["tools"] = [without_protect(t) for t in actual["result"]["tools"]
                                     if t["name"] not in {"music_check", "zing_explain", "zing_studio", "zing_studio_run", "zing_moments",
                                                         "factory_new", "factory_run", "factory_status", "factory_prompt",
                                                         "factory_answer", "factory_clip", "factory_edit",
                                                         "story_new", "story_check", "story_build", "story_status",
                                                         "lesson_new", "lesson_check", "lesson_build", "lesson_status",
                                                         "cover_new", "cover_check", "cover_render"}]
        for tool in actual["result"]["tools"]:
            # Tool hints are new metadata; test_mcp_annotations.py pins their values.
            hints = tool.pop("annotations")
            assert {"readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"} <= set(hints)
            if tool["name"] in {"save_judgment", "get_frames"}:
                from myzing.mcp_server import GENERATION_DESCRIPTIONS
                added = GENERATION_DESCRIPTIONS[tool["name"]]
                assert added in tool["description"]
                tool["description"] = tool["description"].replace(added, "")
                option = tool["inputSchema"]["properties"].pop("generation")
                assert option["type"] == "string" and option["default"] == ""
                assert "generation" not in tool["inputSchema"].get("required", [])
            if tool["name"] == "study_video":
                option = tool["inputSchema"]["properties"].pop("save_source_to_uoink")
                assert option["type"] == "boolean" and option["default"] is False
                assert "save_source_to_uoink" not in tool["inputSchema"].get("required", [])
            if tool["name"] in {"study_video", "study_uoink_item", "match_start"}:
                # DOGFOOD2 adds optional reference trims. Preserve the historical
                # schema and pin the new fields' optional/default behavior.
                for name in ("ref_start", "ref_end", "reference_range"):
                    option = tool["inputSchema"]["properties"].pop(name)
                    assert option["default"] is None
                    assert name not in tool["inputSchema"].get("required", [])
                    assert {part["type"] for part in option["anyOf"]} == (
                        {"string", "null"} if name == "reference_range" else {"string", "number", "null"})
            if tool["name"] == "match_start":
                color = tool["inputSchema"]["properties"].pop("color")
                assert color["default"] == "source" and color["enum"] == ["source", "reference"]
                assert "color" not in tool["inputSchema"].get("required", [])
                # STUDIO1 adds an optional adapter argument. The historical
                # input fields and their required/default behavior stay pinned.
                option = tool["inputSchema"]["properties"].pop("studio_options")
                assert option["default"] is None
                assert "studio_options" not in tool["inputSchema"].get("required", [])
    # COPY1 changes only these reviewed copy fields. Pin their new values
    # exactly; preserve SDK1 as historical evidence and diff every other byte.
    expected = copy.deepcopy(expected)
    if isinstance(expected, dict) and isinstance(expected.get("result"), dict):
        result = expected["result"]
        if "instructions" in result:
            result["instructions"] = COPY1["instructions"]
        for tool in result.get("tools", []):
            if tool["name"] in COPY1["tool_descriptions"]:
                tool["description"] = COPY1["tool_descriptions"][tool["name"]]
        if "tools" in result:
            match_generated_titles(actual["result"]["tools"], result["tools"])
        payload = result.get("structuredContent", {})
        if payload.get("state") == "absent" and "missing-wire-fixture" in payload.get("error", ""):
            payload["error"] = COPY1["missing_breakdown_error"]
            text_payload = json.loads(result["content"][0]["text"])
            text_payload["error"] = COPY1["missing_breakdown_error"]
            result["content"][0]["text"] = json.dumps(text_payload, indent=2)
        if "content" in result:
            match_compact_text(actual["result"]["content"], result["content"])
    actual, expected = canonical(actual), canonical(expected)
    assert actual == expected, "".join(difflib.unified_diff(
        expected.splitlines(True), actual.splitlines(True),
        fromfile="SDK 1 fixture", tofile="SDK 2 wire",
    ))


def legacy_expected(exchange, version):
    expected = copy.deepcopy(exchange["response"])
    if exchange["request"]["method"] == "initialize":
        expected["result"]["protocolVersion"] = version
        # SDK 2's native runner omits an absent experimental capability.
        assert expected["result"]["capabilities"].pop("experimental") == {}
    return expected


def test_sdk1_fixture_provenance():
    assert hashlib.sha256((FIXTURES / "sdk1.json").read_bytes()).hexdigest() == (
        "930e1f8711a27c8561a6ad4f92e26d74dfbea9915f967381163d49b193b1329d"
    )
    from test_mcp_stdio import EXPECTED_TOOLS
    tools = GOLDEN[2]["response"]["result"]["tools"]
    assert len(tools) == 32
    assert {tool["name"] for tool in tools} == EXPECTED_TOOLS - {"music_check", "zing_explain", "zing_studio", "zing_studio_run", "zing_moments",
                                                                 "factory_new", "factory_run", "factory_status", "factory_prompt", "factory_answer",
                                                                 "factory_clip", "factory_edit",
                                                                 "story_new", "story_check", "story_build", "story_status",
                                                                 "lesson_new", "lesson_check", "lesson_build", "lesson_status",
                                                         "cover_new", "cover_check", "cover_render"}
    assert len(GOLDEN[3]["response"]["result"]["prompts"]) == 5


def test_only_a_complete_absence_of_generated_titles_is_accepted():
    expected = copy.deepcopy(GOLDEN[2]["response"]["result"]["tools"])
    untitled = copy.deepcopy(expected)
    for tool in untitled:
        for key in ("inputSchema", "outputSchema"):
            if key in tool:
                tool[key], count = split_titles(tool[key])
                assert count
    match_generated_titles(untitled, reviewed := copy.deepcopy(expected))
    assert canonical(reviewed) == canonical(untitled)

    partial = copy.deepcopy(expected)
    del partial[0]["inputSchema"]["title"]
    match_generated_titles(partial, reviewed := copy.deepcopy(expected))
    assert reviewed == expected and canonical(reviewed) != canonical(partial)

    schema = {"title": "Args", "properties": {"title": {"title": "Title", "type": "string"}}}
    assert split_titles(schema) == ({"properties": {"title": {"type": "string"}}}, 2)


def test_compact_text_must_carry_the_same_values_in_order():
    def expected():
        return [{"type": "text", "text": '{\n  "a": 1,\n  "b": "\u00e9"\n}'}]

    for text, same in (('{"a":1,"b":"\u00e9"}', True), ('{"b":"\u00e9","a":1}', False), ('{"a":2,"b":"\u00e9"}', False)):
        actual, want = [{"type": "text", "text": text}], expected()
        match_compact_text(actual, want)
        assert (actual == want) is same


@pytest.mark.parametrize("version", LEGACY_VERSIONS)
def test_legacy_wire_fixture(tmp_path, version):
    with StdioClient(tmp_path) as client:
        for exchange in GOLDEN:
            request = copy.deepcopy(exchange["request"])
            if request["method"] == "initialize":
                request["params"]["protocolVersion"] = version
            response = client.exchange(request)
            actual = normalize(request, response, client.env) if response is not None else None
            assert_wire(actual, legacy_expected(exchange, version))


@pytest.mark.parametrize("opening", ["server/discover", "tools/list", "tools/call"])
def test_modern_handshake_and_wire_fixture(tmp_path, opening):
    from myzing import __version__

    with StdioClient(tmp_path) as client:
        init = legacy_expected(GOLDEN[0], LEGACY_VERSIONS[-1])["result"]
        first = {
            "server/discover": ({}, {"capabilities": init["capabilities"],
                                    "instructions": init["instructions"],
                                    "supportedVersions": [MODERN_VERSION]}),
            "tools/list": ({}, GOLDEN[2]["response"]["result"]),
            "tools/call": (GOLDEN[7]["request"]["params"], GOLDEN[7]["response"]["result"]),
        }[opening]
        cases = [(rpc(100, opening, first[0]), first[1])]
        cases += [(row["request"], row["response"]["result"]) for row in GOLDEN[2:]]
        for request, payload in cases:
            request = copy.deepcopy(request)
            request["params"] = modern_params(**request.get("params", {}))
            expected = copy.deepcopy(payload)
            expected.update(resultType="complete", _meta={
                "io.modelcontextprotocol/serverInfo": {"name": "zing", "version": __version__},
            })
            if request["method"] in {
                "server/discover", "tools/list", "prompts/list",
                "resources/list", "resources/templates/list",
            }:
                expected.update(ttlMs=0, cacheScope="private")
            actual = normalize(request, client.exchange(request), client.env)
            assert_wire(actual, {"jsonrpc": "2.0", "id": request["id"], "result": expected})


@pytest.mark.parametrize("modern", [False, True])
def test_real_entry_point_and_version_refusal(tmp_path, modern):
    """No injected doctor inputs here: launch the installed production CLI."""
    with StdioClient(tmp_path, fixture_inputs=False) as client:
        if not modern:
            request = copy.deepcopy(GOLDEN[0]["request"])
            # initialize always selects legacy, even with a modern version.
            request["params"]["protocolVersion"] = MODERN_VERSION
            result = client.exchange(request)["result"]
            assert result["protocolVersion"] == "2025-11-25"
            client.exchange(GOLDEN[1]["request"])
        else:
            result = client.exchange(rpc(1, "server/discover", modern_params()))["result"]
            assert result["supportedVersions"] == [MODERN_VERSION]
            bad = modern_params()
            bad["_meta"]["io.modelcontextprotocol/protocolVersion"] = "2099-01-01"
            error = client.exchange(rpc(2, "tools/list", bad))["error"]
            assert error["code"] == -32022
        params = {"name": "zing_status", "arguments": {}}
        result = client.exchange(rpc(3, "tools/call", modern_params(**params) if modern else params))["result"]
        payload = json.loads(result["content"][0]["text"])
        assert payload["ok"] and payload["workspace"]["breakdowns"] == 0
        assert result["structuredContent"] == payload
        checks = payload["environment"]["checks"]
        assert any(check["name"] == "uoink" and not check["ok"] for check in checks)


@pytest.mark.parametrize("field", ["instructions", "capabilities", "extra"])
def test_copy1_replay_rejects_unreviewed_changes(field):
    expected = legacy_expected(GOLDEN[0], LEGACY_VERSIONS[-1])
    actual = copy.deepcopy(expected)
    actual["result"]["instructions"] = COPY1["instructions"]
    assert_wire(actual, expected)
    actual["result"][field] = "unreviewed drift"
    with pytest.raises(AssertionError):
        assert_wire(actual, expected)
