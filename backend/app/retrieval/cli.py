import argparse

import structlog

from app.db.session import SessionLocal
from app.retrieval.search import EmptyCorpusError, search

log = structlog.get_logger()


def query(text: str, top_k: int | None = None) -> None:
    db = SessionLocal()
    try:
        try:
            results = search(db, text, top_k)
        except EmptyCorpusError as e:
            print(f"EMPTY_CORPUS: {e}")
            raise SystemExit(1)

        if not results:
            print("No chunks returned.")
            return

        print(f"Query: {text!r}  ({len(results)} chunks)\n")
        for r in results:
            snippet = r.content[:160].replace("\n", " ")
            print(
                f"[{r.rank}] score={r.score:.4f} episode={r.episode_slug!r} "
                f"title={r.title!r} chunk_index={r.chunk_index} "
                f"source_url={r.source_url!r} source_path={r.source_path!r}\n"
                f"    {snippet}...\n"
            )
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Query the transcript chunk index")
    parser.add_argument("text", help="Query text")
    parser.add_argument("--top-k", type=int, default=None, help="Override RETRIEVAL_TOP_K")
    args = parser.parse_args()
    query(args.text, args.top_k)


if __name__ == "__main__":
    main()
