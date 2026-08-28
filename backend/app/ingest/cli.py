import argparse
import hashlib
import re
from pathlib import Path

import structlog
import yaml
from alembic import command
from alembic.config import Config
from sqlalchemy import select

from app.config import settings
from app.db.models import Chunk, Transcript
from app.db.session import SessionLocal
from app.ingest import chunk as chunk_mod
from app.ingest import embed as embed_mod
from app.ingest.fetch import sync_repo

log = structlog.get_logger()

_FRONTMATTER = re.compile(r"^---\n(?P<yaml>.*?)\n---\n(?P<body>.*)$", re.DOTALL)

CACHE_DIR = Path("/app/data")
EMBED_CACHE_DIR = embed_mod.EMBED_CACHE_DIR  # re-exported for backward compatibility


def _run_migrations() -> None:
    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    command.upgrade(cfg, "head")


def _parse_frontmatter(text: str) -> tuple[dict, str]:
    m = _FRONTMATTER.match(text)
    if not m:
        return {}, text
    meta = yaml.safe_load(m.group("yaml")) or {}
    return meta, m.group("body")


def _content_hash(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def ingest(limit: int) -> None:
    _run_migrations()

    repo_dir = sync_repo(settings.transcript_repo, CACHE_DIR)
    episode_dirs = sorted((repo_dir / "episodes").iterdir())
    episode_dirs = [d for d in episode_dirs if (d / "transcript.md").exists()]
    if limit > 0:
        # Stride-sample the alphabetically sorted list — every ⌊total/limit⌋th
        # episode — so a capped corpus still spans A–Z. Taking the first `limit`
        # slugs instead confines the corpus to A–C, and a question about any
        # later-alphabet guest gets a correct-but-useless decline that reads as
        # the product failing. Scope decision, see architecture.md §4 / README.
        stride = max(1, len(episode_dirs) // limit)
        episode_dirs = episode_dirs[::stride][:limit]
    # limit == 0 means "no cap" — full corpus. Do NOT use episode_dirs[:0], which
    # would silently ingest zero episodes instead.

    total_chunks = 0
    skipped = 0
    db = SessionLocal()
    try:
        for episode_dir in episode_dirs:
            path = episode_dir / "transcript.md"
            raw = path.read_bytes()
            content_hash = _content_hash(raw)
            meta, body = _parse_frontmatter(raw.decode("utf-8"))
            episode_slug = episode_dir.name
            title = meta.get("title") or episode_slug

            existing = db.scalar(select(Transcript).where(Transcript.episode_slug == episode_slug))
            if existing and existing.content_hash == content_hash:
                skipped += 1
                log.info("ingest.progress", episode=episode_slug, status="unchanged")
                continue

            units = chunk_mod.extract_units(body)
            texts = chunk_mod.merge_into_chunks(
                units,
                chunk_tokens=settings.chunk_tokens,
                chunk_overlap=settings.chunk_overlap,
                count_tokens=lambda t: embed_mod.count_tokens(t, settings.embedding_model),
            )
            if not texts:
                log.info("ingest.progress", episode=episode_slug, status="empty", chunks=0)
                continue

            vectors = embed_mod.embed_texts(texts, settings.embedding_model, EMBED_CACHE_DIR)

            if existing:
                db.query(Chunk).filter(Chunk.transcript_id == existing.id).delete()
                existing.content_hash = content_hash
                existing.title = title
                existing.guest = meta.get("guest")
                existing.source_url = meta.get("youtube_url")
                existing.source_path = str(path.relative_to(repo_dir))
                transcript = existing
            else:
                transcript = Transcript(
                    episode_slug=episode_slug,
                    title=title,
                    guest=meta.get("guest"),
                    source_url=meta.get("youtube_url"),
                    source_path=str(path.relative_to(repo_dir)),
                    content_hash=content_hash,
                )
                db.add(transcript)
                db.flush()

            for i, (text, vector) in enumerate(zip(texts, vectors)):
                db.add(
                    Chunk(
                        transcript_id=transcript.id,
                        chunk_index=i,
                        content=text,
                        token_count=embed_mod.count_tokens(text, settings.embedding_model),
                        embedding=vector,
                    )
                )

            db.commit()
            total_chunks += len(texts)
            log.info("ingest.progress", episode=episode_slug, status="ingested", chunks=len(texts))

        log.info(
            "ingest.progress",
            status="done",
            episodes=len(episode_dirs),
            skipped=skipped,
            chunks=total_chunks,
        )
        print(
            f"Ingested {len(episode_dirs) - skipped}/{len(episode_dirs)} episodes "
            f"({skipped} unchanged), {total_chunks} chunks written."
        )
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest Lenny's Podcast transcripts")
    parser.add_argument(
        "--limit",
        type=int,
        default=settings.ingest_episode_limit,
        help="Max episodes to ingest. 0 = full corpus (no cap). Default: %(default)s.",
    )
    args = parser.parse_args()
    if args.limit < 0:
        parser.error("--limit must be >= 0 (0 means full corpus)")
    ingest(args.limit)


if __name__ == "__main__":
    main()
