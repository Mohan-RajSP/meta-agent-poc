"""
Prepare Workflow Parameters node — resolves defaults for repo_name and latest_commit_from_repo.

Runs before prepare_pr_params to ensure the subgraph state has valid values,
regardless of what the caller (LLM tool wrapper or direct invocation) provides.

Mirrors the PrepareCheckoutNode pattern from repo_checkout.
"""

import os

from langchain_core.messages import AIMessage

from mcp_tools.git_tools import WORKSPACE_DIR, run_git
from utils import log_step

_TAG = "pr_creator"


class PrepareWorkflowParametersNode:
    """Validates and resolves workflow state defaults before the main workflow begins.

    Responsibilities:
        1. Resolve directory to absolute path (relative → WORKSPACE_DIR/dir).
        2. Derive repo_name from directory basename if not provided.
        3. Resolve latest_commit_from_repo from HEAD if not provided.
    """

    def __call__(self, state: dict) -> dict:
        directory = state.get("directory", "")
        repo_name = state.get("repo_name", "")
        latest_commit_from_repo = state.get("latest_commit_from_repo", "")

        # ── Resolve directory to absolute path ────────────────────────────
        resolved_dir = directory
        if directory and not os.path.isabs(directory):
            resolved_dir = os.path.join(WORKSPACE_DIR, directory)

        # ── Derive repo_name from directory basename ──────────────────────
        if not repo_name and directory:
            repo_name = os.path.basename(directory.rstrip("/\\")) or ""

        # ── Resolve latest_commit_from_repo from HEAD ─────────────────────
        if not latest_commit_from_repo and os.path.isdir(resolved_dir):
            try:
                latest_commit_from_repo = run_git(
                    ["rev-parse", "HEAD"], cwd=resolved_dir
                )
            except RuntimeError:
                log_step(
                    tag=_TAG,
                    message="prepare_workflow_params ⚠️ Could not resolve HEAD commit",
                    icon="⚠️",
                )

        log_step(
            tag=_TAG,
            message=(
                f"prepare_workflow_params ✅ directory='{resolved_dir}', "
                f"repo_name='{repo_name}', "
                f"HEAD='{latest_commit_from_repo[:8] if latest_commit_from_repo else 'unknown'}'"
            ),
            icon="✅",
        )

        return {
            "repo_name": repo_name,
            "latest_commit_from_repo": latest_commit_from_repo,
            "messages": [AIMessage(content="✅ PR preparation complete.")],
        }
