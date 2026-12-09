"""The page's JSON routes: repositories, indexing jobs, the galaxy graph, a file's card, hotspots, cycles, stats, search and PNG export."""

import base64
import re
import time

from kit import App, HttpError, Request

from .service import Service


def _repo(service: Service, req: Request) -> dict:
    return service.atlas.repo(req.arg("repo"))


def add_routes(app: App, service: Service) -> None:
    atlas = service.atlas

    @app.route("GET", "api/repos")
    def repos(req: Request):
        running = [j.snapshot() for j in service.jobs.running("index")]
        return {"repos": atlas.repos(), "indexing": running, "fts": service.db.fts}

    @app.route("POST", "api/index")
    def index(req: Request):
        body = req.json() or {}
        if not isinstance(body, dict):
            raise HttpError(400, "send {\"path\": \"...\"}")
        job = service.start(str(body.get("path") or ""), bool(body.get("force")))
        return {"job": job.id, "title": job.title}

    @app.route("GET", "api/graph")
    def graph(req: Request):
        return atlas.graph(_repo(service, req))

    @app.route("GET", "api/file")
    def file(req: Request):
        repo = _repo(service, req)
        f = atlas.file(repo, req.arg("path"))
        out_refs, in_refs = atlas.ref_neighbours(f, 10)
        return {"file": f, "symbols": atlas.outline(f), "imports": atlas.imports_of(f), "importers": atlas.importers(f),
                "uses": out_refs, "used_by": in_refs}

    @app.route("GET", "api/hotspots")
    def hotspots(req: Request):
        rows, history = atlas.hotspots(_repo(service, req), req.arg("tests") == "1")
        return {"history": history, "files": rows[:200]}

    @app.route("GET", "api/cycles")
    def cycles(req: Request):
        return {"cycles": atlas.cycles(_repo(service, req))[:200]}

    @app.route("GET", "api/stats")
    def stats(req: Request):
        return atlas.stats(_repo(service, req))

    @app.route("GET", "api/search")
    def search(req: Request):
        return atlas.search(_repo(service, req), req.arg("q"))

    @app.route("POST", "api/export")
    def export(req: Request):
        repo = _repo(service, req)
        data = req.body
        if data.startswith(b"data:image/png;base64,"):
            data = base64.b64decode(data.split(b",", 1)[1])
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise HttpError(400, "send the picture as PNG bytes")
        name = re.sub(r"[^\w.-]+", "-", repo["name"]).strip("-") or "repo"
        path = service.cfg.out_dir() / f"{name}-galaxy-{time.strftime('%Y%m%d-%H%M%S')}.png"
        path.write_bytes(data)
        return {"path": str(path), "bytes": len(data)}
