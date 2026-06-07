"""Execute PR node — creates branch and PR using the approved draft."""

import traceback

from langchain_core.messages import AIMessage

from subgraphs.pr_creator.config import PRState, create_branch, create_pr, run_git
from subgraphs.pr_creator.pr_models import PRDraft
from mcp_tools.git_tools import get_default_branch
from utils import log_step

_TAG = "pr_creator"


class ExecutePRNode:
    """Creates a git branch and opens a PR using the approved draft."""

    def __call__(self, state: PRState) -> dict:
        directory = state["directory"]
        draft_data = state.get("current_draft", {})

        if not draft_data:
            return {"messages": [AIMessage(content="No draft available to execute.")]}

        draft = PRDraft(**draft_data)

        # Display the approved draft before execution
        log_step(tag=_TAG, message=f"{'═' * 60}")
        log_step(tag=_TAG, message="Executing approved PR draft", icon="📋")
        log_step(tag=_TAG, message=f"{'─' * 60}")
        log_step(tag=_TAG, message=f"Branch:  {draft.branch_name}")
        log_step(tag=_TAG, message=f"Commit:  {draft.commit_message}")
        log_step(tag=_TAG, message=f"Title:   {draft.pr_title}")
        log_step(tag=_TAG, message=f"Body:\n    {draft.pr_body[:300].replace(chr(10), chr(10) + '    ')}")
        log_step(tag=_TAG, message=f"{'═' * 60}")

        # Ensure we're on the default branch before creating the feature branch
        self._ensure_default_branch(directory)

        # Delete local feature branch if it already exists (leftover from previous run)
        self._delete_local_branch_if_exists(directory, draft.branch_name)

        results = []
        pr_url = ""

        # Create branch, commit, push
        try:
            branch_result = create_branch.invoke({
                "directory": directory,
                "branch_name": draft.branch_name,
                "commit_message": draft.commit_message,
            })
            results.append(f"✅ Branch: {branch_result}")
            log_step(tag=_TAG, message=f"Branch created: {branch_result}", icon="✅")
        except Exception as e:
            tb = traceback.format_exc()
            results.append(f"❌ Branch creation failed: {e}\n{tb}")
            log_step(tag=_TAG, message=f"Branch creation failed: {e}\n{tb}", icon="❌")
            return {
                "pr_url": "",
                "messages": [AIMessage(content="\n".join(results))],
            }

        # Create PR on GitHub
        try:
            pr_result = create_pr.invoke({
                "directory": directory,
                "branch_name": draft.branch_name,
                "pr_title": draft.pr_title,
                "pr_body": draft.pr_body,
            })
            pr_url = pr_result
            results.append(f"✅ PR: {pr_result}")
            log_step(tag=_TAG, message=f"PR created: {pr_url}", icon="🔗")
        except Exception as e:
            tb = traceback.format_exc()
            results.append(f"❌ PR creation failed: {e}\n{tb}")
            log_step(tag=_TAG, message=f"PR creation failed: {e}\n{tb}", icon="❌")

        # Switch back to default branch so the repo isn't left on the feature branch
        self._ensure_default_branch(directory)

        return {
            "pr_url": pr_url,
            "messages": [AIMessage(content=(
                "\n".join(results)
                + f"\n\n**Branch:** `{draft.branch_name}`\n"
                f"**Commit:** {draft.commit_message}\n"
                f"**PR Title:** {draft.pr_title}\n"
                f"**PR Body:**\n{draft.pr_body}"
            ))],
        }

    # ── Private helpers ───────────────────────────────────────────────────

    @staticmethod
    def _ensure_default_branch(directory: str) -> None:
        """Switch to the default branch. Best-effort — never raises."""
        try:
            default = get_default_branch(directory)
            run_git(["checkout", default], cwd=directory)
            log_step(tag=_TAG, message=f"Switched to '{default}'")
        except Exception as e:
            log_step(tag=_TAG, message=f"Failed to switch to default branch: {e}\n{traceback.format_exc()}", icon="⚠️")

    @staticmethod
    def _delete_local_branch_if_exists(directory: str, branch_name: str) -> None:
        """Delete a local branch if it exists. Best-effort — never raises."""
        try:
            run_git(["branch", "-D", branch_name], cwd=directory)
            log_step(tag=_TAG, message=f"Deleted existing local branch '{branch_name}'")
        except RuntimeError:
            pass  # Branch doesn't exist locally — expected

