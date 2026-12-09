"""index_repo and get_repo_map: build the index, and read the token-budgeted map of the most important code."""

from typing import Any

from kit import Context, Result, Tool, ToolError, array, boolean, integer, obj, string

from ..service import Service

REPO = string("Which indexed repository: its folder or name. Leave out for the one indexed last.")


class IndexRepo(Tool):
    name = "index_repo"
    title = "Index a repository"
    description = ("Index a code repository (12 languages) into symbols, imports, a ranked file graph and git churn; only "
                   "changed files are parsed again. Run it before the other tools and after big changes. Gives back counts "
                   "and what to call next; long runs continue as a job.")
    input_schema = obj({
        "path": string("The repository folder, like C:\\code\\app. Leave out to refresh the one indexed last."),
        "force": boolean("Parse every file again even if it did not change.", default=False),
    })
    idempotent = True

    def __init__(self, service: Service):
        self.s = service

    def run(self, args: dict, ctx: Context) -> Any:
        job = self.s.start(args.get("path", ""), args["force"])
        return self.s.jobs.watch(ctx, job, wait=20)


class GetRepoMap(Tool):
    name = "get_repo_map"
    title = "Repo map"
    description = ("Get a compact map of a repository for orienting yourself: the most important files first (PageRank over "
                   "imports and references) with their key class and function signatures, bodies left out, within a token "
                   "budget. Set focus to files or symbols you work on to get the code around them.")
    input_schema = obj({
        "repo": REPO,
        "budget": integer("Most tokens the map may use (about 4 characters each). Default: the map_tokens setting.",
                          minimum=256, maximum=32000),
        "focus": array("Files (paths) or symbol names to centre the map on.", string("A path or a symbol name."), max_items=20),
        "path": string("Only files under this folder, like src/api.", default=""),
        "include_tests": boolean("Also map test files.", default=False),
    })
    read_only = True

    def __init__(self, service: Service):
        self.s = service

    def run(self, args: dict, ctx: Context) -> Any:
        repo = self.s.atlas.repo(args.get("repo", ""))
        budget = args.get("budget") or self.s.map_tokens
        text, data = self.s.maps.build(repo, budget, args.get("focus") or [], args["include_tests"], args["path"])
        if not data["files"]:
            raise ToolError(f"Nothing to map in {repo['name']}" + (f" under {args['path']}" if args["path"] else "")
                            + ". Check the path, or call index_repo again.")
        return Result(text, data=data)
