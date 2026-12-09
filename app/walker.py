"""Finds the source files of a repository: git's own list when it is a git work tree, else a walk that honours .gitignore basics; vendored and build folders are always skipped."""

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, List, Optional, Tuple

from .langs import language

SKIP_DIRS = frozenset("""
.git .hg .svn node_modules bower_components jspm_packages vendor third_party third-party external externals dist build out
target bin obj .next .nuxt .svelte-kit .output .turbo .parcel-cache .cache coverage .nyc_output __pycache__ .venv venv .env
.tox .nox .mypy_cache .pytest_cache .ruff_cache .eggs site-packages .gradle .idea .vscode .vs Pods DerivedData .dart_tool
.terraform .serverless elm-stuff deps _build .stack-work generated .angular storybook-static public/build
""".split())


@dataclass
class Found:
    path: str
    size: int
    mtime: float


def _glob_regex(pattern: str) -> str:
    out, i = "", 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
            continue
        if pattern.startswith("/**", i) and i + 3 == len(pattern):
            out += "/.*"
            i += 3
            continue
        if pattern.startswith("**", i):
            out += ".*"
            i += 2
            continue
        if c == "*":
            out += "[^/]*"
        elif c == "?":
            out += "[^/]"
        elif c == "[":
            j = pattern.find("]", i + 1)
            if j < 0:
                out += re.escape(c)
            else:
                body = pattern[i + 1:j].replace("\\", "\\\\")
                out += "[" + ("^" + body[1:] if body.startswith("!") else body) + "]"
                i = j
        else:
            out += re.escape(c)
        i += 1
    return out


class Ignore:
    def __init__(self):
        self.rules: List[Tuple[str, "re.Pattern[str]", bool, bool, bool]] = []

    def add_lines(self, base: str, lines: Iterable[str]) -> None:
        for raw in lines:
            line = raw.rstrip("\n").rstrip()
            if not line or line.startswith("#"):
                continue
            negate = line.startswith("!")
            if negate:
                line = line[1:]
            if line.startswith("\\"):
                line = line[1:]
            dir_only = line.endswith("/")
            line = line.rstrip("/")
            if not line:
                continue
            anchored = "/" in line
            line = line.lstrip("/")
            self.rules.append((base, re.compile(_glob_regex(line) + r"\Z"), negate, dir_only, anchored))

    def add_file(self, base: str, path: Path) -> None:
        try:
            self.add_lines(base, path.read_text(encoding="utf-8", errors="replace").splitlines())
        except OSError:
            pass

    def ignored(self, rel: str, is_dir: bool) -> bool:
        verdict = False
        name = rel.rsplit("/", 1)[-1]
        for base, rx, negate, dir_only, anchored in self.rules:
            if dir_only and not is_dir:
                continue
            if base:
                if not rel.startswith(base + "/"):
                    continue
                sub = rel[len(base) + 1:]
            else:
                sub = rel
            if rx.match(sub) if anchored else rx.match(name):
                verdict = not negate
        return verdict


def _skipped_dir(rel: str, name: str) -> bool:
    return name in SKIP_DIRS or rel in SKIP_DIRS or name.endswith((".egg-info", ".xcassets"))


def _wanted(rel: str, extra: List["re.Pattern[str]"]) -> bool:
    parts = rel.split("/")
    for i, part in enumerate(parts[:-1]):
        if _skipped_dir("/".join(parts[:i + 1]), part):
            return False
    if not language(rel):
        return False
    return not any(rx.match(rel) or rx.match(parts[-1]) for rx in extra)


def git_files(root: Path, timeout: float = 60) -> Optional[List[str]]:
    git = shutil.which("git")
    if not git or not (root / ".git").exists() and not _inside_git(git, root):
        return None
    try:
        res = subprocess.run([git, "-c", "core.quotepath=off", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                             cwd=str(root), capture_output=True, timeout=timeout, **_hidden())
    except (OSError, subprocess.SubprocessError):
        return None
    if res.returncode != 0:
        return None
    return sorted({p for p in res.stdout.decode("utf-8", "replace").split("\0") if p})


def _inside_git(git: str, root: Path) -> bool:
    try:
        res = subprocess.run([git, "rev-parse", "--is-inside-work-tree"], cwd=str(root), capture_output=True, timeout=10, **_hidden())
    except (OSError, subprocess.SubprocessError):
        return False
    return res.returncode == 0 and res.stdout.strip() == b"true"


def _hidden() -> dict:
    if os.name == "nt":
        return {"creationflags": 0x08000000}
    return {}


def walk_files(root: Path, check: Callable[[], None] = lambda: None) -> List[str]:
    ignore = Ignore()
    found: List[str] = []
    for current, dirs, files in os.walk(root):
        check()
        rel_dir = os.path.relpath(current, root).replace("\\", "/")
        rel_dir = "" if rel_dir == "." else rel_dir
        if ".gitignore" in files:
            ignore.add_file(rel_dir, Path(current) / ".gitignore")
        keep = []
        for d in sorted(dirs):
            rel = f"{rel_dir}/{d}" if rel_dir else d
            if _skipped_dir(rel, d) or d.startswith(".") and d not in (".github",) or ignore.ignored(rel, True):
                continue
            if os.path.islink(os.path.join(current, d)) or os.path.exists(os.path.join(current, d, "pyvenv.cfg")):
                continue
            keep.append(d)
        dirs[:] = keep
        for f in files:
            rel = f"{rel_dir}/{f}" if rel_dir else f
            if language(rel) and not ignore.ignored(rel, False):
                found.append(rel)
    return sorted(found)


def list_files(root: Path, *, max_bytes: int = 1 << 20, extra_ignore: Iterable[str] = (), use_git: bool = True,
               check: Callable[[], None] = lambda: None) -> Tuple[List[Found], str, int]:
    extra = [re.compile(_glob_regex(p.strip().strip("/")) + r"\Z") for p in extra_ignore if p.strip()]
    names = git_files(root) if use_git else None
    source = "git" if names is not None else "walk"
    if names is None:
        names = walk_files(root, check)
    out: List[Found] = []
    skipped = 0
    for rel in names:
        if not _wanted(rel, extra):
            continue
        try:
            st = (root / rel).stat()
        except OSError:
            continue
        if st.st_size > max_bytes:
            skipped += 1
            continue
        out.append(Found(rel, st.st_size, st.st_mtime))
    return out, source, skipped
