"""Sub-graphs package — builds, tools, and public API."""

import asyncio
import concurrent.futures
import os
import uuid

from langchain_core.messages import HumanMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import MemorySaver

from constants import AUTONOMOUS
from subgraphs.pr_creator import build_pr_subgraph, PRState, PRDraft, PRGrade
from subgraphs.repo_checkout import build_checkout_subgraph, CheckoutState
from subgraphs.doc_updater import build_doc_updater_subgraph
from subgraphs.shared.checkpoint_store import CheckpointStore
from mcp_tools.git_tools import WORKSPACE_DIR


# ── Async-to-sync bridge for subgraph invocation ──────────────────────────────
_executor = concurrent.futures.ThreadPoolExecutor(max_workers=2)


def _run_async(coro):
    """Run an async coroutine in a fresh event loop (for sync tool context)."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _invoke_subgraph(coro):
    """Submit to thread pool to avoid 'already running loop' errors."""
    future = _executor.submit(_run_async, coro)
    return future.result(timeout=300)


def _make_thread_config() -> dict:
    """Create a unique config with thread_id for a subgraph invocation."""
    return {"configurable": {"thread_id": str(uuid.uuid4())}}


def _invoke_pr_with_approval(pr_subgraph, state: dict, config: dict) -> dict:
    """Invoke the PR subgraph with interrupt-based approval handling.

    When AUTONOMOUS=false the approval node calls ``interrupt()``, which
    pauses the graph.  This function detects the pause, prompts the user,
    and resumes with the answer.

    Args:
        pr_subgraph: The compiled PR-creator subgraph (with checkpointer).
        state:       Initial PRState dict.
        config:      Config dict with ``thread_id`` (required for checkpointer).

    Returns:
        Final subgraph result dict.
    """
    from langgraph.types import Command

    # First invocation — may pause at the approval node
    result = _invoke_subgraph(pr_subgraph.ainvoke(state, config))

    # Check if the graph paused (hasn't reached END)
    state_snapshot = pr_subgraph.get_state(config)
    if not state_snapshot.next:
        return result  # Graph completed — no interrupt happened

    # Look for interrupt payload in tasks
    for task in state_snapshot.tasks:
        if hasattr(task, "interrupts") and task.interrupts:
            info = task.interrupts[0].value
            print(f"\n{'═' * 60}")
            print(f"⏸️  {info.get('message', 'Approval needed')}")
            if info.get("draft_summary"):
                print(f"\n{info['draft_summary']}")
            print(f"{'═' * 60}")
            answer = input("Your answer (yes/no): ").strip()

            # Resume the graph with the user's answer
            result = _invoke_subgraph(
                pr_subgraph.ainvoke(Command(resume=answer), config)
            )
            break

    return result


# ── Sub-graph wrapper tools ────────────────────────────────────────────────────
def make_subgraph_tools(pr_subgraph, checkout_subgraph, doc_updater_subgraph):
    """Create @tool wrappers that expose compiled sub-graphs as LLM-callable tools.

    The LLM sees these exactly like any other tool — same bind_tools / ToolNode flow.
    Each tool invokes a full sub-graph (with retries, routing, failure analysis)
    and returns the final message content.

    Args:
        pr_subgraph:          Compiled PR-creator sub-graph.
        checkout_subgraph:    Compiled repo-checkout sub-graph.
        doc_updater_subgraph: Compiled doc-updater sub-graph.

    Returns:
        List of @tool functions: [checkout_repo, create_pr, update_agents_md].
    """

    @tool
    def checkout_repo(
        repo_url: str,
        directory: str = "",
        branch: str = "",
    ) -> str:
        """Clone a git repository, or pull latest if already cloned. Idempotent.

        Use this when the user asks to checkout, clone, or pull a repository.

        Args:
            repo_url:  The git remote URL (HTTPS or SSH). Required.
            directory: Absolute path to clone into. Leave empty to use default workspace.
            branch:    Branch to checkout. Leave empty to use the remote default.

        Returns:
            Status message — what was cloned or pulled.
        """
        config = _make_thread_config()
        result = _invoke_subgraph(
            checkout_subgraph.ainvoke({
                "messages": [HumanMessage(content=f"Checkout repo: {repo_url}")],
                "repo_url": repo_url,
                "auth_url": "",
                "directory": directory,
                "branch": branch,
                "checkout_result": "",
                "retry_count": 0,
                "last_error": "",
                "succeeded": False,
            }, config)
        )
        msg = result["messages"][-1].content
        resolved_dir = result.get("directory", "")
        if resolved_dir:
            msg += f"\n📂 Directory: {resolved_dir}"
        return msg

    @tool
    def create_pr(
        directory: str,
        repo_name: str = "",
        last_commit_from_store: str = "",
        latest_commit_from_repo: str = "",
    ) -> str:
        """Create a pull request for local changes in a git repository.

        Use this when the user asks to create, open, or raise a PR.
        This will: diff the changes, stage files, generate a branch name and PR description,
        grade the quality, create the branch + PR on GitHub, and save the checkpoint.

        Args:
            directory: Absolute path to the git repository with uncommitted changes. Required.
            repo_name: Repository name (used as checkpoint key). Optional.
            last_commit_from_store: Previous checkpoint commit. Optional.
            latest_commit_from_repo: Current HEAD commit to checkpoint after PR. Optional.

        Returns:
            The result — PR URL or error message.
        """
        config = _make_thread_config()
        state = {
            "messages": [HumanMessage(content=f"Create a PR for changes in: {directory}")],
            "directory": directory,
            "repo_name": repo_name,
            "last_commit_from_store": last_commit_from_store,
            "latest_commit_from_repo": latest_commit_from_repo,
            "context": "",
            "diff_output": "",
            "pr_url": "",
            "current_draft": None,
            "current_grade": None,
            "grade_iteration": 0,
            "draft_approved": False,
            "approval_status": "",
            "succeeded": False,
        }

        # Non-autonomous: handle interrupt-based approval flow
        if not AUTONOMOUS:
            result = _invoke_pr_with_approval(pr_subgraph, state, config)
        else:
            result = _invoke_subgraph(pr_subgraph.ainvoke(state, config))

        # Check if user rejected (non-autonomous)
        if result.get("approval_status") == "rejected":
            return "❌ PR rejected by user. Workflow halted."

        # Build response with PR URL and execution details
        parts = []
        pr_url = result.get("pr_url", "")
        if pr_url:
            parts.append(f"🔗 PR URL: {pr_url}")

        # Include execute_pr + save_checkpoint results (last 2 AI messages)
        from langchain_core.messages import AIMessage as _AI
        ai_msgs = [m for m in result["messages"] if isinstance(m, _AI)]
        for m in ai_msgs[-2:]:
            parts.append(m.content)

        return "\n\n".join(parts)

    @tool
    def update_agents_md(
        repo_name: str,
        directory: str,
    ) -> str:
        """Analyze recent commits and update agents.md in a checked-out repository.

        Use this when the user asks to ground, update agents.md, or analyze repo changes.
        The repo must already be checked out locally. This will:
        1. Fetch the commit delta since last run
        2. Build context from commit messages and code diffs
        3. Generate an updated agents.md via LLM
        4. Grade and refine the update

        Args:
            repo_name: Repository name (e.g. "my-service"). Used as checkpoint key.
            directory: Absolute path to the checked-out git repository. Required.

        Returns:
            Status message — what was updated or why it was skipped.
        """
        # Resolve directory: if the path doesn't exist, fall back to WORKSPACE_DIR/repo_name
        if not os.path.isdir(directory):
            fallback = os.path.join(WORKSPACE_DIR, repo_name)
            if os.path.isdir(fallback):
                directory = fallback

        config = _make_thread_config()
        result = _invoke_subgraph(
            doc_updater_subgraph.ainvoke({
                "messages": [HumanMessage(content=f"Update agents.md for: {repo_name}")],
                "repo_name": repo_name,
                "directory": directory,
                "last_commit_from_store": "",
                "latest_commit_from_repo": "",
                "context": "",
                "current_content": "",
                "current_draft": None,
                "current_grade": None,
                "grade_iteration": 0,
                "draft_approved": False,
                "skip": False,
                "last_error": "",
                "succeeded": False,
            }, config)
        )

        # Build a rich status message including grade scores if available
        parts = [result["messages"][-1].content]
        grade = result.get("current_grade")
        if grade:
            scores = [
                grade.get(c, {}).get("score", 0)
                for c in ("accuracy", "completeness", "clarity", "preservation")
            ]
            avg = sum(scores) / len(scores) if scores else 0
            parts.append(
                f"\n📊 Grade: avg={avg:.1f}/5.0 | "
                f"accuracy={grade.get('accuracy', {}).get('score', '?')} "
                f"completeness={grade.get('completeness', {}).get('score', '?')} "
                f"clarity={grade.get('clarity', {}).get('score', '?')} "
                f"preservation={grade.get('preservation', {}).get('score', '?')}"
            )
            if grade.get("overall_feedback"):
                parts.append(f"Feedback: {grade['overall_feedback'][:200]}")

        last_commit_from_store = result.get("last_commit_from_store", "")
        latest_commit_from_repo = result.get("latest_commit_from_repo", "")
        if last_commit_from_store and latest_commit_from_repo:
            parts.append(f"Range: {last_commit_from_store[:8]}..{latest_commit_from_repo[:8]}")

        return "\n".join(parts)

    return [checkout_repo, update_agents_md, create_pr]


__all__ = [
    "build_pr_subgraph", "PRState", "PRDraft", "PRGrade",
    "build_checkout_subgraph", "CheckoutState",
    "build_doc_updater_subgraph",
    "CheckpointStore",
    "make_subgraph_tools",
]
