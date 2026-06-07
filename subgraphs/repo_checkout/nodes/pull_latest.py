"""Pull Latest node — checks out the default branch and pulls the latest changes."""

import traceback

from langchain_core.messages import AIMessage

from mcp_tools.git_tools import run_git, get_default_branch
from subgraphs.repo_checkout.config import CheckoutState


class PullLatestNode:
    """Checks out the target branch (or default) and fast-forward pulls the latest changes."""

    def __call__(self, state: CheckoutState) -> dict:
        directory = state["directory"]
        auth_url = state.get("auth_url", "")
        branch = state.get("branch", "")
        if not branch:
            branch = get_default_branch(directory)

        print(f"  [checkout] pull_latest → dir='{directory}', branch='{branch}'")

        try:
            # Ensure remote URL has current credentials
            if auth_url:
                try:
                    run_git(["remote", "set-url", "origin", auth_url], cwd=directory)
                except RuntimeError:
                    pass

            run_git(["fetch", "--all", "--prune"], cwd=directory)

            # Always checkout the target branch before pulling
            try:
                run_git(["checkout", branch], cwd=directory)
            except RuntimeError:
                run_git(["checkout", "-b", branch, f"origin/{branch}"], cwd=directory)

            # Deterministic pull: always specify origin and branch
            run_git(["pull", "origin", branch, "--ff-only"], cwd=directory)

            current_branch = run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=directory)
            commit = run_git(["rev-parse", "--short", "HEAD"], cwd=directory)
            msg = f"Pulled latest on branch '{current_branch}' (commit {commit})."
            print(f"  [checkout] pull_latest ✅ {msg}")
            return {
                "checkout_result": msg,
                "messages": [AIMessage(content=f"✅ {msg}")],
            }
        except Exception as e:
            error_msg = f"Pull failed: {e}"
            print(f"  [checkout] pull_latest ❌ {error_msg}")
            # Non-fatal — checkout already succeeded, just report the pull issue
            return {
                "checkout_result": f"Checkout succeeded but pull failed: {e}",
                "last_error": f"{type(e).__name__}: {e}\n{traceback.format_exc()}",
                "messages": [AIMessage(content=f"⚠️ Checkout succeeded but {error_msg}")],
            }

