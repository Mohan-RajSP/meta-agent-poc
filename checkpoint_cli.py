"""
Checkpoint Store CLI — manage the SQLite checkpoint database.

Usage:
    python checkpoint_cli.py list                          # List all stored checkpoints
    python checkpoint_cli.py get <repo_name>               # Get SHA for a repo
    python checkpoint_cli.py set <repo_name> <sha>         # Set/update SHA for a repo
    python checkpoint_cli.py delete <repo_name>            # Delete a repo's checkpoint
    python checkpoint_cli.py reset                         # Delete ALL checkpoints
    python checkpoint_cli.py init                          # Re-initialize (create empty DB)
"""

import sys

from subgraphs.shared.checkpoint_store import CheckpointStore


def main():
    store = CheckpointStore()

    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    command = sys.argv[1].lower()

    if command == "init":
        store._ensure_table()
        print(f"✅ Database initialized at: {store._db_path}")

    elif command == "list":
        conn = store._connect()
        try:
            rows = conn.execute("SELECT key, value FROM kv ORDER BY key").fetchall()
        finally:
            conn.close()
        if not rows:
            print("(empty — no checkpoints stored)")
        else:
            print(f"{'Repo':<40} {'Last SHA'}")
            print("─" * 60)
            for key, value in rows:
                print(f"{key:<40} {value}")

    elif command == "get":
        if len(sys.argv) < 3:
            print("Usage: python checkpoint_cli.py get <repo_name>")
            sys.exit(1)
        repo = sys.argv[2]
        sha = store.get_latest_commit(repo_name=repo)
        if sha:
            print(f"{repo}: {sha}")
        else:
            print(f"{repo}: (not found)")

    elif command == "set":
        if len(sys.argv) < 4:
            print("Usage: python checkpoint_cli.py set <repo_name> <sha>")
            sys.exit(1)
        repo, sha = sys.argv[2], sys.argv[3]
        store.set_latest_commit(repo_name=repo, commit=sha)
        print(f"✅ {repo} → {sha}")

    elif command == "delete":
        if len(sys.argv) < 3:
            print("Usage: python checkpoint_cli.py delete <repo_name>")
            sys.exit(1)
        repo = sys.argv[2]
        if store.delete(repo_name=repo):
            print(f"✅ Deleted checkpoint for '{repo}'")
        else:
            print(f"⚠️  No checkpoint found for '{repo}'")

    elif command == "reset":
        confirm = input("⚠️  This will delete ALL checkpoints. Type 'yes' to confirm: ")
        if confirm.strip().lower() == "yes":
            conn = store._connect()
            try:
                conn.execute("DELETE FROM kv")
                conn.commit()
            finally:
                conn.close()
            print("✅ All checkpoints deleted.")
        else:
            print("Cancelled.")

    else:
        print(f"Unknown command: {command}")
        print(__doc__)
        sys.exit(1)


if __name__ == "__main__":
    main()

