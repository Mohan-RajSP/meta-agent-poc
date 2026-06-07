"""
Save Checkpoint node — persists the latest processed commit to the checkpoint store.

Runs after execute_pr has created the branch and PR.
Single responsibility: persist the latest commit so the next run only processes new commits.
"""

from langchain_core.messages import AIMessage

from subgraphs.shared.checkpoint_store import CheckpointStore
from utils import log_step

_TAG = "pr_creator"


class SaveCheckpointNode:
    """Persists the latest_commit_from_repo to the checkpoint store after a successful PR."""

    def __init__(self, store: CheckpointStore | None = None):
        """Initialize with an optional CheckpointStore instance.

        Args:
            store: CheckpointStore to use. If None, creates a default instance.
        """
        self._store = store or CheckpointStore()

    def __call__(self, state: dict) -> dict:
        """Save the latest commit for this repo to the checkpoint store.

        Args:
            state: Graph state with 'repo_name', 'last_commit_from_store',
                   and 'latest_commit_from_repo'.

        Returns:
            State update dict with success message including previous and new commit.
        """
        repo_name = state.get("repo_name", "")
        last_commit_from_store = state.get("last_commit_from_store", "")
        latest_commit_from_repo = state.get("latest_commit_from_repo", "")

        if not repo_name or not latest_commit_from_repo:
            log_step(tag=_TAG, message="save_checkpoint ⚠️ missing repo_name or latest_commit_from_repo")
            return {
                "messages": [AIMessage(content="⚠️ Could not save checkpoint — missing data.")],
            }

        self._store.set_latest_commit(repo_name=repo_name, commit=latest_commit_from_repo)
        log_step(tag=_TAG, message=f"save_checkpoint ✅ {repo_name}: {last_commit_from_store[:8] if last_commit_from_store else 'None'} → {latest_commit_from_repo[:8]}")

        # Build message with previous → new commit for plan visibility
        if last_commit_from_store:
            detail = f"Previous: {last_commit_from_store[:8]} → New: {latest_commit_from_repo[:8]}"
        else:
            detail = f"Initial checkpoint: {latest_commit_from_repo[:8]}"

        return {
            "succeeded": True,
            "messages": [AIMessage(content=(
                f"✅ Checkpoint saved for {repo_name}. {detail}"
            ))],
        }

