"""Which language a file is in (by its extension) and the colour-free facts the UI and stats share."""

from pathlib import PurePosixPath

EXTENSIONS = {
    ".py": "python", ".pyi": "python",
    ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".ts": "typescript", ".tsx": "typescript", ".mts": "typescript", ".cts": "typescript",
    ".go": "go",
    ".java": "java", ".kt": "kotlin", ".kts": "kotlin", ".cs": "csharp",
    ".rs": "rust",
    ".c": "c", ".h": "c",
    ".cc": "cpp", ".cpp": "cpp", ".cxx": "cpp", ".hpp": "cpp", ".hh": "cpp", ".hxx": "cpp",
    ".rb": "ruby", ".php": "php",
}


def language(path: str) -> str:
    name = PurePosixPath(path).name.lower()
    if name.endswith((".min.js", ".bundle.js", ".min.mjs", ".min.cjs")):
        return ""
    return EXTENSIONS.get(PurePosixPath(name).suffix, "")


def is_test(path: str) -> bool:
    p = path.lower()
    name = PurePosixPath(p).name
    return (name.startswith("test_") or "_test." in name or ".test." in name or ".spec." in name
            or name.endswith("test.java") or name.endswith("tests.cs") or "/tests/" in "/" + p
            or "/test/" in "/" + p or "/__tests__/" in "/" + p or "/spec/" in "/" + p)
