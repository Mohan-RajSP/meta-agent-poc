"""
Checkpoint Store — SQLite3 key-value store for tracking last-processed commit per repo.

Simple, minimal, no external dependencies. Single table, class with two methods.

Usage:
    from subgraphs.shared.checkpoint_store import CheckpointStore

    store = CheckpointStore()                                        # Uses default DB path
    commit = store.get_latest_commit(repo_name="my-service")        # Returns commit or None
    store.set_latest_commit(repo_name="my-service", commit="abc")   # Persists commit
"""

import os
import sqlite3

# ── Default database path ──────────────────────────────────────────────────────
# Lives in the AI project root, not inside target repos.
_DEFAULT_DB_PATH = os.environ.get(
    "CHECKPOINT_DB_PATH",
    os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "checkpoints.db"),
)

# ── Schema ─────────────────────────────────────────────────────────────────────
_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS kv (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class CheckpointStore:
    """SQLite3-backed key-value store for commit checkpoints.

    Each repo name maps to a single commit. Thread-safe via SQLite's built-in locking.
    Keys are normalized to lowercase and trimmed for case-insensitive lookups.
    """

    def __init__(self, db_path: str = _DEFAULT_DB_PATH):
        """Initialize the store.

        Args:
            db_path: Path to the SQLite database file. Defaults to project root/checkpoints.db.
        """
        self._db_path = db_path
        self._ensure_table()

    @staticmethod
    def _normalize_key(key: str) -> str:
        """Normalize a repo name: strip whitespace and lowercase."""
        return key.strip().lower()

    def _connect(self) -> sqlite3.Connection:
        """Open a connection to the checkpoint database."""
        return sqlite3.connect(database=self._db_path)

    def _ensure_table(self) -> None:
        """Create the kv table if it doesn't exist."""
        conn = self._connect()
        try:
            conn.execute(_CREATE_TABLE)
            conn.commit()
        finally:
            conn.close()

    def get_latest_commit(self, repo_name: str) -> str | None:
        """Fetch the last-processed commit for a repo.

        Args:
            repo_name: Repository name (used as the key). Case-insensitive.

        Returns:
            The commit string, or None if this repo has never been processed.
        """
        key = self._normalize_key(repo_name)
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT value FROM kv WHERE key = ?",
                (key,),
            ).fetchone()
            return row[0] if row else None
        finally:
            conn.close()

    def set_latest_commit(self, repo_name: str, commit: str) -> None:
        """Persist the last-processed commit for a repo.

        Uses INSERT OR REPLACE so the first call creates and subsequent calls update.

        Args:
            repo_name: Repository name (used as the key). Case-insensitive.
            commit:    The commit identifier to store.
        """
        key = self._normalize_key(repo_name)
        conn = self._connect()
        try:
            conn.execute(
                "INSERT OR REPLACE INTO kv (key, value) VALUES (?, ?)",
                (key, commit.strip()),
            )
            conn.commit()
        finally:
            conn.close()

    def delete(self, repo_name: str) -> bool:
        """Delete a repo's checkpoint.

        Args:
            repo_name: Repository name. Case-insensitive.

        Returns:
            True if a row was deleted, False if not found.
        """
        key = self._normalize_key(repo_name)
        conn = self._connect()
        try:
            cursor = conn.execute("DELETE FROM kv WHERE key = ?", (key,))
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()
