"""
Meta Client — headless batch runner for the Ground workflow.

Runs 'Ground <repo>' for each repository in the list, logs all output
to a timestamped markdown file for later analysis.

Usage:
    python meta_client.py

Output:
    runs/YYYY-MM-DD_HHMMSS.md — full log with per-repo sections and summary table.
"""

import asyncio
import os
import sys
import time
import uuid
from datetime import datetime

# ── Load environment variables FIRST ───────────────────────────────────────────
from dotenv import load_dotenv
load_dotenv()

from langchain_core.messages import HumanMessage

# ── Repositories to ground ─────────────────────────────────────────────────────
REPOS = [
    "langchain",
    # "ztna-ui-setup-mfe",
]

# ── Output directory ───────────────────────────────────────────────────────────
RUNS_DIR = os.path.join(os.path.dirname(__file__), "runs")


# ── Tee writer — duplicates stdout to file + console ──────────────────────────
class TeeWriter:
    """Write to both a file and the original stdout."""

    def __init__(self, filepath: str):
        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        self._file = open(filepath, "w", encoding="utf-8")
        self._console = sys.stdout

    def write(self, text: str) -> int:
        self._console.write(text)
        self._file.write(text)
        return len(text)

    def flush(self):
        self._console.flush()
        self._file.flush()

    def close(self):
        self._file.close()


# ── Per-repo runner ────────────────────────────────────────────────────────────
async def run_ground(graph, repo_name: str, config: dict) -> dict:
    """Invoke the graph with 'Ground <repo>' and return the result summary.

    Args:
        graph:     Compiled LangGraph graph.
        repo_name: Repository name to ground.
        config:    LangGraph config dict with thread_id.

    Returns:
        Dict with keys: repo, status ('success' | 'failed'), duration_s, message.
    """
    print(f"\n{'=' * 70}")
    print(f"## {repo_name}")
    print(f"{'=' * 70}\n")

    start = time.time()
    try:
        result = await graph.ainvoke({
            "messages": [HumanMessage(content=f"Ground {repo_name}")],
            "plan": [],
            "plan_halted": False,
        }, config)

        duration = time.time() - start
        last_message = result["messages"][-1].content
        plan = result.get("plan", [])
        halted = result.get("plan_halted", False)

        # Determine status from plan
        failed_steps = [s for s in plan if s.get("status") == "failed"]
        status = "failed" if halted or failed_steps else "success"

        print(f"\n**Result:** {last_message}\n")
        print(f"**Status:** {'❌ FAILED' if status == 'failed' else '✅ SUCCESS'}")
        print(f"**Duration:** {duration:.1f}s\n")

        return {
            "repo": repo_name,
            "status": status,
            "duration_s": round(duration, 1),
            "message": last_message[:200],
        }

    except Exception as e:
        duration = time.time() - start
        print(f"\n**Exception:** {e}\n")
        print(f"**Status:** ❌ EXCEPTION")
        print(f"**Duration:** {duration:.1f}s\n")
        return {
            "repo": repo_name,
            "status": "failed",
            "duration_s": round(duration, 1),
            "message": str(e)[:200],
        }


# ── Main ───────────────────────────────────────────────────────────────────────
async def main():
    timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    log_path = os.path.join(RUNS_DIR, f"{timestamp}.md")

    # Redirect stdout to tee (console + file)
    tee = TeeWriter(log_path)
    sys.stdout = tee

    print(f"# Meta Client — Ground Run")
    print(f"**Date:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"**Repos:** {', '.join(REPOS)}")
    print(f"**Log:** `{log_path}`\n")

    # Import and build the graph (reuse main.py's factory)
    from main import make_graph

    results = []
    async with make_graph() as graph:
        for repo in REPOS:
            # Each repo gets its own thread_id for isolated state
            config = {"configurable": {"thread_id": str(uuid.uuid4())}}
            summary = await run_ground(graph, repo, config)
            results.append(summary)

    # ── Summary table ──────────────────────────────────────────────────
    print(f"\n{'=' * 70}")
    print("## Summary")
    print(f"{'=' * 70}\n")
    print("| Repo | Status | Duration | Notes |")
    print("|------|--------|----------|-------|")
    for r in results:
        icon = "✅" if r["status"] == "success" else "❌"
        print(f"| {r['repo']} | {icon} {r['status']} | {r['duration_s']}s | {r['message'][:80]} |")

    total = sum(r["duration_s"] for r in results)
    passed = sum(1 for r in results if r["status"] == "success")
    print(f"\n**Total:** {len(results)} repos, {passed} passed, {len(results) - passed} failed, {total:.1f}s total")

    # Restore stdout and close log
    sys.stdout = tee._console
    tee.close()

    print(f"\n📄 Full log written to: {log_path}")


if __name__ == "__main__":
    asyncio.run(main())

