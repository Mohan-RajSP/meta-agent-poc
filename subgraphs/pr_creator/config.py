"""
PR Creator — Shared configuration and state.
"""

from pathlib import Path
from typing import Annotated, Optional

from langgraph.graph.message import add_messages
from typing_extensions import TypedDict

# Re-export git tools so existing imports still work
from mcp_tools.git_tools import (  # noqa: F401
    GIT_TOOLS as PR_TOOLS,
    PR_INCLUDE_PATTERNS,
    PR_EXCLUDE_PATTERNS,
    create_branch,
    create_pr,
    git_diff,
    stage_files,
    run_git,
    filter_files,
)


# ── Load prompts from markdown file ───────────────────────────────────────────
_PROMPTS_FILE = Path(__file__).parent / "pr_prompts.md"
PROMPTS_CONTENT = _PROMPTS_FILE.read_text(encoding="utf-8") if _PROMPTS_FILE.exists() else ""

MAX_GRADE_ITERATIONS = 3


# ── Sub-graph state ───────────────────────────────────────────────────────────
class PRState(TypedDict):
    messages: Annotated[list, add_messages]
    directory: str                          # repo directory path from main graph
    repo_name: str                          # repository name (checkpoint key)
    last_commit_from_store: str             # previous checkpoint commit
    latest_commit_from_repo: str            # current HEAD commit to checkpoint after PR
    context: str                            # assembled context from BuildContextNode
    diff_output: str                        # captured diff for grading context
    pr_url: str                             # PR URL returned by GitHub after creation
    current_draft: Optional[dict]           # serialized PRDraft
    current_grade: Optional[dict]           # serialized PRGrade
    grade_iteration: int                    # current grading iteration (0-based)
    draft_approved: bool                    # True when quality passes or max iterations hit
    approval_status: str                    # "approved", "rejected", or "" (pending / autonomous)
    succeeded: bool                         # overall success flag

