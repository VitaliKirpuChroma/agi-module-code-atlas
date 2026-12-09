"""The index on disk: repositories, files, symbols, imports, the names each file uses and the file graph, in SQLite, with FTS5 symbol search when this SQLite has it."""

import sqlite3
from pathlib import Path
from typing import Union

from kit import Store

MIGRATIONS = [
    """
    CREATE TABLE repos (id INTEGER PRIMARY KEY, root TEXT UNIQUE NOT NULL, name TEXT NOT NULL, indexed_at REAL,
        took REAL, source TEXT, head TEXT, has_git INTEGER DEFAULT 0, churn_days INTEGER DEFAULT 0,
        files INTEGER DEFAULT 0, symbols INTEGER DEFAULT 0, lines INTEGER DEFAULT 0, cycles INTEGER DEFAULT 0);
    CREATE TABLE files (id INTEGER PRIMARY KEY, repo_id INTEGER NOT NULL REFERENCES repos(id) ON DELETE CASCADE,
        path TEXT NOT NULL, lang TEXT NOT NULL, size INTEGER, mtime REAL, lines INTEGER, sloc INTEGER,
        complexity INTEGER, package TEXT, rank REAL DEFAULT 0, commits INTEGER DEFAULT 0, churn INTEGER DEFAULT 0,
        authors INTEGER DEFAULT 0, UNIQUE(repo_id, path));
    CREATE TABLE symbols (id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
        name TEXT NOT NULL, kind TEXT, line INTEGER, end_line INTEGER, signature TEXT, parent TEXT, doc TEXT,
        exported INTEGER, flags TEXT);
    CREATE INDEX symbols_name ON symbols(name COLLATE NOCASE);
    CREATE INDEX symbols_file ON symbols(file_id);
    CREATE TABLE imports (id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
        spec TEXT NOT NULL, names TEXT, line INTEGER, local INTEGER, targets TEXT DEFAULT '');
    CREATE INDEX imports_file ON imports(file_id);
    CREATE TABLE refs (file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE, name TEXT NOT NULL,
        count INTEGER, lines TEXT);
    CREATE INDEX refs_name ON refs(name);
    CREATE INDEX refs_file ON refs(file_id);
    CREATE TABLE edges (repo_id INTEGER NOT NULL REFERENCES repos(id) ON DELETE CASCADE,
        src INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
        dst INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE, kind TEXT NOT NULL, weight REAL, spec TEXT);
    CREATE INDEX edges_repo ON edges(repo_id);
    CREATE INDEX edges_src ON edges(src);
    CREATE INDEX edges_dst ON edges(dst);
    """,
]


def _fts_mode(db: Store) -> str:
    for mode, sql in (("trigram", "CREATE VIRTUAL TABLE IF NOT EXISTS symbol_fts USING fts5(name, signature, tokenize='trigram')"),
                      ("fts5", "CREATE VIRTUAL TABLE IF NOT EXISTS symbol_fts USING fts5(name, signature)")):
        try:
            db.run(sql)
            row = db.one("SELECT sql FROM sqlite_master WHERE name='symbol_fts'")
            have = str(row[0]) if row else ""
            return "trigram" if "trigram" in have else mode
        except sqlite3.Error:
            continue
    return "like"


class Index(Store):
    def __init__(self, path: Union[str, Path], fts: bool = True):
        super().__init__(path, MIGRATIONS)
        self.fts = _fts_mode(self) if fts else "like"
