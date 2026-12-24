"""Regression tests for knowledge base chunkers."""

import pytest

from astrbot.core.knowledge_base.chunking.fixed_size import FixedSizeChunker
from astrbot.core.knowledge_base.chunking.markdown import MarkdownChunker
from astrbot.core.knowledge_base.chunking.recursive import RecursiveCharacterChunker


@pytest.mark.asyncio
async def test_fixed_size_chunker_stops_after_covering_the_input() -> None:
    chunker = FixedSizeChunker(chunk_size=5, chunk_overlap=3)

    assert await chunker.chunk("abcde") == ["abcde"]
    assert await chunker.chunk("abcdefgh") == ["abcde", "cdefg", "efgh"]


@pytest.mark.asyncio
async def test_markdown_chunker_heading_merge_depth_and_overlap():
    # Nested heading-only sections do not duplicate ancestors (#11798)
    assert await MarkdownChunker(chunk_size=1024).chunk(
        "# 配装推荐\n\n## 武器\n\n### 主武器\n\n正文\n"
    ) == ["# 配装推荐\n\n## 武器\n\n### 主武器\n正文"]
    assert await MarkdownChunker(chunk_size=1024).chunk(
        "# A\n\nintro\n\n## A\n\n### C\n\ntext\n"
    ) == ["# A\nintro", "A\n\n## A\n\n### C\ntext"]

    # Headings deeper than max_heading_depth stay in parent body (#10938)
    assert await MarkdownChunker(chunk_size=1024, max_heading_depth=2).chunk(
        "# Top\n\n## Sub\n\n### Deep\n\ndetails\n"
    ) == ["# Top\n\n## Sub\n### Deep\n\ndetails"]

    # Long ancestor heading scales overlap instead of raising ValueError (#9998)
    chunks = await MarkdownChunker(chunk_size=256, chunk_overlap=100).chunk(
        f"# {'A' * 200}\n\n## Child\n" + "B" * 600
    )
    assert chunks


@pytest.mark.asyncio
async def test_markdown_chunker_keeps_fence_with_info_string_inside_code() -> None:
    example = "# Example\n```markdown\n```python\n# code comment\nprint(1)\n```"
    following = "# Next section\nMore text"

    chunks = await MarkdownChunker().chunk(f"{example}\n\n{following}")

    assert chunks == [example, following]


@pytest.mark.asyncio
async def test_recursive_chunker_overlap_stays_within_chunk_size():
    text = "\n\n".join(f"p{i}-" + "a" * 35 for i in range(6))
    chunks = await RecursiveCharacterChunker(chunk_size=50, chunk_overlap=20).chunk(
        text
    )

    assert len(chunks) > 1
    assert all(len(c) <= 50 for c in chunks)


@pytest.mark.asyncio
async def test_markdown_chunker_repeats_table_header_across_chunks():
    header = "| 名称 | 类型 | 突破素材 | 备注 |"
    separator = "| --- | --- | --- | --- |"
    rows = [
        "| 断浪长鳍 | 双手剑 | 远海夷地的瑰宝 | 限定祈愿 |",
        "| 苇海信标 | 双手剑 | 混沌方舟 | 常驻祈愿 |",
        "| 裁叶萃光 | 单手剑 | 绿洲花园的追忆 | 限定祈愿 |",
        "| 苍古自由之誓 | 单手剑 | 风徽之翎 | 活动奖励 |",
        "| 千岩长枪 | 长柄武器 | 玄岩黑晶 | 常驻祈愿 |",
        "| 竭泽 | 弓 | 遗迹窥视者 | 钓鱼兑换 |",
        "| 饰铁之花 | 双手剑 | 猎鹰的羽毛 | 活动锻造 |",
        "| 腰包琥珀 | 法器 | 混沌回路 | 常驻祈愿 |",
        "| 髓刀 | 单手剑 | 苍鸦羽饰 | 限定祈愿 |",
        "| 星锋剑 | 单手剑 | 共鸣强化 | 特殊交互 |",
    ]
    doc = (
        "# 武器突破素材一览\n\n"
        "本节汇总各武器的突破素材与获取途径。\n\n"
        + "\n".join([header, separator, *rows])
        + "\n\n表格结束后的补充说明：以上素材按武器档位对应不同怪物掉落等级。\n"
    )

    chunks = await MarkdownChunker(chunk_size=120, chunk_overlap=20).chunk(
        doc, chunk_size=120, chunk_overlap=20
    )

    assert all(len(c) <= 120 for c in chunks)
    table_chunks = [c for c in chunks if c.startswith(header)]
    assert len(table_chunks) >= 2
    assert sum(c.count(header) for c in chunks) == len(table_chunks)
    assert sum(c.count(separator) for c in chunks) == len(table_chunks)
    for row in rows:
        assert sum(row in c for c in chunks) == 1
    for chunk in table_chunks:
        lines = chunk.split("\n")
        assert lines[0] == header
        assert lines[1] == separator
        assert all(line.startswith("|") and line.endswith("|") for line in lines[2:])
    assert chunks[0] == "# 武器突破素材一览\n本节汇总各武器的突破素材与获取途径。"
    assert (
        chunks[-1] == "表格结束后的补充说明：以上素材按武器档位对应不同怪物掉落等级。"
    )


@pytest.mark.asyncio
async def test_markdown_chunker_splits_long_table_row_with_column_context():
    header = "| 名称 | 描述 | 备注 |"
    separator = "| --- | --- | --- |"
    row = "| item | " + "长" * 200 + " | 尾部 |"
    doc = f"# T\n\n{header}\n{separator}\n{row}\n| next | short | tail |\n"

    chunks = await MarkdownChunker(chunk_size=80, chunk_overlap=10).chunk(
        doc, chunk_size=80, chunk_overlap=10
    )

    assert all(len(c) <= 80 for c in chunks)
    table_chunks = [c for c in chunks if c.startswith(header)]
    assert len(table_chunks) > 1
    assert sum(c.count("长") for c in chunks) == 200
    assert sum(c.count("尾部") for c in chunks) == 1
    for chunk in table_chunks:
        lines = chunk.split("\n")
        assert lines[0] == header
        assert lines[1] == separator
        assert lines[2].count("|") == 4
    assert all("item" in c for c in table_chunks if "长" in c)


@pytest.mark.asyncio
async def test_markdown_chunker_handles_tables_without_outer_pipes():
    doc = (
        "# T\n\nname | type\n--- | ---\n"
        + "\n".join(f"n{i} | t{i}" for i in range(12))
        + "\n"
    )

    chunks = await MarkdownChunker(chunk_size=50, chunk_overlap=5).chunk(
        doc, chunk_size=50, chunk_overlap=5
    )

    table_chunks = [c for c in chunks if "name | type" in c]
    assert len(table_chunks) >= 2
    assert all(c.startswith("name | type\n--- | ---") for c in table_chunks)
    assert all(len(c) <= 50 for c in chunks)


@pytest.mark.asyncio
async def test_markdown_chunker_leaves_tables_inside_fenced_code_alone():
    fake_table = "| a | b |\n| --- | --- |\n" + "\n".join(
        f"| {i} | x |" for i in range(20)
    )
    doc = f"# Code\n\n```\n{fake_table}\n```\n"

    chunks = await MarkdownChunker(chunk_size=80, chunk_overlap=10).chunk(
        doc, chunk_size=80, chunk_overlap=10
    )

    assert sum(c.count("| a | b |") for c in chunks) == 1
    assert all(len(c) <= 80 for c in chunks)


@pytest.mark.asyncio
async def test_markdown_chunker_keeps_small_table_in_one_chunk():
    doc = "# T\n\n| a | b |\n| --- | --- |\n| 1 | 2 |\n"

    assert await MarkdownChunker(chunk_size=100).chunk(doc) == [
        "# T\n| a | b |\n| --- | --- |\n| 1 | 2 |"
    ]


@pytest.mark.asyncio
async def test_markdown_chunker_table_chunks_fit_with_heading_context():
    doc = (
        "# Parent\n\n## Child\n\n| a | b |\n| --- | --- |\n"
        + "\n".join(f"| r{i} | text{i} |" for i in range(12))
        + "\n"
    )

    chunks = await MarkdownChunker(chunk_size=80, chunk_overlap=10).chunk(
        doc, chunk_size=80, chunk_overlap=10
    )

    assert all(len(c) <= 80 for c in chunks)
    table_chunks = [c for c in chunks if "| a | b |" in c]
    assert len(table_chunks) >= 2
    assert all(
        c.startswith("... Parent\n\n| a | b |\n| --- | --- |") for c in table_chunks
    )
