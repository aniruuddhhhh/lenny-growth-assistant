import re
from collections.abc import Callable

# Primary format: a speaker+timestamp header on its own line, turn text on the
# lines that follow. Covers HH:MM:SS and MM:SS timestamps, and bare
# "(MM:SS):" continuation lines where the same speaker keeps going.
_TURN_HEADER = re.compile(r"^\s*(?P<speaker>[^\n]*?)\s*\((?P<ts>\d{1,2}:\d{2}(?::\d{2})?)\):\s*$")

# Secondary format seen in a small minority of files: "[HH:MM:SS] Speaker: text"
# on one line.
_BRACKET_TURN = re.compile(r"^\s*\[(?P<ts>\d{1,2}:\d{2}(?::\d{2})?)\]\s*(?P<speaker>[^:]+):\s*(?P<text>.*)$")

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_MD_HEADING = re.compile(r"^#{1,6}\s")

CountTokens = Callable[[str], int]


def extract_units(body: str) -> list[str]:
    """Split a transcript body into speaker-turn units, never mid-sentence.

    Falls back to paragraph boundaries for the small slice of files with no
    recognizable speaker-turn markers (no timestamps at all).
    """
    lines = body.splitlines()
    turns: list[list[str]] = []
    for line in lines:
        if _MD_HEADING.match(line):
            continue
        m = _TURN_HEADER.match(line)
        if m:
            turns.append([])
            continue
        bm = _BRACKET_TURN.match(line)
        if bm:
            turns.append([bm.group("text")])
            continue
        if turns:
            turns[-1].append(line)

    units = ["\n".join(t).strip() for t in turns]
    units = [u for u in units if u]
    if units:
        return units

    paragraphs = re.split(r"\n\s*\n", body)
    return [p.strip() for p in paragraphs if p.strip() and not _MD_HEADING.match(p.strip())]


def merge_into_chunks(
    units: list[str],
    chunk_tokens: int,
    chunk_overlap: int,
    count_tokens: CountTokens,
    sep: str = "\n\n",
) -> list[str]:
    """Pack turn/paragraph units into ~chunk_tokens-sized chunks with overlap.

    Never splits a unit itself unless the unit alone exceeds chunk_tokens, so
    chunk boundaries always fall on turn or sentence edges, never mid-sentence.
    """
    chunks: list[str] = []
    buffer: list[str] = []
    buffer_tokens = 0

    def flush() -> None:
        nonlocal buffer, buffer_tokens
        if buffer:
            chunks.append(sep.join(buffer))
        buffer, buffer_tokens = [], 0

    for unit in units:
        unit_tokens = count_tokens(unit)

        if unit_tokens > chunk_tokens:
            flush()
            chunks.extend(_split_long_unit(unit, chunk_tokens, chunk_overlap, count_tokens))
            continue

        if buffer and buffer_tokens + unit_tokens > chunk_tokens:
            tail = _take_overlap_tail(buffer, chunk_overlap, count_tokens)
            flush()
            buffer = tail
            buffer_tokens = sum(count_tokens(u) for u in tail)

        buffer.append(unit)
        buffer_tokens += unit_tokens

    flush()
    return chunks


def _take_overlap_tail(buffer: list[str], chunk_overlap: int, count_tokens: CountTokens) -> list[str]:
    tail: list[str] = []
    tail_tokens = 0
    for u in reversed(buffer):
        t = count_tokens(u)
        if tail_tokens + t > chunk_overlap:
            break
        tail.insert(0, u)
        tail_tokens += t
    return tail


def _split_long_unit(unit: str, chunk_tokens: int, chunk_overlap: int, count_tokens: CountTokens) -> list[str]:
    sentences = [s for s in _SENTENCE_SPLIT.split(unit) if s.strip()]
    if len(sentences) <= 1:
        return [unit]
    return merge_into_chunks(sentences, chunk_tokens, chunk_overlap, count_tokens, sep=" ")
