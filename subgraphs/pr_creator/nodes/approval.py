"""Approval node — pauses the PR workflow for human approval via LangGraph interrupt."""

from langchain_core.messages import AIMessage
from langgraph.types import interrupt

from subgraphs.pr_creator.config import PRState
from utils import log_step

_TAG = "pr_creator"


class ApprovalNode:
    """Interrupts execution so the user can approve or reject the PR draft.

    Uses LangGraph's ``interrupt()`` to pause the graph and return control
    to the caller.  The caller is expected to display the draft summary,
    collect a yes/no answer from the user, and resume with
    ``Command(resume=answer)``.

    The user must type **yes** or **no** (case-insensitive).  No LLM call
    is needed — simple string matching suffices.
    """

    def __call__(self, state: PRState) -> dict:
        draft = state.get("current_draft", {})

        # Build a human-readable summary of the draft
        summary_lines = []
        if draft:
            summary_lines.append(f"Branch : {draft.get('branch_name', 'N/A')}")
            summary_lines.append(f"Commit : {draft.get('commit_message', 'N/A')}")
            summary_lines.append(f"Title  : {draft.get('pr_title', 'N/A')}")
            summary_lines.append(f"Body   :\n{draft.get('pr_body', 'N/A')}")
        summary = "\n".join(summary_lines)

        log_step(tag=_TAG, message="Waiting for user approval...", icon="⏸️")

        # ── Interrupt — control returns to the caller ─────────────────────
        answer = interrupt({
            "message": "PR draft ready for review. Type 'yes' to approve or 'no' to reject.",
            "draft_summary": summary,
        })

        # ── Resume — answer was provided via Command(resume=...) ──────────
        approved = str(answer).strip().lower() in ("yes", "y")

        if approved:
            log_step(tag=_TAG, message="User approved the PR.", icon="✅")
            return {"approval_status": "approved"}

        log_step(tag=_TAG, message="User rejected the PR.", icon="❌")
        return {
            "approval_status": "rejected",
            "messages": [AIMessage(content="❌ PR rejected by user. Workflow halted.")],
        }

