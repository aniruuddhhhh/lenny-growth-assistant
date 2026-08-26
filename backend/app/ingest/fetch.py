import subprocess
from pathlib import Path


def sync_repo(repo_url: str, cache_dir: Path) -> Path:
    """Clone the transcript repo into cache_dir on first run, pull on later runs."""
    repo_dir = cache_dir / "transcripts-repo"
    if (repo_dir / ".git").exists():
        subprocess.run(["git", "-C", str(repo_dir), "pull", "--ff-only"], check=True)
    else:
        cache_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "--depth", "1", repo_url, str(repo_dir)], check=True)
    return repo_dir
