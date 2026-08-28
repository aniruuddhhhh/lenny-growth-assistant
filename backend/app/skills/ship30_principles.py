"""Ship 30 for 30 writing principles — encoded as a module, not a prompt string.

SPEC.md §4.2 / §8: the writing style must live in code as *named, individually
testable constraints*, assembled into the staged-generation prompts
programmatically — so the style is swappable in one file (PRD.md assumption A7)
and each rule can be asserted on in a test.

Two things come out of here:

* ``guidance_for(stage)`` — the imperative lines injected into each generation
  stage's system prompt (``outline`` / ``section`` / ``assembly``).
* ``check_essay(text)`` — the post-assembly checks. Per the Phase 7 ruling we
  keep this deliberately small: a word-count band and a "carries a citation"
  check (PRD.md acceptance criterion 5). Heading-density and bold-budget checks
  were explicitly dropped — structure is guaranteed by the assembler instead.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

# The essay length band. SPEC.md §8 / PRD.md §2.2 acceptance criterion 5.
WORD_MIN = 1150
WORD_MAX = 1350

_MARKER_RE = re.compile(r"\[\d{1,2}\]")
_MARKUP_RE = re.compile(r"[#*`_>|]")


def word_count(markdown: str) -> int:
    """Whitespace-token count of the rendered essay with markdown punctuation
    stripped. Heading text and the Sources list count — they are real words the
    reader sees — but ``##`` / ``**`` markers do not."""
    return len(_MARKUP_RE.sub(" ", markdown).split())


def _check_word_band(essay: str) -> list[str]:
    n = word_count(essay)
    if n < WORD_MIN:
        return [f"essay is {n} words, below the {WORD_MIN}-word floor"]
    if n > WORD_MAX:
        return [f"essay is {n} words, above the {WORD_MAX}-word ceiling"]
    return []


def _check_has_citation(essay: str) -> list[str]:
    if not _MARKER_RE.search(essay):
        return ["essay carries no [n] citation markers"]
    return []


@dataclass(frozen=True)
class Principle:
    key: str
    name: str
    prompt_line: str
    stages: frozenset[str]
    checker: Callable[[str], list[str]] | None = None

    def check(self, essay: str) -> list[str]:
        return self.checker(essay) if self.checker is not None else []


OUTLINE = "outline"
SECTION = "section"
ASSEMBLY = "assembly"


PRINCIPLES: tuple[Principle, ...] = (
    Principle(
        key="one_idea",
        name="One idea per essay",
        prompt_line=(
            "Commit the whole essay to a single idea. Each section advances that "
            "one idea from a new angle — not a survey of loosely related points."
        ),
        stages=frozenset({OUTLINE, SECTION}),
    ),
    Principle(
        key="proven_hook",
        name="Proven hook",
        prompt_line=(
            "Open with a proven hook: a specific outcome, a counterintuitive "
            "claim, a number, or a sharp tension. No throat-clearing, no "
            '"in today\'s world".'
        ),
        stages=frozenset({OUTLINE}),
    ),
    Principle(
        key="one_three_one",
        name="1-3-1 structure",
        prompt_line=(
            "Structure it 1-3-1: a short hook, then 4-6 body sections each "
            "carrying exactly one point, then a closing section that lands the "
            "single takeaway."
        ),
        stages=frozenset({OUTLINE, ASSEMBLY}),
    ),
    Principle(
        key="skimmable",
        name="Skimmable formatting",
        prompt_line=(
            "Write to be skimmed: paragraphs of 1-3 sentences, generous line "
            "breaks, and a bullet list only when genuinely enumerating."
        ),
        stages=frozenset({SECTION}),
    ),
    Principle(
        key="concrete",
        name="Concrete over abstract",
        prompt_line=(
            "Prefer the concrete: what a specific operator did, the metric they "
            "moved, the tool they used. Cut abstraction and hedging."
        ),
        stages=frozenset({SECTION, ASSEMBLY}),
    ),
    Principle(
        key="plain_voice",
        name="Plain voice",
        prompt_line=(
            "Plain, direct, second person. Short sentences. No jargon, no "
            '"leverage" as a verb, no "it\'s important to note".'
        ),
        stages=frozenset({SECTION}),
    ),
    Principle(
        key="actionable_takeaway",
        name="Concrete takeaway",
        prompt_line=(
            "End every section on something the reader can act on. The final "
            "section is all action: the one move, then the first steps."
        ),
        stages=frozenset({SECTION, ASSEMBLY}),
    ),
    Principle(
        key="grounded",
        name="Grounded in the transcripts",
        prompt_line=(
            "Every claim traces to a numbered excerpt with a [n] marker. If the "
            "excerpts do not support a point, drop the point."
        ),
        stages=frozenset({SECTION, ASSEMBLY}),
        checker=_check_has_citation,
    ),
    Principle(
        key="word_band",
        name="Word-count band",
        prompt_line=f"The finished essay runs {WORD_MIN}-{WORD_MAX} words.",
        stages=frozenset({ASSEMBLY}),
        checker=_check_word_band,
    ),
)


def guidance_for(stage: str) -> str:
    """The principle lines that apply to one generation stage, as a bullet list."""
    return "\n".join(
        f"- {p.prompt_line}" for p in PRINCIPLES if stage in p.stages
    )


def check_essay(essay: str) -> list[str]:
    """Run every principle's checker over the assembled essay. Empty list = clean."""
    violations: list[str] = []
    for p in PRINCIPLES:
        violations.extend(p.check(essay))
    return violations
