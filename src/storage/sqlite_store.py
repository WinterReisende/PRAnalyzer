from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from ..models.schemas import PullRequestData


class SQLiteStore:
    """PR 数据本地缓存，支持增量更新。"""

    def __init__(self, db_path: str):
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path)
        self._conn.row_factory = sqlite3.Row
        self._create_tables()

    def _create_tables(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS prs (
                repo_name TEXT NOT NULL,
                pr_number INTEGER NOT NULL,
                title TEXT NOT NULL,
                body TEXT,
                author TEXT NOT NULL,
                state TEXT NOT NULL,
                merged INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                merged_at TEXT,
                closed_at TEXT,
                additions INTEGER NOT NULL DEFAULT 0,
                deletions INTEGER NOT NULL DEFAULT 0,
                changed_files INTEGER NOT NULL DEFAULT 0,
                commits INTEGER NOT NULL DEFAULT 0,
                labels TEXT NOT NULL DEFAULT '[]',
                review_comments INTEGER NOT NULL DEFAULT 0,
                comments INTEGER NOT NULL DEFAULT 0,
                fetched_at TEXT NOT NULL DEFAULT (datetime('now')),
                PRIMARY KEY (repo_name, pr_number)
            );

            CREATE TABLE IF NOT EXISTS analysis_cache (
                repo_name TEXT NOT NULL,
                analysis_type TEXT NOT NULL,
                data_json TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                PRIMARY KEY (repo_name, analysis_type)
            );
        """)
        self._conn.commit()

    # ── PR CRUD ──────────────────────────────────────────

    def upsert_pr(self, pr: PullRequestData) -> None:
        self._conn.execute(
            """INSERT OR REPLACE INTO prs
               (repo_name, pr_number, title, body, author, state, merged,
                created_at, merged_at, closed_at, additions, deletions,
                changed_files, commits, labels, review_comments, comments, fetched_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                pr.repo_name, pr.pr_number, pr.title, pr.body, pr.author,
                pr.state, int(pr.merged),
                pr.created_at.isoformat(),
                pr.merged_at.isoformat() if pr.merged_at else None,
                pr.closed_at.isoformat() if pr.closed_at else None,
                pr.additions, pr.deletions, pr.changed_files, pr.commits,
                json.dumps(pr.labels), pr.review_comments, pr.comments,
                datetime.now().isoformat(),
            ),
        )
        self._conn.commit()

    def upsert_prs(self, prs: list[PullRequestData]) -> None:
        for pr in prs:
            self.upsert_pr(pr)

    def get_prs(self, repo_name: str) -> list[PullRequestData]:
        rows = self._conn.execute(
            "SELECT * FROM prs WHERE repo_name = ? ORDER BY created_at DESC",
            (repo_name,),
        ).fetchall()
        return [self._row_to_pr(r) for r in rows]

    def get_pr_count(self, repo_name: str) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) AS cnt FROM prs WHERE repo_name = ?", (repo_name,)
        ).fetchone()
        return row["cnt"] if row else 0

    def get_prs_by_state(self, repo_name: str, merged: bool | None = None) -> list[PullRequestData]:
        if merged is True:
            rows = self._conn.execute(
                "SELECT * FROM prs WHERE repo_name = ? AND merged = 1 ORDER BY created_at DESC",
                (repo_name,),
            ).fetchall()
        elif merged is False:
            rows = self._conn.execute(
                "SELECT * FROM prs WHERE repo_name = ? AND merged = 0 AND state = 'closed' ORDER BY created_at DESC",
                (repo_name,),
            ).fetchall()
        else:
            return self.get_prs(repo_name)
        return [self._row_to_pr(r) for r in rows]

    # ── 分析结果缓存 ────────────────────────────────────

    def save_analysis(self, repo_name: str, analysis_type: str, data: Any) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO analysis_cache (repo_name, analysis_type, data_json, created_at) VALUES (?, ?, ?, ?)",
            (repo_name, analysis_type, json.dumps(data, ensure_ascii=False, default=str), datetime.now().isoformat()),
        )
        self._conn.commit()

    def get_analysis(self, repo_name: str, analysis_type: str) -> dict | None:
        row = self._conn.execute(
            "SELECT data_json FROM analysis_cache WHERE repo_name = ? AND analysis_type = ?",
            (repo_name, analysis_type),
        ).fetchone()
        return json.loads(row["data_json"]) if row else None

    def close(self) -> None:
        """关闭数据库连接。"""
        self._conn.close()

    # ── helpers ──────────────────────────────────────────

    def _row_to_pr(self, row: sqlite3.Row) -> PullRequestData:
        def _dt(val: str | None) -> datetime | None:
            return datetime.fromisoformat(val) if val else None

        return PullRequestData(
            repo_name=row["repo_name"],
            pr_number=row["pr_number"],
            title=row["title"],
            body=row["body"],
            author=row["author"],
            state=row["state"],
            merged=bool(row["merged"]),
            created_at=datetime.fromisoformat(row["created_at"]),
            merged_at=_dt(row["merged_at"]),
            closed_at=_dt(row["closed_at"]),
            additions=row["additions"],
            deletions=row["deletions"],
            changed_files=row["changed_files"],
            commits=row["commits"],
            labels=json.loads(row["labels"]) if row["labels"] else [],
            review_comments=row["review_comments"],
            comments=row["comments"],
        )
