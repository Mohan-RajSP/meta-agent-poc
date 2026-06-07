"""Checkout node — idempotent clone-or-pull with retry tracking."""

import traceback

from langchain_core.messages import AIMessage

from mcp_tools.git_tools import clone_or_pull
from subgraphs.repo_checkout.config import CheckoutState


class CheckoutRepoNode:
    """Clones or pulls the repo using pre-validated values from state."""

    def __call__(self, state: CheckoutState) -> dict:
        auth_url = state["auth_url"]
        directory = state["directory"]
        branch = state.get("branch", "")
        retry_count = state.get("retry_count", 0)

        attempt = retry_count + 1
        print(f"  [checkout] checkout_repo → attempt {attempt}, dir='{directory}', branch='{branch or 'default'}'")

        try:
            result = clone_or_pull.invoke({
                "repo_url": auth_url,
                "directory": directory,
                "branch": branch,
            })
            print(f"  [checkout] checkout_repo ✅ {result[:80]}...")
            return {
                "checkout_result": result,
                "last_error": "",
                "succeeded": True,
                "retry_count": retry_count,
                "messages": [AIMessage(content=f"✅ {result}")],
            }
        except Exception as e:
            error_detail = f"{type(e).__name__}: {e}\n{traceback.format_exc()}"
            error_msg = f"Checkout failed (attempt {attempt}): {e}"
            print(f"  [checkout] checkout_repo ❌ {error_msg}")
            return {
                "checkout_result": "",
                "last_error": error_detail,
                "succeeded": False,
                "retry_count": retry_count + 1,
                "messages": [AIMessage(content=f"❌ {error_msg}")],
            }
