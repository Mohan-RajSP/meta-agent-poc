"""
Models for Doc Updater sub-graph.
──────────────────────────────────
- BuildContextResult:   structured response from the build_context node
- DocUpdateDraft:       LLM structured output for agents.md update
- DocUpdateGrade:       LLM structured output for grading the update
- GenerateUpdateResult: structured response from the generate_update node
- GradeUpdateResult:    structured response from the grade_update node
"""

from dataclasses import dataclass, field

from langchain_core.messages import AIMessage
from pydantic import BaseModel, Field


@dataclass
class BuildContextResult:
    """Structured result returned by BuildContextNode.

    Encapsulates all state updates from the build_context step,
    with static factory methods for each outcome.
    """

    last_commit_from_store: str = ""
    latest_commit_from_repo: str = ""
    context: str = ""
    current_content: str = ""
    skip: bool = True
    last_error: str = ""
    messages: list = field(default_factory=list)

    def to_dict(self) -> dict:
        """Convert to a dict suitable for LangGraph state update.

        Only includes non-empty fields to avoid overwriting state with blanks.
        """
        result: dict = {
            "skip": self.skip,
            "messages": self.messages,
        }
        if self.last_commit_from_store is not None:
            result["last_commit_from_store"] = self.last_commit_from_store
        if self.latest_commit_from_repo:
            result["latest_commit_from_repo"] = self.latest_commit_from_repo
        if self.context:
            result["context"] = self.context
        if self.current_content is not None:
            result["current_content"] = self.current_content
        if self.last_error:
            result["last_error"] = self.last_error
        return result

    # ── Factory methods ────────────────────────────────────────────────

    @staticmethod
    def error(message: str) -> "BuildContextResult":
        """Build a result for a git/system error."""
        return BuildContextResult(
            last_error=message,
            skip=True,
            messages=[AIMessage(content=f"❌ {message}")],
        )

    @staticmethod
    def first_run(repo_name: str, latest_commit_from_repo: str) -> "BuildContextResult":
        """Build a result for the first run (no previous checkpoint)."""
        return BuildContextResult(
            last_commit_from_store="",
            latest_commit_from_repo=latest_commit_from_repo,
            skip=True,
            messages=[AIMessage(content=(
                f"📋 First run for '{repo_name}'. "
                f"Checkpointing HEAD ({latest_commit_from_repo[:8]}). No analysis needed."
            ))],
        )

    @staticmethod
    def no_changes(repo_name: str, commit: str) -> "BuildContextResult":
        """Build a result when there are no new commits."""
        return BuildContextResult(
            last_commit_from_store=commit,
            latest_commit_from_repo=commit,
            skip=True,
            messages=[AIMessage(content=(
                f"✅ No new commits in '{repo_name}' since last run ({commit[:8]})."
            ))],
        )

    @staticmethod
    def success(
        repo_name: str,
        last_commit_from_store: str,
        latest_commit_from_repo: str,
        context: str,
        current_content: str,
        commit_count: int,
    ) -> "BuildContextResult":
        """Build a result for a successful context build."""
        return BuildContextResult(
            last_commit_from_store=last_commit_from_store,
            latest_commit_from_repo=latest_commit_from_repo,
            context=context,
            current_content=current_content,
            skip=False,
            messages=[AIMessage(content=(
                f"📋 Built context from {commit_count} new commit(s) in '{repo_name}' "
                f"({last_commit_from_store[:8]}..{latest_commit_from_repo[:8]}). Ready for analysis."
            ))],
        )


# ── LLM structured output ─────────────────────────────────────────────────────

class DocUpdateDraft(BaseModel):
    """Structured output from the LLM for agents.md update.

    The LLM returns this when asked to update agents.md based on commit changes.
    """

    updated_content: str = Field(
        ...,
        description=(
            "REQUIRED. The full updated content of agents.md. "
            "If the current agents.md has content, preserve its structure and only modify "
            "sections affected by the new commits. "
            "If the current agents.md is empty or missing, generate the COMPLETE documentation "
            "from scratch based on the code changes. "
            "This field must ALWAYS be provided with the full file content — never omit it."
        ),
    )
    change_summary: str = Field(
        ...,
        description=(
            "A concise summary of what was changed in agents.md and why. "
            "Reference specific commits or file changes that motivated each update."
        ),
    )


# ── Generate Update result ─────────────────────────────────────────────────────

@dataclass
class GenerateUpdateResult:
    """Structured result returned by GenerateUpdateNode.

    Encapsulates the draft content, summary, and state updates.
    """

    current_draft: dict = field(default_factory=dict)
    last_error: str = ""
    messages: list = field(default_factory=list)

    def to_dict(self) -> dict:
        """Convert to a dict suitable for LangGraph state update."""
        result: dict = {"messages": self.messages}
        if self.current_draft:
            result["current_draft"] = self.current_draft
        if self.last_error:
            result["last_error"] = self.last_error
        return result

    # ── Factory methods ────────────────────────────────────────────────

    @staticmethod
    def error(message: str) -> "GenerateUpdateResult":
        """Build a result for an error (file read failure, LLM failure, etc.)."""
        return GenerateUpdateResult(
            last_error=message,
            messages=[AIMessage(content=f"❌ {message}")],
        )

    @staticmethod
    def success(
        draft: "DocUpdateDraft",
    ) -> "GenerateUpdateResult":
        """Build a result for a successful update generation.

        Args:
            draft: The LLM-generated DocUpdateDraft.
        """
        return GenerateUpdateResult(
            current_draft=draft.model_dump(),
            messages=[AIMessage(content=(
                f"📝 **Update draft generated.**\n\n"
                f"**Change summary:** {draft.change_summary}"
            ))],
        )


# ── Grade models ───────────────────────────────────────────────────────────────

class CriterionScore(BaseModel):
    """Score for a single grading criterion."""

    score: int = Field(..., ge=1, le=5, description="Score from 1 (poor) to 5 (excellent).")
    feedback: str = Field(
        ...,
        description="Specific, actionable feedback. Required if score < 4.",
    )


class DocUpdateGrade(BaseModel):
    """Structured grading result from the grade_update node.

    The LLM evaluates the agents.md update draft on 4 criteria and provides
    an overall assessment.
    """

    accuracy: CriterionScore = Field(
        ...,
        description=(
            "Does the update accurately reflect the code changes? "
            "No hallucinated info, no missing changes."
        ),
    )
    completeness: CriterionScore = Field(
        ...,
        description=(
            "Are ALL relevant changes from the commits reflected in the update? "
            "No important additions/deletions missed."
        ),
    )
    clarity: CriterionScore = Field(
        ...,
        description=(
            "Is the updated documentation clear, well-structured, and easy to understand? "
            "Good formatting, logical flow."
        ),
    )
    preservation: CriterionScore = Field(
        ...,
        description=(
            "Does the update preserve the existing structure and content that was NOT "
            "affected by the commits? No unnecessary removals or rewrites."
        ),
    )
    overall_feedback: str = Field(
        ...,
        description=(
            "Overall summary of the update quality. What needs improvement, "
            "or confirmation that the draft is good."
        ),
    )

    @property
    def average_score(self) -> float:
        """Average score across all criteria."""
        scores = [
            self.accuracy.score,
            self.completeness.score,
            self.clarity.score,
            self.preservation.score,
        ]
        return sum(scores) / len(scores)

    @property
    def passes(self) -> bool:
        """Quality passes if average score >= 3.5."""
        return self.average_score >= 3.5


# ── Grade Update result ────────────────────────────────────────────────────────


@dataclass
class GradeUpdateResult:
    """Structured result returned by GradeUpdateNode.

    Encapsulates the grade, iteration tracking, and approval status.
    """

    current_grade: dict = field(default_factory=dict)
    grade_iteration: int = 0
    draft_approved: bool = False
    last_error: str = ""
    messages: list = field(default_factory=list)

    def to_dict(self) -> dict:
        """Convert to a dict suitable for LangGraph state update."""
        result: dict = {
            "grade_iteration": self.grade_iteration,
            "draft_approved": self.draft_approved,
            "messages": self.messages,
        }
        if self.current_grade:
            result["current_grade"] = self.current_grade
        if self.last_error:
            result["last_error"] = self.last_error
        return result

    # ── Factory methods ────────────────────────────────────────────────

    @staticmethod
    def error(message: str, iteration: int) -> "GradeUpdateResult":
        """Build a result for a grading error."""
        return GradeUpdateResult(
            grade_iteration=iteration + 1,
            draft_approved=False,
            last_error=message,
            messages=[AIMessage(content=f"❌ Grading failed: {message}")],
        )

    @staticmethod
    def no_draft(iteration: int) -> "GradeUpdateResult":
        """Build a result when there is no draft to grade."""
        return GradeUpdateResult(
            grade_iteration=iteration + 1,
            draft_approved=False,
            messages=[AIMessage(content="❌ No draft to grade.")],
        )

    @staticmethod
    def success(grade: "DocUpdateGrade", iteration: int) -> "GradeUpdateResult":
        """Build a result for a successful grading.

        The grader only reports the score and whether it passes.
        The routing function (grade_route) decides whether to retry or accept.

        Args:
            grade:     The LLM-generated DocUpdateGrade.
            iteration: Current grade iteration (before incrementing).
        """
        avg = grade.average_score
        next_iteration = iteration + 1
        status = "PASSED ✅" if grade.passes else "NEEDS IMPROVEMENT ⚠️"

        return GradeUpdateResult(
            current_grade=grade.model_dump(),
            grade_iteration=next_iteration,
            draft_approved=grade.passes,
            messages=[AIMessage(content=(
                f"📊 **Grade (iteration {next_iteration}):** avg={avg:.1f}/5.0 — {status}\n"
                f"- Accuracy: {grade.accuracy.score}/5 — {grade.accuracy.feedback}\n"
                f"- Completeness: {grade.completeness.score}/5 — {grade.completeness.feedback}\n"
                f"- Clarity: {grade.clarity.score}/5 — {grade.clarity.feedback}\n"
                f"- Preservation: {grade.preservation.score}/5 — {grade.preservation.feedback}\n"
                f"**Overall:** {grade.overall_feedback}"
            ))],
        )
