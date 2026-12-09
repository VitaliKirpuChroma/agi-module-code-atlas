"""Ties the parts together for tools and page alike: settings, the index, background indexing jobs and the events they send."""

from pathlib import Path
from typing import Any, Optional

from kit import Config, Context, Jobs, Result, ToolError
from kit.jobs import Job
from kit.text import human_duration, plural

from .atlas import Atlas
from .db import Index
from .indexer import Indexer, Summary
from .repomap import RepoMap


class Service:
    def __init__(self, cfg: Config, jobs: Jobs, agi: Any, db: Optional[Index] = None):
        self.cfg = cfg
        self.jobs = jobs
        self.agi = agi
        self.db = db or Index(cfg.data_path("atlas.db"))
        self.atlas = Atlas(self.db)
        self.maps = RepoMap(self.atlas)

    @property
    def map_tokens(self) -> int:
        return int(max(256, min(32000, self.cfg.number("map_tokens", 2048))))

    def indexer(self) -> Indexer:
        ignore = tuple(p.strip() for p in self.cfg.setting("ignore").replace(";", ",").split(",") if p.strip())
        return Indexer(self.db, max_bytes=int(max(16, self.cfg.number("max_file_kb", 512)) * 1024), extra_ignore=ignore,
                       churn_days=int(max(0, self.cfg.number("churn_days", 365))))

    def root_for(self, path: str) -> Path:
        raw = (path or "").strip().strip('"')
        if not raw:
            repos = self.atlas.repos()
            if repos:
                return Path(repos[0]["root"])
            raise ToolError("Say which folder to index: path, like C:\\code\\my-app or ~/src/project.")
        root = Path(raw).expanduser()
        try:
            root = root.resolve()
        except OSError:
            pass
        if root.is_file():
            root = root.parent
        if not root.is_dir():
            raise ToolError(f"There is no folder {raw}. Give the repository's folder.")
        return root

    def start(self, path: str, force: bool = False) -> Job:
        root = self.root_for(path)
        title = f"Index {root}"
        for job in self.jobs.running("index"):
            if job.title == title:
                return job
        return self.jobs.start("index", title, lambda ctx: self._index(root, ctx, force))

    def _index(self, root: Path, ctx: Context, force: bool) -> Result:
        s = self.indexer().run(root, ctx, force=force)
        text = describe(s)
        self.agi.event("index_done", text.split("\n")[0], key=s.root, name=s.name)
        if s.new_cycles:
            self.agi.event("cycles_found", f"{plural(s.new_cycles, 'new import cycle')} in {s.name}", key=s.root, name=s.name)
        return Result(text, data={"repo": s.name, "root": s.root, "files": s.files, "parsed": s.parsed,
                                  "unchanged": s.unchanged, "removed": s.removed, "symbols": s.symbols, "cycles": s.cycles})


def describe(s: Summary) -> str:
    langs = ", ".join(f"{k} {v}" for k, v in list(s.languages.items())[:6])
    first = (f"Indexed {s.name}: {plural(s.files, 'file')}, {plural(s.symbols, 'symbol')}, {s.lines:,} lines "
             f"in {human_duration(s.took)}.")
    lines = [first,
             f"Parsed {s.parsed}, unchanged {s.unchanged}, removed {s.removed}" + (f", unreadable {s.failed}" if s.failed else "")
             + (f", skipped as too big {s.too_big}" if s.too_big else "") + f" (files from {s.source}).",
             f"Languages: {langs or 'none found'}.",
             f"Imports: {s.imports:,}, {s.resolved:,} resolved to files; graph: {s.import_edges:,} import and "
             f"{s.ref_edges:,} reference links; {plural(s.cycles, 'import cycle')}.",
             "Git history: read." if s.git else "Git history: none (hotspots use size × complexity).",
             "Next: get_repo_map for the overview, find_symbol to jump to code, find_hotspots for risky files."]
    if not s.files:
        lines[-1] = "No source files found: check the folder, or the ignore setting."
    return "\n".join(lines)
