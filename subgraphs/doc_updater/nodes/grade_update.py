"""
Grade Update node — evaluates the generated agents.md draft using LLM with structured output.

Responsibilities:
    1. Read the current draft and original content from state
    2. Build a grading prompt with the draft, original, and context
    3. Invoke the LLM with structured output (DocUpdateGrade)
    4. Return the grade for routing (approve or re-generate)
"""

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.prompts import PromptTemplate

from subgraphs.doc_updater.doc_models import (
    DocUpdateGrade,
    GradeUpdateResult,
)
from utils import log_step

_TAG = "doc_updater"

# ── Prompt templates ───────────────────────────────────────────────────────────

_SYSTEM_PROMPT = (
    "You are a strict technical documentation reviewer. Your job is to grade "
    "an update to an agents.md file based on the repository changes that motivated it.\n\n"
    "Grade on 4 criteria (1-5 each):\n"
    "1. **Accuracy** — Does the update reflect actual code changes? No hallucinations.\n"
    "2. **Completeness** — Are all relevant changes covered? Nothing important missed.\n"
    "3. **Clarity** — Is the documentation clear, well-structured, readable?\n"
    "4. **Preservation** — Is unaffected content left intact? No unnecessary rewrites.\n\n"
    "Be strict. Only score 5 if truly excellent. Provide actionable feedback for any score < 4.\n"
)

_USER_PROMPT = PromptTemplate(
    input_variables=["original_content", "updated_content", "change_summary", "context"],
    template=(
        "## Original agents.md\n"
        "```\n{original_content}\n```\n\n"
        "## Updated agents.md (draft to grade)\n"
        "```\n{updated_content}\n```\n\n"
        "## Change summary provided by the generator\n"
        "{change_summary}\n\n"
        "## Repository changes that motivated this update\n"
        "{context}\n\n"
        "Grade the update on accuracy, completeness, clarity, and preservation. "
        "Provide specific, actionable feedback for each criterion."
    ),
)


class GradeUpdateNode:
    """Grades the generated agents.md draft using LLM with structured output.

    Compares the draft against the original content and the repository changes,
    then scores it on 4 criteria. Returns approval status based on average score
    and iteration count.
    """

    def __init__(self, llm):
        """Initialize with an LLM that supports structured output.

        Args:
            llm: Base LLM instance. Will be bound to DocUpdateGrade structured output.
        """
        self._llm = llm.with_structured_output(DocUpdateGrade)

    def __call__(self, state: dict) -> dict:
        """Execute the node: build prompt → invoke LLM → return grade.

        Args:
            state: Graph state with 'current_draft', 'current_content', 'context'.

        Returns:
            State update dict via GradeUpdateResult.to_dict().
        """
        draft_data = state.get("current_draft") or {}
        iteration = state.get("grade_iteration", 0)

        # Guard: no draft to grade
        if not draft_data:
            log_step(tag=_TAG, message="grade_update ⚠️ no draft to grade")
            return GradeUpdateResult.no_draft(iteration=iteration).to_dict()

        original_content = state.get("current_content", "")
        context = state.get("context", "")

        # Build prompt
        messages = self._build_prompt(
            original_content=original_content,
            updated_content=draft_data.get("updated_content", ""),
            change_summary=draft_data.get("change_summary", ""),
            context=context,
        )

        # Invoke LLM
        log_step(tag=_TAG, message=f"grade_update → invoking LLM (iteration {iteration + 1})")
        try:
            grade: DocUpdateGrade = self._llm.invoke(messages)
        except Exception as e:
            log_step(tag=_TAG, message=f"grade_update ❌ LLM failed: {e}")
            return GradeUpdateResult.error(message=str(e), iteration=iteration).to_dict()

        avg = grade.average_score
        log_step(
            tag=_TAG,
            message=(
                f"grade_update → accuracy={grade.accuracy.score} "
                f"completeness={grade.completeness.score} "
                f"clarity={grade.clarity.score} "
                f"preservation={grade.preservation.score} "
                f"avg={avg:.1f}"
            ),
        )

        return GradeUpdateResult.success(grade=grade, iteration=iteration).to_dict()

    # ── Private helpers ────────────────────────────────────────────────

    @staticmethod
    def _build_prompt(
        original_content: str,
        updated_content: str,
        change_summary: str,
        context: str,
    ) -> list:
        """Build the LLM message list for grading the update.

        Args:
            original_content: The original agents.md content (before update).
            updated_content:  The draft updated content to grade.
            change_summary:   The generator's summary of what it changed.
            context:          Assembled context from ContextBuilder.

        Returns:
            List of langchain messages [SystemMessage, HumanMessage].
        """
        user_content = _USER_PROMPT.format(
            original_content=original_content,
            updated_content=updated_content,
            change_summary=change_summary,
            context=context,
        )

        return [
            SystemMessage(content=_SYSTEM_PROMPT),
            HumanMessage(content=user_content),
        ]

