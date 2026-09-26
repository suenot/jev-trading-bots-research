#!/usr/bin/env python3
"""Fetch catalogued upstream sources at their recorded commits, without overwriting clones."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def git(*args: str, cwd: Path | None = None) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, check=True, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return result.stdout.strip()


def fetch_one(owner_repo: str, relative: str, sha: str) -> str:
    target = ROOT / relative
    if target.exists():
        try:
            actual = git("rev-parse", "HEAD", cwd=target)
        except subprocess.CalledProcessError as error:
            raise RuntimeError(f"{relative} exists but is not a readable Git checkout") from error
        if actual != sha:
            raise RuntimeError(f"{relative} has {actual}, expected {sha}; leaving it unchanged")
        return "verified"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.mkdir()
    url = f"https://github.com/{owner_repo}.git"
    try:
        git("init", "-q", cwd=target)
        git("remote", "add", "origin", url, cwd=target)
        git("fetch", "-q", "--depth=1", "origin", sha, cwd=target)
        git("checkout", "-q", "--detach", sha, cwd=target)
        actual = git("rev-parse", "HEAD", cwd=target)
        if actual != sha:
            raise RuntimeError(f"{relative}: fetched {actual}, expected {sha}")
    except BaseException:
        # Preserve failed directories for inspection; never delete other work.
        raise
    return "fetched"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=("projects", "lists", "all"), default="projects")
    args = parser.parse_args()
    catalog = json.loads((ROOT / "catalog.json").read_text())
    groups = []
    if args.only in ("lists", "all"):
        groups.extend(catalog["source_lists"])
    if args.only in ("projects", "all"):
        groups.extend(catalog["projects"])
    for owner_repo, relative, sha, *_ in groups:
        outcome = fetch_one(owner_repo, relative, sha)
        print(f"{outcome}: {relative} {sha}")
    print(f"Verified {len(groups)} pinned upstream checkouts")


if __name__ == "__main__":
    main()
