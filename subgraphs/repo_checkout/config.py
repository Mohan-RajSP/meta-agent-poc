"""
Repo Checkout — Shared configuration and state.
"""

from typing import Annotated

from langgraph.graph.message import add_messages
from typing_extensions import TypedDict

from mcp_tools.git_tools import CHECKOUT_TOOLS, WORKSPACE_DIR  # noqa: F401

MAX_RETRIES = 2


class CheckoutState(TypedDict):
    messages: Annotated[list, add_messages]
    repo_url: str           # git remote URL (as provided by the user)
    auth_url: str            # repo_url with PAT embedded (built by prepare_checkout)
    directory: str           # target directory (resolved by prepare_checkout)
    branch: str              # branch to checkout (empty = remote default)
    checkout_result: str     # result message from the checkout operation
    retry_count: int         # current retry attempt (0-based)
    last_error: str          # last error message (empty = no error)
    succeeded: bool          # True if checkout succeeded
