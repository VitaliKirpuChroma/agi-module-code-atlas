"""Reads a repository's change history with `git log --numstat`: how often and how much each file changed recently."""

import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional

from .walker import _hidden


@dataclass
class Churn:
    head: str = ""
    commits: Dict[str, int] = field(default_factory=dict)
    lines: Dict[str, int] = field(default_factory=dict)
    authors: Dict[str, set] = field(default_factory=dict)
    total_commits: int = 0


def _git(root: Path, *args: str, timeout: float = 60) -> Optional[str]:
    git = shutil.which("git")
    if not git:
        return None
    try:
        res = subprocess.run([git, "-c", "core.quotepath=off", *args], cwd=str(root), capture_output=True,
                             timeout=timeout, **_hidden())
    except (OSError, subprocess.SubprocessError):
        return None
    if res.returncode != 0:
        return None
    return res.stdout.decode("utf-8", "replace")


def head(root: Path) -> str:
    out = _git(root, "rev-parse", "HEAD", timeout=10)
    return out.strip() if out else ""


def churn(root: Path, days: int, max_commits: int = 20000) -> Optional[Churn]:
    top = head(root)
    if not top:
        return None
    out = _git(root, "log", f"--since={int(days)}.days", f"--max-count={int(max_commits)}", "--no-renames", "--numstat",
               "--relative", "--format=%x01%ae", "--", ".", timeout=120)
    if out is None:
        return None
    result = Churn(head=top)
    seen_in_commit: set = set()
    author = ""
    for line in out.splitlines():
        if line.startswith("\x01"):
            result.total_commits += 1
            author = line[1:].strip()
            seen_in_commit = set()
            continue
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        added, deleted, path = parts
        path = path.replace("\\", "/")
        n = (int(added) if added.isdigit() else 0) + (int(deleted) if deleted.isdigit() else 0)
        result.lines[path] = result.lines.get(path, 0) + n
        if path not in seen_in_commit:
            seen_in_commit.add(path)
            result.commits[path] = result.commits.get(path, 0) + 1
        if author:
            result.authors.setdefault(path, set()).add(author)
    return result
