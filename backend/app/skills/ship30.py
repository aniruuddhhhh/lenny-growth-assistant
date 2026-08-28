"""skills/ship30.py — the Ship 30 for 30 essay skill (SPEC.md §8).

A request for an essay is answered by a **markdown artifact**, produced in three
stages because a 3B local model cannot hold a coherent ~1,250-word structure in
one generation:

    1. plan_outline(question, chunks)   -> a hook + 4-6 one-idea section headings
    2. expand_section(heading, chunks)  -> one section at a time, ~190 words
    3. assemble(...)                    -> stitch, enforce the word band, append
                                           a Sources list, attach citations

**Ruling (Phase 7):** the essay always becomes an artifact. It does *not* depend
on the model emitting an `emit_artifact` tool call — qwen2.5:3b's tool-calling
is unreliable and the artifact viewer is a graded deliverable, so the
orchestrator calls `create_artifact` directly with the assembled markdown.
`emit_artifact` still exists for the ad-hoc HTML case.

The writing style lives in `ship30_principles.py` as a testable module, not a
prompt string; this file only assembles those lines into each stage's prompt and
runs the (small) post-assembly checks.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

import structlog

from app.agent.base import AgentProvider, LLMMessage
from app.agent.tools import ToolRegistry
from app.retrieval.search import RetrievedChunk
from app.skills import ship30_principles as principles

log = structlog.get_logger()

# Essays pull a wider retrieval than a chat answer: staged generation only ever
# sees the excerpts, so thin source material forces the model to pad and repeat.
# The similarity floor still applies — this widens k, it does not lower the bar.
ESSAY_TOP_K = 10

# Below this many distinct passages above the floor there isn't enough grounded
# material for a ~1,250-word essay without the model padding and repeating
# itself — so we decline the essay honestly rather than ship a thin one.
ESSAY_MIN_CHUNKS = 4

THIN_COVERAGE_TEXT = (
    "The transcripts touch on this, but not with enough depth for a grounded "
    "1,250-word essay — I'd be padding and repeating a single passage. Ask a "
    "narrower essay question, or ask it as a normal question and I'll answer "
    "from what's there."
)

# The planner is asked for 5 body sections (see _OUTLINE_USER); we accept 3-5
# back before falling back to a deterministic outline.
_MIN_SECTIONS = 3
_MAX_SECTIONS = 5

_SECTION_TARGET_WORDS = 195
_TAKEAWAY_HEADING = "Where to start"
_SENTENCE_MIN_WORDS = 90  # don't trim a body section below this
_MAX_REPAIR_PASSES = 2

_ESSAY_RE = re.compile(
    r"""\b(
          essay
        | ship\s*30(?:\s*for\s*30)?
        | atomic\s+essay
        | long[-\s]?form\s+(?:piece|post|write[-\s]?up)
        | blog\s+post
        | write\s+(?:me\s+)?(?:an?\s+)?(?:article|piece)
        | \d[.,]?\d{2,3}[-\s]?word
    )\b""",
    re.I | re.X,
)
_DEICTIC_RE = re.compile(r"\b(that|this|it|above|same|the topic|what we discussed)\b", re.I)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
_MARKER_RE = re.compile(r"\[\d{1,2}\]")


def looks_like_essay_request(text: str) -> bool:
    """True when the user is asking for a Ship 30-style essay rather than a
    normal conversational answer. Keyword match — deliberately simple; the cost
    of a false positive is a slower, longer, still-grounded answer."""
    return bool(_ESSAY_RE.search(text))


def essay_topic_query(question: str, history: list[LLMMessage]) -> str:
    """The string to run retrieval on. "Write an essay about that" carries no
    topic of its own, so for a short or deictic request we prepend the last
    thing the user actually asked about (PRD.md §2.2: a topic already discussed)."""
    q = question.strip()
    if len(q.split()) <= 12 or _DEICTIC_RE.search(q):
        prior = [m.content for m in history if m.role == "user"]
        if prior:
            return f"{prior[-1].strip()} {q}".strip()
    return q


@dataclass
class Outline:
    title: str
    hook: str
    headings: list[str]
    source: str  # "model" | "fallback"


@dataclass
class EssayResult:
    title: str
    markdown: str
    reply_text: str
    word_count: int
    outline_source: str
    repair_passes: int
    violations: list[str]
    stage_latencies_ms: dict[str, int]
    total_latency_ms: int
    completion_tokens: int
    stage_calls: int


# --------------------------------------------------------------------------- #
# stage runner
# --------------------------------------------------------------------------- #
def _run(provider: AgentProvider, system: str, user: str) -> tuple[str, int, int]:
    """One constrained turn, no tools. Returns (text, completion_tokens, latency_ms)."""
    started = time.perf_counter()
    result = provider.run(
        [LLMMessage(role="system", content=system), LLMMessage(role="user", content=user)],
        ToolRegistry(),
    )
    latency_ms = int((time.perf_counter() - started) * 1000)
    return result.content.strip(), (result.completion_tokens or 0), latency_ms


_SECTION_EXCERPTS = 4  # excerpts shown to each section-expansion call

_LEAK_RES = (
    re.compile(r"\[n\]", re.I),                         # unsubstituted marker token
    re.compile(r"\(\s*Episode:[^)]*\)\s*", re.I),       # legacy label format
    re.compile(r'\bsources?:\s*"[^"]*"\s*', re.I),      # echoed source label
    re.compile(r"^-{2,}\s*excerpt\s*\d+\s*-{2,}\s*$", re.I | re.M),  # excerpt divider
)


def _excerpt_block(chunks: list[RetrievedChunk], *, max_words: int | None = None) -> str:
    """Excerpt formatting for the essay stages. No episode titles are shown — the
    model doesn't need them to write, and every title it sees is a title it might
    copy into the prose (a 3B failure mode). The Sources list and the citation
    rows are built from the retrieved chunks afterwards, not from the model.

    `max_words` truncates each excerpt (the outline stage plans from the gist and
    a shorter block is both faster and less tempting to copy verbatim)."""
    blocks = []
    for c in chunks:
        words = c.content.split()
        body = " ".join(words[:max_words] if max_words else words)
        blocks.append(f"[{c.rank}]\n{body}")
    return (
        "Excerpts — paraphrase in your own words, never copy a sentence verbatim. "
        "Cite one by its number in square brackets, e.g. [1].\n\n" + "\n\n".join(blocks)
    )


def _section_chunks(chunks: list[RetrievedChunk], index: int) -> list[RetrievedChunk]:
    """A rotating window of excerpts for section `index`, so sections draw on
    different material (less repetition) and each call stays small for the 3B
    model. Original ranks are preserved so [n] markers still resolve."""
    if len(chunks) <= _SECTION_EXCERPTS:
        return chunks
    start = (index * 2) % len(chunks)
    return [chunks[(start + j) % len(chunks)] for j in range(_SECTION_EXCERPTS)]


def _clean_prose(text: str) -> str:
    """Scrub the leakage a 3B model leaves behind — unsubstituted ``[n]`` tokens,
    echoed source labels, excerpt dividers — and a citation marker opening the
    whole section (a tell that it enumerated excerpts instead of writing prose)."""
    for rx in _LEAK_RES:
        text = rx.sub("", text)
    text = re.sub(r"^\s*\[\d{1,2}\]\s*", "", text)  # leading marker
    text = text.strip()
    # Stripping a leading prefix (`[1] source: "Title"`) can decapitate the first
    # sentence, leaving it verb-first ("showcases how Airtable's team…"). If we
    # are left starting mid-clause, drop the leading fragment up to the next
    # sentence; capitalise as a last resort if there is no boundary.
    if text[:1].islower():
        m = re.search(r"[.!?]\s+(?=[A-Z\"'(])", text)
        text = text[m.end():] if m else text[:1].upper() + text[1:]
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


def _verbatim_run(text: str, source: str, n: int = 9) -> bool:
    """True if `text` shares a run of >= n consecutive words with `source` — the
    signature of a 3B model pasting a transcript sentence instead of paraphrasing."""
    tw, sw = _words(text), _words(source)
    if len(tw) < n or len(sw) < n:
        return False
    src_runs = {tuple(sw[i : i + n]) for i in range(len(sw) - n + 1)}
    return any(tuple(tw[i : i + n]) in src_runs for i in range(len(tw) - n + 1))


def _template_hook(question: str) -> str:
    topic = question.strip().rstrip("?.!").strip()
    topic = re.sub(
        r"^(?:write\s+(?:me\s+)?(?:an?\s+)?(?:ship\s*30(?:\s*for\s*30)?[-\s]*(?:style)?\s*)?"
        r"(?:essay|article|piece|blog\s+post|post)\s+(?:about|on|:)\s+)",
        "",
        topic,
        flags=re.I,
    ).strip() or topic
    return (
        f"Ask ten operators about {topic.lower()} and you'll get ten answers. "
        "The Lenny's Podcast guests below actually ran the experiments — here is "
        "what worked, and what you can copy."
    )


def _validate_hook(hook: str, chunks: list[RetrievedChunk], question: str) -> tuple[str, bool]:
    """Keep a model hook only if it reads like writing, not a paste. Otherwise
    swap in a safe deterministic opener."""
    bad = (
        len(hook.split()) < 12
        or hook.rstrip().endswith(("...", "…"))
        or any(_verbatim_run(hook, c.content) for c in chunks)
    )
    return (_template_hook(question), True) if bad else (hook, False)


def _drop_hook_echo(section: str, hook: str) -> str:
    """If a section opens by echoing the hook (whole or in part), drop the
    leading sentences up to and including the overlap."""
    sents = _SENTENCE_SPLIT_RE.split(section.strip())
    keep_from = 0
    for i, sent in enumerate(sents[:2]):
        if _verbatim_run(sent, hook, n=5):
            keep_from = i + 1
    return " ".join(sents[keep_from:]).strip() if keep_from else section


# --------------------------------------------------------------------------- #
# stage 1 — outline
# --------------------------------------------------------------------------- #
_OUTLINE_SYSTEM = """You plan a single long-form essay in the "Ship 30 for 30" \
style. You plan only — you do not write the essay.
Ground the plan ONLY in the numbered excerpts below; do not use outside knowledge.

{guidance}

{excerpts}"""

_OUTLINE_USER = """Plan an essay that answers: "{question}"

Return EXACTLY this format and nothing else:
TITLE: <a specific, curiosity-driven headline, at most 12 words>
HOOK: <2-3 sentences opening the essay with a concrete tension or a sharp question. Use ONLY facts that appear in the excerpts. Do NOT invent statistics, percentages, or "recent studies".>
SECTION: <heading for a body section — one idea>
SECTION: <heading for a body section — one idea>
SECTION: <heading for a body section — one idea>
SECTION: <heading for a body section — one idea>
SECTION: <heading for a body section — one idea>"""


def _parse_outline(raw: str) -> Outline | None:
    title = hook = None
    headings: list[str] = []
    # HOOK can wrap; capture everything up to the first SECTION/TITLE line.
    m = re.search(r"^TITLE:\s*(.+)$", raw, re.M | re.I)
    if m:
        title = m.group(1).strip().strip('"')
    m = re.search(r"HOOK:\s*(.+?)(?=^\s*SECTION:|\Z)", raw, re.S | re.M | re.I)
    if m:
        hook = _clean_prose(" ".join(m.group(1).split()))
    for m in re.finditer(r"^SECTION:\s*(.+)$", raw, re.M | re.I):
        h = m.group(1).strip().strip('"').lstrip("-* ").strip()
        if h:
            headings.append(h)
    headings = headings[:_MAX_SECTIONS]
    if not title or not hook or len(headings) < _MIN_SECTIONS:
        return None
    return Outline(title=title, hook=hook, headings=headings, source="model")


def _fallback_outline(question: str, chunks: list[RetrievedChunk]) -> Outline:
    topic = question.strip().rstrip("?.!").strip()
    title = f"{topic[:1].upper()}{topic[1:]}: what the operators actually did"
    hook = (
        f"Everyone has an opinion about {topic.lower()}. The Lenny's Podcast guests "
        "have receipts. Here is what they actually did, and what you can copy."
    )
    headings = [
        "The core idea, in one sentence",
        "How operators put it into practice",
        "The number they watched",
        "Where it breaks down",
        "What to do first",
    ]
    return Outline(title=title, hook=hook, headings=headings, source="fallback")


def plan_outline(
    provider: AgentProvider, question: str, chunks: list[RetrievedChunk]
) -> tuple[Outline, int, int]:
    system = _OUTLINE_SYSTEM.format(
        guidance=principles.guidance_for(principles.OUTLINE),
        excerpts=_excerpt_block(chunks, max_words=70),
    )
    user = _OUTLINE_USER.format(question=question)
    try:
        raw, tokens, latency = _run(provider, system, user)
    except Exception as exc:  # noqa: BLE001 - a planning failure degrades, not dies
        log.warning("skill.ship30.outline_error", error=f"{type(exc).__name__}: {exc}")
        return _fallback_outline(question, chunks), 0, 0
    parsed = _parse_outline(raw)
    if parsed is None:
        log.warning("skill.ship30.outline_unparsed", raw_head=raw[:200])
        return _fallback_outline(question, chunks), tokens, latency
    parsed.hook, replaced = _validate_hook(parsed.hook, chunks, question)
    if replaced:
        log.info("skill.ship30.hook_replaced", reason="paste_or_too_short")
    return parsed, tokens, latency


# --------------------------------------------------------------------------- #
# stage 2 — section expansion
# --------------------------------------------------------------------------- #
_SECTION_SYSTEM = """You are drafting ONE section of a "Ship 30 for 30" style essay. \
Ground every claim ONLY in the numbered excerpts below. Do not use outside knowledge.

{guidance}

{excerpts}"""

_SECTION_USER = """Essay title: {title}

Write the section titled: "{heading}"

Rules:
- {target} words, give or take 20. Develop only this heading's angle — do not restate the other sections.
- Write in connected paragraphs of 2-4 sentences — a short narrative, NOT a list of points. No bullet list. Never begin a sentence or a line with a citation marker.
- Weave 2-3 of the excerpts together into the argument. Paraphrase them; do not reproduce their wording.
- Name only the people and companies that appear in the excerpts. Invent no facts, numbers, quotes, dates, or company names that are not in the excerpts.
- Put [n] markers where a claim rests on an excerpt, matching the excerpt numbers.
- End with one concrete sentence the reader can act on.
- Write the section body only. Do NOT repeat the heading. Do NOT write a conclusion for the whole essay."""


def _fallback_section(heading: str, excerpts: list[RetrievedChunk]) -> str:
    """Degraded path when the model returns nothing usable for a section twice
    over. Not a transcript paste — a short framed paragraph that stays honest
    about being thin, grounded in the section's top excerpt."""
    c = excerpts[0]
    sentences = [s for s in _SENTENCE_SPLIT_RE.split(c.content.strip()) if len(s.split()) >= 6]
    gist = " ".join((sentences[0] if sentences else c.content).split()[:32])
    return (
        f"The transcripts are thin on this heading specifically, but the nearest "
        f"passage points the way: {gist} [{c.rank}] "
        f"The practical read is to treat “{heading.lower()}” as a concrete step rather "
        f"than a slogan — pick the single change it implies for your product and ship "
        f"it this week."
    )


def _strip_heading_echo(text: str, heading: str) -> str:
    text = re.sub(rf"^#*\s*{re.escape(heading)}\s*:?\s*\n+", "", text, flags=re.I)
    text = re.sub(rf"^{re.escape(heading)}\s*:\s*", "", text, flags=re.I)
    return text


def expand_section(
    provider: AgentProvider,
    outline: Outline,
    heading: str,
    chunks: list[RetrievedChunk],
    *,
    target_words: int = _SECTION_TARGET_WORDS,
    excerpts: list[RetrievedChunk] | None = None,
) -> tuple[str, int, int]:
    excerpts = excerpts or chunks
    system = _SECTION_SYSTEM.format(
        guidance=principles.guidance_for(principles.SECTION),
        excerpts=_excerpt_block(excerpts),
    )
    user = _SECTION_USER.format(
        title=outline.title, heading=heading, target=target_words
    )

    tokens_total = 0
    latency_total = 0
    for attempt in range(2):
        try:
            text, tokens, latency = _run(provider, system, user)
        except Exception as exc:  # noqa: BLE001
            log.warning("skill.ship30.section_error", heading=heading, attempt=attempt, error=f"{type(exc).__name__}: {exc}")
            return _fallback_section(heading, excerpts), tokens_total, latency_total
        tokens_total += tokens
        latency_total += latency
        text = _clean_prose(_strip_heading_echo(text, heading))
        if len(text.split()) >= 40:
            return text, tokens_total, latency_total
        log.info("skill.ship30.section_short", heading=heading, attempt=attempt, words=len(text.split()))

    return _fallback_section(heading, excerpts), tokens_total, latency_total


# --------------------------------------------------------------------------- #
# stage 3 — assembly
# --------------------------------------------------------------------------- #
def _ensure_one_marker(body: str, excerpts: list[RetrievedChunk]) -> str:
    """qwen2.5:3b routinely omits inline [n] markers (see the phase-3 finding).
    The section is still grounded — the model only saw these excerpts — so if it
    came back with no marker, attach the rank of the excerpt it was given."""
    if _MARKER_RE.search(body) or not excerpts:
        return body
    rank = excerpts[0].rank
    body = body.rstrip()
    if body.endswith((".", "!", "?")):
        return f"{body[:-1]} [{rank}]{body[-1]}"
    return f"{body} [{rank}]"


def _sources_block(chunks: list[RetrievedChunk]) -> str:
    lines = ["## Sources", ""]
    for c in chunks:
        lines.append(f"[{c.rank}] {c.title}")
    return "\n".join(lines)


def assemble(
    outline: Outline,
    body_headings: list[str],
    sections: list[str],
    takeaway: str,
    chunks: list[RetrievedChunk],
) -> str:
    parts = [f"# {outline.title}", "", outline.hook, ""]
    for heading, text in zip(body_headings, sections):
        parts += [f"## {heading}", "", text.strip(), ""]
    parts += [f"## {_TAKEAWAY_HEADING}", "", takeaway.strip(), ""]
    parts.append(_sources_block(chunks))
    return "\n".join(parts).strip() + "\n"


def _trim_to_ceiling(headings: list[str], sections: list[str], chunks: list[RetrievedChunk],
                     outline: Outline, takeaway: str) -> tuple[list[str], str]:
    """Deterministically drop trailing sentences from the longest body sections
    until the assembled essay is under the ceiling. No model calls."""
    guard = 0
    while guard < 60:
        md = assemble(outline, headings, sections, takeaway, chunks)
        if principles.word_count(md) <= principles.WORD_MAX:
            break
        idx = max(range(len(sections)), key=lambda i: len(sections[i].split()))
        parts = _SENTENCE_SPLIT_RE.split(sections[idx].strip())
        if len(parts) <= 1 or len(sections[idx].split()) <= _SENTENCE_MIN_WORDS:
            # every section is at the floor — trim the takeaway instead
            t_parts = _SENTENCE_SPLIT_RE.split(takeaway.strip())
            if len(t_parts) <= 1:
                break
            takeaway = " ".join(t_parts[:-1]).strip()
        else:
            sections[idx] = " ".join(parts[:-1]).strip()
        guard += 1
    return sections, takeaway


# --------------------------------------------------------------------------- #
# orchestration
# --------------------------------------------------------------------------- #
def generate_essay(
    provider: AgentProvider,
    *,
    question: str,
    chunks: list[RetrievedChunk],
) -> EssayResult:
    started = time.perf_counter()
    stage_ms: dict[str, int] = {}
    tokens = 0
    calls = 0

    outline, t, ms = plan_outline(provider, question, chunks)
    tokens += t
    stage_ms["outline"] = ms
    if ms:
        calls += 1
    log.info(
        "skill.ship30.stage",
        stage="outline",
        source=outline.source,
        sections=len(outline.headings),
        latency_ms=ms,
    )

    sections: list[str] = []
    for i, heading in enumerate(outline.headings):
        slice_ = _section_chunks(chunks, i)
        text, t, ms = expand_section(provider, outline, heading, chunks, excerpts=slice_)
        tokens += t
        calls += 1 if ms else 0
        stage_ms[f"section:{heading[:32]}"] = ms
        sections.append(_ensure_one_marker(_drop_hook_echo(text, outline.hook), slice_))
        log.info("skill.ship30.stage", stage="section", heading=heading, words=len(text.split()), latency_ms=ms)

    takeaway, t, ms = expand_section(
        provider, outline, _TAKEAWAY_HEADING, chunks, target_words=120,
        excerpts=chunks[:_SECTION_EXCERPTS],
    )
    takeaway = _ensure_one_marker(takeaway, chunks[:_SECTION_EXCERPTS])
    tokens += t
    calls += 1 if ms else 0
    stage_ms["takeaway"] = ms
    log.info("skill.ship30.stage", stage="takeaway", words=len(takeaway.split()), latency_ms=ms)

    headings = list(outline.headings)
    markdown = assemble(outline, headings, sections, takeaway, chunks)
    wc = principles.word_count(markdown)

    # ---- word-band enforcement (the only output check we run beyond citations) ----
    repair_passes = 0
    while wc < principles.WORD_MIN and repair_passes < _MAX_REPAIR_PASSES:
        idx = min(range(len(sections)), key=lambda i: len(sections[i].split()))
        deficit = principles.WORD_MIN - wc
        target = len(sections[idx].split()) + max(deficit + 40, 80)
        grown, t, ms = expand_section(
            provider, outline, headings[idx], chunks, target_words=target,
            excerpts=_section_chunks(chunks, idx),
        )
        tokens += t
        calls += 1 if ms else 0
        if len(grown.split()) > len(sections[idx].split()):
            sections[idx] = _ensure_one_marker(grown, _section_chunks(chunks, idx))
        markdown = assemble(outline, headings, sections, takeaway, chunks)
        wc = principles.word_count(markdown)
        repair_passes += 1
        log.info("skill.ship30.repair", direction="grow", pass_=repair_passes, word_count=wc, latency_ms=ms)

    if wc > principles.WORD_MAX:
        sections, takeaway = _trim_to_ceiling(headings, sections, chunks, outline, takeaway)
        markdown = assemble(outline, headings, sections, takeaway, chunks)
        wc = principles.word_count(markdown)
        repair_passes += 1
        log.info("skill.ship30.repair", direction="trim", word_count=wc)

    violations = principles.check_essay(markdown)
    total_ms = int((time.perf_counter() - started) * 1000)

    reply_text = (
        f"I’ve drafted a {wc:,}-word Ship 30–style essay — "
        f"“{outline.title}” — grounded in {len(chunks)} passages "
        f"from the transcripts. Open the artifact to read it."
    )

    log.info(
        "skill.ship30.done",
        word_count=wc,
        sections=len(sections),
        outline_source=outline.source,
        repair_passes=repair_passes,
        violations=violations,
        stage_calls=calls,
        total_latency_ms=total_ms,
        stage_latencies_ms=stage_ms,
    )

    return EssayResult(
        title=outline.title,
        markdown=markdown,
        reply_text=reply_text,
        word_count=wc,
        outline_source=outline.source,
        repair_passes=repair_passes,
        violations=violations,
        stage_latencies_ms=stage_ms,
        total_latency_ms=total_ms,
        completion_tokens=tokens,
        stage_calls=calls,
    )
