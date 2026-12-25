"""Download only the runtime cases of Cloud-OpsBench (about 240 MB, not the full 3.7 GB)."""
import subprocess
import sys
from pathlib import Path

URL = "https://github.com/LLM4Ops/Cloud-OpsBench"
COMMIT = "a38ef39616e1d1dfaa497948eb140ce5d58223cc"  # pinned so scores stay comparable
TARGET = Path(__file__).resolve().parent.parent / "data" / "cloud-opsbench"
KEEP = [
    "/LICENSE",
    "/fault_knowledge/*",
    "/benchmark/*/runtime/*/metadata.json",
    "/benchmark/*/runtime/*/tool_cache.json",
]


def git(*args: str) -> None:
    subprocess.run(["git", "-C", str(TARGET), *args], check=True)


def main() -> int:
    if (TARGET / "benchmark").is_dir():
        print(f"Data already present in {TARGET}")
        return 0
    TARGET.mkdir(parents=True, exist_ok=True)
    if not (TARGET / ".git").exists():
        git("init", "-q")
        git("remote", "add", "origin", URL)
    git("config", "core.longpaths", "true")
    git("sparse-checkout", "set", "--no-cone", *KEEP)
    git("fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", COMMIT)
    git("checkout", "-q", "FETCH_HEAD")
    count = len(list(TARGET.glob("benchmark/*/runtime/*/metadata.json")))
    print(f"Downloaded {count} incidents to {TARGET}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
