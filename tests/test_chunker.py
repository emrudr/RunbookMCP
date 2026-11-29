"""Unit tests for the Markdown heading-aware semantic chunker."""

import pytest

from app.services.chunker import chunk_markdown


def test_chunk_markdown_preserves_heading_breadcrumbs():
    md = (
        "# Payment Webhooks\n\nIntro paragraph.\n\n"
        "## Signature Verification\n\nUse HMAC-SHA256.\n\n"
        "### Replay Window\n\nReject timestamps older than 300 seconds.\n"
    )
    chunks = chunk_markdown(md, chunk_size=500, chunk_overlap=50)

    assert len(chunks) == 3
    assert chunks[0].heading == "Payment Webhooks"
    assert chunks[1].heading == "Payment Webhooks > Signature Verification"
    assert chunks[2].heading == "Payment Webhooks > Signature Verification > Replay Window"
    assert "[Payment Webhooks > Signature Verification]" in chunks[1].content
    assert [c.chunk_index for c in chunks] == [0, 1, 2]


def test_chunk_markdown_splits_large_sections_with_overlap():
    paragraph = " ".join(["word"] * 120)
    md = f"# Large Section\n\n{paragraph}\n\n{paragraph}"
    chunks = chunk_markdown(md, chunk_size=400, chunk_overlap=80)

    assert len(chunks) >= 2
    assert all(c.heading == "Large Section" for c in chunks)
    assert all(c.token_estimate > 0 for c in chunks)


def test_chunk_markdown_empty_returns_empty_list():
    assert chunk_markdown("") == []
    assert chunk_markdown("   \n\n  ") == []


def test_chunk_markdown_invalid_overlap_raises():
    with pytest.raises(ValueError, match="chunk_overlap"):
        chunk_markdown("# Title\n\nBody", chunk_size=100, chunk_overlap=100)
