"""Code Atlas: the composition root. build(cfg) wires the index, the tools and the page; run directly it serves them."""

from pathlib import Path
from typing import Any, Optional

from kit import App, Config, HttpAgi, Jobs, ToolRegistry, serve

from app.routes import add_routes
from app.service import Service
from app.tools import make_tools

INSTRUCTIONS = ("Code Atlas maps code repositories. Call index_repo with a folder first (it is incremental), then "
                "get_repo_map to orient yourself within a token budget, find_symbol / show_outline / find_references to "
                "navigate, show_dependencies for imports and cycles, find_hotspots and find_dead_code for cleanup.")


def build(cfg: Config, agi: Optional[Any] = None) -> App:
    jobs = Jobs(workers=2)
    service = Service(cfg, jobs, agi if agi is not None else HttpAgi(cfg.agi_url, cfg.key))
    app = App(cfg, ToolRegistry(make_tools(service)), instructions=INSTRUCTIONS, jobs=jobs)
    app.page(Path(__file__).resolve().parent / "ui", subtitle="The shape of your code: a ranked map, its hotspots and cycles")
    add_routes(app, service)
    app.service = service
    return app


if __name__ == "__main__":
    serve(build(Config.from_env()))
