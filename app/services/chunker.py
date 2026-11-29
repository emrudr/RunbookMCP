"""Markdown and heading-aware semantic chunker with configurable overlap."""

from dataclasses import dataclass
import re

_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*$")


@dataclass(frozen=True)
class ChunkData:
    """A single semantic chunk extracted from a Markdown document."""

    chunk_index: int
    heading: str
    content: str
    token_estimate: int


def _split_sections(text: str) -> list[tuple[str, str]]:
    """Split Markdown text into (heading_breadcrumb, section_body) pairs."""
    sections: list[tuple[str, str]] = []
    heading_stack: list[tuple[int, str]] = []
    current_lines: list[str] = []

    def _current_breadcrumb() -> str:
        return " > ".join(title for _, title in heading_stack)

    for line in text.splitlines():
        match = _HEADING_RE.match(line)
        if match:
            body = "\n".join(current_lines).strip()
            if body:
                sections.append((_current_breadcrumb(), body))
                current_lines = []

            level = len(match.group(1))
            title = match.group(2).strip()
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, title))
        else:
            current_lines.append(line)

    trailing = "\n".join(current_lines).strip()
    if trailing:
        sections.append((_current_breadcrumb(), trailing))

    return sections


def _split_large_section(text: str, chunk_size: int, chunk_overlap: int) -> list[str]:
    """Split an oversized section into overlapping windows along natural boundaries."""
    if len(text) <= chunk_size:
        return [text]

    chunks: list[str] = []
    start = 0
    text_len = len(text)
    step_floor = max(1, chunk_size - chunk_overlap)

    while start < text_len:
        end = min(start + chunk_size, text_len)
        if end < text_len:
            # Prefer breaking at paragraph, then newline, then space
            for sep in ("\n\n", "\n", ". ", " "):
                split_at = text.rfind(sep, start + step_floor // 2, end)
                if split_at != -1:
                    end = split_at + len(sep)
                    break

        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)

        if end >= text_len:
            break
        start = max(start + 1, end - chunk_overlap)

    return chunks


def chunk_markdown(
    content: str,
    chunk_size: int = 800,
    chunk_overlap: int = 120,
) -> list[ChunkData]:
    """Chunk Markdown content by headings first, then by size with overlap.

    Args:
        content: Raw Markdown document text.
        chunk_size: Maximum character length per chunk.
        chunk_overlap: Character overlap between consecutive chunks of a large section.

    Returns:
        Ordered list of ChunkData objects.
    """
    if not content or not content.strip():
        return []

    if chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be smaller than chunk_size")

    sections = _split_sections(content)
    results: list[ChunkData] = []
    idx = 0

    for heading, body in sections:
        pieces = _split_large_section(body, chunk_size=chunk_size, chunk_overlap=chunk_overlap)
        for piece in pieces:
            prefix = f"[{heading}]\n" if heading else ""
            full_text = f"{prefix}{piece}".strip()
            results.append(
                ChunkData(
                    chunk_index=idx,
                    heading=heading,
                    content=full_text,
                    token_estimate=max(1, len(full_text) // 4),
                )
            )
            idx += 1

    return results
