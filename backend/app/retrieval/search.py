"""pgvector kNN search + citation assembly (SPEC.md section 7)."""

import time
from dataclasses import dataclass

# The source transcript repo ships two near-identical episode pairs
# (andy-raskin / andy-raskin_, april-dunford / april-dunford-20 — different
# frontmatter, byte-identical bodies), so a kNN hit can return the same passage
# twice under different episode slugs, burning retrieval slots. We over-fetch by
# this factor, drop content duplicates, and trim back to top_k. See
# architecture.md section 4.
_OVERFETCH_FACTOR = 3

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import Chunk, Transcript
from app.ingest import embed as embed_mod
from app.ingest.embed import EMBED_CACHE_DIR

log = structlog.get_logger()


class EmptyCorpusError(Exception):
    """`chunks` has zero rows — ingestion has never run.

    Distinct from a query that legitimately finds nothing above the
    similarity floor (see SPEC.md section 10's resilience table): this means
    there is no corpus to search at all, not that the topic isn't covered.
    """


@dataclass
class RetrievedChunk:
    rank: int
    score: float  # cosine similarity in [-1, 1]; 1.0 = identical. Higher is better.
    chunk_id: str
    episode_slug: str
    title: str
    source_url: str | None
    source_path: str | None
    chunk_index: int
    content: str


def search(db: Session, query: str, top_k: int | None = None) -> list[RetrievedChunk]:
    """Embed `query`, run pgvector kNN over `chunks`, and assemble citation-shaped
    results with resolved episode metadata joined in.

    Raises EmptyCorpusError before ever issuing the kNN query if the corpus is
    empty — a `SELECT count(*)` is cheap and avoids running a real query
    against an empty HNSW index just to get an empty result back.
    """
    top_k = top_k or settings.retrieval_top_k

    total_chunks = db.scalar(select(func.count()).select_from(Chunk))
    if not total_chunks:
        raise EmptyCorpusError("chunks table is empty — run `python -m app.ingest` first")

    query_vector = embed_mod.embed_query(query, settings.embedding_model, EMBED_CACHE_DIR)

    distance = Chunk.embedding.cosine_distance(query_vector)
    rows = db.execute(
        select(Chunk, Transcript, distance.label("distance"))
        .join(Transcript, Chunk.transcript_id == Transcript.id)
        .order_by(distance)
        .limit(top_k * _OVERFETCH_FACTOR)
    ).all()

    results: list[RetrievedChunk] = []
    seen_content: set[str] = set()
    for chunk, transcript, distance_val in rows:
        key = " ".join(chunk.content.split())
        if key in seen_content:
            continue
        seen_content.add(key)
        results.append(
            RetrievedChunk(
                rank=len(results) + 1,
                score=1.0 - float(distance_val),  # pgvector cosine_distance = 1 - cosine_similarity
                chunk_id=str(chunk.id),
                episode_slug=transcript.episode_slug,
                title=transcript.title,
                source_url=transcript.source_url,
                source_path=transcript.source_path,
                chunk_index=chunk.chunk_index,
                content=chunk.content,
            )
        )
        if len(results) == top_k:
            break
    return results


def search_above_floor(db: Session, query: str, top_k: int | None = None) -> list[RetrievedChunk]:
    """search() filtered to RETRIEVAL_SIMILARITY_FLOOR — the hard rule from
    SPEC.md section 7: nothing above the floor means the assistant must not
    answer from general knowledge. Callers should check for an empty return
    and short-circuit before calling the model (len(chunks) == 0 check).

    This is the single `retrieval.query` log site for the request path
    (architecture.md section 9): it carries `passed_floor` and `latency_ms`,
    which the bare `search()` cannot know about.
    """
    started = time.perf_counter()
    hits = search(db, query, top_k)
    kept = [r for r in hits if r.score >= settings.retrieval_similarity_floor]
    log.info(
        "retrieval.query",
        query=query,
        k=top_k or settings.retrieval_top_k,
        top_score=hits[0].score if hits else None,
        n_results=len(kept),
        n_before_floor=len(hits),
        floor=settings.retrieval_similarity_floor,
        passed_floor=bool(kept),
        latency_ms=int((time.perf_counter() - started) * 1000),
    )
    return kept
