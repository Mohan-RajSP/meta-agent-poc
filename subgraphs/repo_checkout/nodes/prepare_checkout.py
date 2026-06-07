"""Prepare checkout — validates GITHUB_TOKEN and builds the auth URL."""

import os

from langchain_core.messages import AIMessage

from mcp_tools.git_tools import WORKSPACE_DIR, repo_name_from_url
from subgraphs.repo_checkout.config import CheckoutState, MAX_RETRIES


class PrepareCheckoutNode:
    """Validates environment and prepares state for the checkout node.

    Responsibilities:
        1. Ensure repo_url is present.
        2. Ensure GITHUB_TOKEN is set (for HTTPS URLs).
        3. Build auth_url with the PAT embedded.
        4. Resolve the target directory.

    On validation failure the node sets retry_count = MAX_RETRIES so the
    router skips retries and goes straight to the failure analyzer.
    """

    def __call__(self, state: CheckoutState) -> dict:
        repo_url = state.get("repo_url", "")
        print(f"  [checkout] prepare_checkout → repo_url='{repo_url}'")

        # ── Validate repo_url ────────────────────────────────────────────
        if not repo_url:
            return self._fail("No repo_url provided.")

        # ── Validate GITHUB_TOKEN for HTTPS URLs ─────────────────────────
        token = os.environ.get("GITHUB_TOKEN", "")
        if repo_url.startswith("https://") and not token:
            return self._fail(
                "GITHUB_TOKEN environment variable is not set or is empty. "
                "PAT-based authentication is required for HTTPS git operations. "
                "Please set GITHUB_TOKEN to a valid Personal Access Token and restart."
            )

        # ── Build auth URL ───────────────────────────────────────────────
        if token and repo_url.startswith("https://"):
            auth_url = repo_url.replace("https://", f"https://{token}@", 1)
        else:
            auth_url = repo_url

        # ── Resolve target directory ─────────────────────────────────────
        directory = state.get("directory", "")
        if not directory:
            directory = os.path.join(WORKSPACE_DIR, repo_name_from_url(repo_url))

        print(f"  [checkout] prepare_checkout ✅ directory='{directory}', token={'set' if token else 'MISSING'}")
        return {
            "auth_url": auth_url,
            "directory": directory,
            "messages": [AIMessage(content="✅ Checkout preparation complete.")],
        }

    # ── helper ───────────────────────────────────────────────────────────
    @staticmethod
    def _fail(error_msg: str) -> dict:
        print(f"  [checkout] prepare_checkout ❌ {error_msg}")
        return {
            "auth_url": "",
            "checkout_result": "",
            "last_error": error_msg,
            "succeeded": False,
            "retry_count": MAX_RETRIES,     # skip retries → failure_analyzer
            "messages": [AIMessage(content=f"❌ {error_msg}")],
        }

