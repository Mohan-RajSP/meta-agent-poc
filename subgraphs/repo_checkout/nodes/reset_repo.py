"""Reset Repo node — cleans up leftover changes from previous runs."""

from langchain_core.messages import AIMessage

from mcp_tools.git_tools import is_git_repo, run_git
from subgraphs.repo_checkout.config import CheckoutState


class ResetRepoNode:
    """Resets an existing repo to a clean state before checkout.

    If the directory is not yet a git repo (fresh clone), this is a no-op.
    """

    def __call__(self, state: CheckoutState) -> dict:
        directory = state["directory"]

        if not is_git_repo(directory):
            print(f"  [checkout] reset_repo → skipped (not yet cloned)")
            return {
                "messages": [AIMessage(content="ℹ️ Repo not yet cloned, nothing to reset.")],
            }

        print(f"  [checkout] reset_repo → cleaning '{directory}'")

        try:
            # Discard all uncommitted changes (tracked files)
            run_git(["reset", "--hard", "HEAD"], cwd=directory)
            # Remove untracked files and directories
            run_git(["clean", "-fd"], cwd=directory)

            branch = run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=directory)
            print(f"  [checkout] reset_repo ✅ reset to HEAD on '{branch}'")
            return {
                "messages": [AIMessage(content=f"✅ Repo reset to clean state on branch '{branch}'.")],
            }
        except Exception as e:
            # Non-fatal — log and continue, checkout will handle the rest
            print(f"  [checkout] reset_repo ⚠️ reset failed: {e}")
            return {
                "messages": [AIMessage(content=f"⚠️ Repo reset failed: {e}. Continuing with checkout.")],
            }

