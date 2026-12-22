from types import SimpleNamespace

import pytest

from astrbot.core.message.components import (
    ActionRow,
    At,
    AtAll,
    Button,
    Face,
    File,
    Image,
    Json,
    Location,
    Music,
    Node,
    Nodes,
    Plain,
    Poke,
    Reply,
    Share,
)
from astrbot.dashboard.services.open_api_service import (
    build_im_message_chain_from_payload,
)


async def _no_attachment(_):
    return None


@pytest.mark.asyncio
async def test_im_payload_keeps_plain_string_and_legacy_parts(tmp_path):
    image_path = tmp_path / "chart.png"
    image_path.write_bytes(b"png")

    async def get_attachment(attachment_id):
        if attachment_id == "att-1":
            return SimpleNamespace(
                attachment_id="att-1",
                type="image",
                path=str(image_path),
            )
        return None

    plain_chain = await build_im_message_chain_from_payload(
        "  hello  ",
        get_attachment_by_id=get_attachment,
    )
    assert [type(c) for c in plain_chain.chain] == [Plain]
    assert plain_chain.chain[0].text == "hello"

    legacy_chain = await build_im_message_chain_from_payload(
        [
            {"type": "plain", "text": "see "},
            {"type": "image", "attachment_id": "att-1"},
            {"type": "reply", "message_id": "m-1", "selected_text": "older"},
        ],
        get_attachment_by_id=get_attachment,
    )
    assert [type(c) for c in legacy_chain.chain] == [Plain, Image, Reply]
    assert legacy_chain.chain[1].path == str(image_path.resolve())
    assert legacy_chain.chain[2].message_str == "older"


@pytest.mark.asyncio
async def test_im_payload_builds_standard_components_in_order():
    chain = await build_im_message_chain_from_payload(
        [
            {"type": "plain", "text": "alert "},
            {"type": "at", "qq": "123"},
            {"type": "at_all"},
            {"type": "face", "id": 14},
            {"type": "share", "url": "https://example.com", "title": "Report"},
            {"type": "location", "lat": 31.2, "lon": 121.5},
            {"type": "music", "id": 7},
            {"type": "json", "data": {"app": "demo"}},
        ],
        get_attachment_by_id=_no_attachment,
    )

    assert [type(c) for c in chain.chain] == [
        Plain,
        At,
        AtAll,
        Face,
        Share,
        Location,
        Music,
        Json,
    ]
    assert str(chain.chain[1].qq) == "123"
    assert isinstance(chain.chain[2], AtAll)
    assert str(chain.chain[2].qq) == "all"
    assert chain.chain[3].id == 14
    assert chain.chain[4].url == "https://example.com"
    assert chain.chain[5].lat == 31.2
    assert chain.chain[6].id == 7
    assert chain.chain[7].data == {"app": "demo"}


@pytest.mark.asyncio
async def test_im_payload_accepts_data_object_and_json_data_field():
    chain = await build_im_message_chain_from_payload(
        [
            {"type": "reply", "data": {"id": "m-2"}},
            {"type": "at", "data": {"qq": "42"}},
            {"type": "plain", "data": {"text": "ping"}},
            {"type": "json", "data": {"app": "card"}},
        ],
        get_attachment_by_id=_no_attachment,
    )

    assert [type(c) for c in chain.chain] == [Reply, At, Plain, Json]
    assert chain.chain[0].id == "m-2"
    assert str(chain.chain[1].qq) == "42"
    assert chain.chain[2].text == "ping"
    assert chain.chain[3].data == {"app": "card"}


@pytest.mark.asyncio
async def test_im_payload_builds_nested_nodes_and_buttons():
    chain = await build_im_message_chain_from_payload(
        [
            {
                "type": "actionrow",
                "buttons": [
                    {
                        "id": "open",
                        "label": "Open",
                        "action": {"type": "url", "url": "https://example.com"},
                    },
                    {
                        "type": "button",
                        "data": {
                            "id": "ack",
                            "label": "Ack",
                            "action": {"type": "callback", "data": {"ok": True}},
                        },
                    },
                ],
            },
            {
                "type": "node",
                "name": "bot",
                "uin": "10001",
                "content": [
                    {"type": "plain", "text": "line"},
                    {"type": "image", "data": {"file": "base64://YWJj"}},
                ],
            },
            {
                "type": "nodes",
                "nodes": [
                    {
                        "type": "node",
                        "name": "other",
                        "uin": "10002",
                        "content": [{"type": "text", "data": {"text": "inner"}}],
                    }
                ],
            },
        ],
        get_attachment_by_id=_no_attachment,
    )

    row, node, nodes = chain.chain
    assert isinstance(row, ActionRow)
    assert [button.id for button in row.buttons] == ["open", "ack"]
    assert all(isinstance(button, Button) for button in row.buttons)
    assert isinstance(node, Node)
    assert [type(c) for c in node.content] == [Plain, Image]
    assert node.content[0].text == "line"
    assert node.content[1].file == "base64://YWJj"
    assert isinstance(nodes, Nodes)
    assert isinstance(nodes.nodes[0], Node)
    assert nodes.nodes[0].content[0].text == "inner"

    alias_chain = await build_im_message_chain_from_payload(
        [
            {
                "type": "nodes",
                "messages": [
                    {
                        "type": "node",
                        "data": {
                            "user_id": "7",
                            "nickname": "sender",
                            "content": [{"type": "plain", "text": "aliased"}],
                        },
                    }
                ],
            }
        ],
        get_attachment_by_id=_no_attachment,
    )
    alias_node = alias_chain.chain[0].nodes[0]
    assert alias_node.uin == "7"
    assert alias_node.name == "sender"
    assert alias_node.content[0].text == "aliased"


@pytest.mark.asyncio
async def test_im_payload_accepts_remote_media_and_poke():
    chain = await build_im_message_chain_from_payload(
        [
            {"type": "image", "url": "https://example.com/a.png"},
            {"type": "image", "data": {"file": "base64://YWJj"}},
            {"type": "file", "name": "log.txt", "url": "https://example.com/log.txt"},
            {
                "type": "file",
                "name": "flat.txt",
                "file": "https://example.com/flat.txt",
            },
            {"type": "poke", "data": {"type": "126", "id": "123"}},
        ],
        get_attachment_by_id=_no_attachment,
    )

    assert [type(c) for c in chain.chain] == [Image, Image, File, File, Poke]
    assert chain.chain[0].url == "https://example.com/a.png"
    assert chain.chain[1].file == "base64://YWJj"
    assert chain.chain[2].url == "https://example.com/log.txt"
    assert chain.chain[3].url == "https://example.com/flat.txt"
    assert chain.chain[4].target_id() == "123"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (
            [{"type": "unknown_component"}],
            "unsupported message part type: unknown_component",
        ),
        (
            [{"type": "buttoninteraction", "data": {}}],
            "unsupported message part type: buttoninteraction",
        ),
        ([{"type": "image", "file": "/etc/passwd"}], "must be an http"),
        ([{"type": "image", "file": "file:///etc/passwd"}], "must be an http"),
        ([{"type": "file", "name": "x", "file": "/etc/passwd"}], "must be an http"),
        ([{"type": "at", "data": "123"}], "'data' must be an object"),
        ([{"type": "at"}], "invalid at part"),
        ([{"type": "plain", "text": ""}], "Message content is empty"),
        ([{"type": "reply", "data": {"id": "1"}}], "Message content is empty"),
        ([{"type": "node", "content": "not-a-list"}], "'content' must be a list"),
        (["not-an-object"], "message part must be an object"),
    ],
)
async def test_im_payload_rejects_invalid_parts(payload, message):
    with pytest.raises(ValueError, match=message):
        await build_im_message_chain_from_payload(
            payload,
            get_attachment_by_id=_no_attachment,
        )
