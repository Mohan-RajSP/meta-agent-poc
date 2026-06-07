"""
Build Context node — assembles PR context via PRContextBuilder.

Responsibilities:
    1. Use PRContextBuilder to diff, stage, and gather validation rules
    2. Store assembled context in state for generate_pr_draft
    3. Store diff_output separately for grading context

Mirrors the doc_updater's BuildContextNode pattern.
"""

from langchain_core.messages import AIMessage

from subgraphs.pr_creator.config import PRState
from subgraphs.pr_creator.context_builder import PRContextBuilder
from utils import log_step

_TAG = "pr_creator"


class BuildContextNode:
    """Builds PR context by diffing, staging, and assembling all context sources.

    Deterministic node — no LLM involved.
    Uses PRContextBuilder (fluent builder) to assemble context for the LLM.
    """

    def __call__(self, state: PRState) -> dict:
        directory = state["directory"]

        builder = PRContextBuilder(directory=directory)
        builder.add_pr_context()
        context = builder.build()

        if not context:
            log_step(tag=_TAG, message="build_context ⚠️ no context could be gathered")
            return {
                "context": "",
                "diff_output": "",
                "messages": [AIMessage(content="⚠️ No changes detected to create a PR.")],
            }

        log_step(tag=_TAG, message=f"build_context ✅ {len(context)} chars", icon="✅")

        return {
            "context": context,
            "diff_output": context,
            "messages": [AIMessage(content=context)],
        }
