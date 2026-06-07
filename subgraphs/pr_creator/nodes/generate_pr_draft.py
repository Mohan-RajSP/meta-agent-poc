"""Generate PR draft node — produces structured PRDraft using LLM.

Reads pre-assembled context from state (built by BuildContextNode).
On re-generation, appends grade feedback via PRContextBuilder.
"""

from langchain_core.messages import AIMessage, HumanMessage

from subgraphs.pr_creator.config import PRState
from subgraphs.pr_creator.context_builder import PRContextBuilder
from subgraphs.pr_creator.pr_models import PRDraft
from utils import log_step

_TAG = "pr_creator"


class GeneratePRDraftNode:
    """Generates a structured PR draft, incorporating previous grade feedback on re-generation."""

    def __init__(self, draft_llm):
        self.draft_llm = draft_llm

    def __call__(self, state: PRState) -> dict:
        directory = state["directory"]
        iteration = state.get("grade_iteration", 0)
        context = state.get("context", "")
        previous_grade = state.get("current_grade")

        # On re-generation, append grade feedback to existing context
        if previous_grade and iteration > 0:
            builder = PRContextBuilder(directory=directory)
            builder.add_grade_feedback(grade_data=previous_grade, iteration=iteration)
            context += "\n\n" + builder.build()

        prompt = f"Generate a high-quality PR draft for the changes in: {directory}\n\n{context}"

        draft: PRDraft = self.draft_llm.invoke([HumanMessage(content=prompt)])
        log_step(tag=_TAG, message=f"Draft (iteration {iteration + 1}): branch={draft.branch_name}, title={draft.pr_title}", icon="📝")

        return {
            "current_draft": draft.model_dump(),
            "messages": [AIMessage(content=(
                f"**PR Draft (iteration {iteration + 1}):**\n"
                f"- Branch: `{draft.branch_name}`\n"
                f"- Commit: {draft.commit_message}\n"
                f"- Title: {draft.pr_title}\n"
                f"- Body:\n{draft.pr_body}"
            ))],
        }
