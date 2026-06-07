"""
Build Context node — resolves commit delta and assembles LLM context via ContextBuilder.

Responsibilities:
    1. Read last-processed SHA from CheckpointStore
    2. Get current HEAD SHA via git
    3. Ensure agents.md exists (create empty file if missing — LLM will populate it)
    4. Short-circuit if first run or no new commits
    5. Use ContextBuilder to gather all context sources (agents.md, git log, diff stat, code diff)
    6. Return assembled context string in state for the generate_update node
"""

import os

from mcp_tools.git_tools import run_git
from subgraphs.shared.checkpoint_store import CheckpointStore
from subgraphs.doc_updater.context_builder import ContextBuilder
from subgraphs.doc_updater.doc_models import BuildContextResult
from utils import log_step

_TAG = "doc_updater"


class BuildContextNode:
    """Resolves the commit delta and builds a rich context string for the LLM.

    Reads the last checkpoint from SQLite, determines if there are new commits,
    and uses ContextBuilder to assemble commit messages, diff stats, and code diffs
    into a single formatted context. Sets skip=True when there is nothing to process.
    """

    def __init__(self, store: CheckpointStore | None = None):
        """Initialize with an optional CheckpointStore instance.

        Args:
            store: CheckpointStore to use. If None, creates a default instance.
        """
        self._store = store or CheckpointStore()

    def __call__(self, state: dict) -> dict:
        """Execute the node: resolve delta → build context → return result.

        Args:
            state: Graph state with 'repo_name' and 'directory'.

        Returns:
            State update dict via BuildContextResult.to_dict().
        """
        repo_name = state["repo_name"]
        directory = state["directory"]

        log_step(tag=_TAG, message=f"build_context → repo='{repo_name}', dir='{directory}'")

        # 0. Ensure agents.md exists and read its content
        current_content = self._get_agents_md_content(directory=directory)

        # 1. Get current HEAD
        latest_commit_from_repo = self._get_head(directory=directory)
        if latest_commit_from_repo is None:
            return BuildContextResult.error(message="Failed to get HEAD").to_dict()

        # 2. Get last-processed commit from checkpoint store
        last_commit_from_store = self._store.get_latest_commit(repo_name=repo_name)
        log_step(tag=_TAG, message=f"from_store={last_commit_from_store or 'None (first run)'}, from_repo={latest_commit_from_repo[:8]}")

        # 3. Short-circuit: first run — checkpoint HEAD for next run
        if not last_commit_from_store:
            log_step(tag=_TAG, message="first run → checkpoint HEAD, skip analysis")
            self._store.set_latest_commit(repo_name=repo_name, commit=latest_commit_from_repo)
            return BuildContextResult.first_run(repo_name=repo_name, latest_commit_from_repo=latest_commit_from_repo).to_dict()

        # 4. Short-circuit: no new commits
        if last_commit_from_store == latest_commit_from_repo:
            log_step(tag=_TAG, message="no new commits → skip")
            return BuildContextResult.no_changes(repo_name=repo_name, commit=latest_commit_from_repo).to_dict()

        # 5. Build context using ContextBuilder (agents.md content passed in, no file I/O in builder)
        builder = ContextBuilder(
            directory=directory,
            last_commit_from_store=last_commit_from_store,
            latest_commit_from_repo=latest_commit_from_repo,
            current_content=current_content,
        )
        builder.add_git_context()
        builder.add_current_agents_md()
        context = builder.build()

        if not context:
            log_step(tag=_TAG, message="build_context ⚠️ all context sources returned empty")
            return BuildContextResult.error(message="No context could be gathered from git").to_dict()

        commit_count = builder.commit_count
        log_step(tag=_TAG, message=f"built context: {commit_count} commit(s), {len(context)} chars")

        return BuildContextResult.success(
            repo_name=repo_name,
            last_commit_from_store=last_commit_from_store,
            latest_commit_from_repo=latest_commit_from_repo,
            context=context,
            current_content=current_content,
            commit_count=commit_count,
        ).to_dict()

    # ── Private helpers ────────────────────────────────────────────────

    @staticmethod
    def _get_agents_md_content(directory: str) -> str:
        """Ensure agents.md exists and return its content.

        If the file doesn't exist, creates an empty one (LLM will populate it).
        Checks case-insensitive variants: agents.md, AGENTS.md, Agents.md.

        Args:
            directory: Absolute path to the checked-out repo.

        Returns:
            The file content (empty string if newly created).
        """
        for name in ("agents.md", "AGENTS.md", "Agents.md"):
            path = os.path.join(directory, name)
            if os.path.isfile(path):
                with open(path, encoding="utf-8") as f:
                    content = f.read()
                log_step(tag=_TAG, message=f"agents.md found at {path} ({len(content)} chars)")
                return content

        # Create empty file
        path = os.path.join(directory, "AGENTS.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write("")
        log_step(tag=_TAG, message=f"created empty agents.md at {path}")
        return ""

    @staticmethod
    def _get_head(directory: str) -> str | None:
        """Get the current HEAD SHA for the repo.

        Args:
            directory: Absolute path to the checked-out repo.

        Returns:
            Full SHA string, or None on failure.
        """
        try:
            return run_git(args=["rev-parse", "HEAD"], cwd=directory)
        except Exception as e:
            log_step(tag=_TAG, message=f"build_context ❌ failed to get HEAD: {e}")
            return None

