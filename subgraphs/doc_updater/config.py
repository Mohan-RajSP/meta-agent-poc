"""
Doc Updater sub-graph configuration.
─────────────────────────────────────
- DocUpdaterState: TypedDict for the sub-graph state
- MAX_GRADE_ITERATIONS: maximum generate→grade loops before accepting
"""

# ── Constants ──────────────────────────────────────────────────────────────────
MAX_GRADE_ITERATIONS = 2

from typing import Annotated, Optional

from langgraph.graph.message import add_messages
from typing_extensions import TypedDict


class DocUpdaterState(TypedDict):
    """State for the doc_updater sub-graph.

    Fields:
        messages:                  Conversation history (append-only via add_messages reducer).
        repo_name:                 Repository name (e.g. "my-service").
        directory:                 Absolute path to the checked-out repo on disk.
        last_commit_from_store:  Last-processed commit (from checkpoint KV store).
        latest_commit_from_repo:   Current HEAD commit.
        context:                   Assembled context string from ContextBuilder.
        current_content:           Current agents.md content (before update).
        current_draft:             DocUpdateDraft as dict (LLM-generated update).
        current_grade:             DocUpdateGrade as dict (LLM-generated grade).
        grade_iteration:           Number of grade iterations completed.
        draft_approved:            Whether the draft passed grading.
        skip:                      True if there are no new commits — short-circuit to END.
        last_error:                Last error message (if any).
        succeeded:                 Overall success flag.
    """

    messages: Annotated[list, add_messages]
    repo_name: str
    directory: str
    last_commit_from_store: str
    latest_commit_from_repo: str
    context: str
    current_content: str
    current_draft: Optional[dict]
    current_grade: Optional[dict]
    grade_iteration: int
    draft_approved: bool
    skip: bool
    last_error: str
    succeeded: bool

