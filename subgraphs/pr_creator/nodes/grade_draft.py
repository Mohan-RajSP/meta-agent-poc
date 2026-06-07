"""Grade draft node - evaluates PR draft quality using structured PRGrade output."""
from langchain_core.messages import AIMessage, HumanMessage
from subgraphs.pr_creator.config import PROMPTS_CONTENT, PRState
from subgraphs.pr_creator.pr_models import CriterionScore, PRDraft, PRGrade
from utils import log_step

_TAG = "pr_creator"


class GradeDraftNode:
    """Grades a PR draft on 5 criteria and returns structured feedback."""

    def __init__(self, grade_llm):
        self.grade_llm = grade_llm

    def __call__(self, state: PRState) -> dict:
        draft_data = state.get("current_draft", {})
        iteration = state.get("grade_iteration", 0)

        if not draft_data:
            _no_draft = CriterionScore(score=1, feedback="No draft to grade")
            return {
                "current_grade": PRGrade(
                    clarity=_no_draft,
                    completeness=_no_draft,
                    branch_name_quality=_no_draft,
                    commit_message_quality=_no_draft,
                    pr_body_structure=_no_draft,
                    overall_feedback="No draft was generated.",
                ).model_dump(),
                "grade_iteration": iteration + 1,
                "draft_approved": False,
            }

        draft = PRDraft(**draft_data)

        # Extract diff context from messages
        diff_context = "\n".join(
            m.content for m in state["messages"]
            if isinstance(m.content, str) and ("===" in m.content or "diff" in m.content.lower())
        )

        prompt = (
            f"Grade this PR draft based on the validation rules.\n\n"
            f"--- VALIDATION RULES ---\n{PROMPTS_CONTENT}\n\n"
            f"--- GIT DIFF CONTEXT ---\n{diff_context[:3000]}\n\n"
            f"--- PR DRAFT TO GRADE ---\n"
            f"Branch name: {draft.branch_name}\n"
            f"Commit message: {draft.commit_message}\n"
            f"PR title: {draft.pr_title}\n"
            f"PR body:\n{draft.pr_body}\n\n"
            f"Score each criterion 1-5 and provide specific feedback for improvement."
        )

        grade: PRGrade = self.grade_llm.invoke([HumanMessage(content=prompt)])
        avg = grade.average_score
        passes = grade.passes

        log_step(tag=_TAG, message=(
            f"Grade: clarity={grade.clarity.score} completeness={grade.completeness.score} "
            f"branch={grade.branch_name_quality.score} commit={grade.commit_message_quality.score} "
            f"body={grade.pr_body_structure.score} -> avg={avg:.1f}"
        ), icon="📊")

        return {
            "current_grade": grade.model_dump(),
            "grade_iteration": iteration + 1,
            "draft_approved": passes,
            "messages": [AIMessage(content=(
                f"**Grade (iteration {iteration + 1}):** avg={avg:.1f}/5.0 - "
                f"{'PASSED' if passes else 'NEEDS IMPROVEMENT'}\n"
                f"{grade.overall_feedback}"
            ))],
        }
