"""
Pydantic models for PR Creator sub-graph.
──────────────────────────────────────────
- PRDraft: structured output from the draft generator
- PRGrade: structured output from the grader
"""

from pydantic import BaseModel, Field


class PRDraft(BaseModel):
    """Structured PR draft produced by the generator node."""

    branch_name: str = Field(
        ...,
        description="Branch name following 'feature/kebab-case' convention, 2-4 words, max 50 chars.",
        examples=["feature/add-user-auth", "feature/fix-login-redirect"],
    )
    commit_message: str = Field(
        ...,
        description="Imperative-mood commit message, max 72 chars first line.",
        examples=["Add user authentication middleware"],
    )
    pr_title: str = Field(
        ...,
        description="Clear, concise PR title in imperative mood, max 80 chars.",
        examples=["Add user authentication with JWT tokens"],
    )
    pr_body: str = Field(
        ...,
        description=(
            "PR body following the template: "
            "## Summary, ## Changes, ## Type of Change, ## Testing, ## Breaking Changes."
        ),
    )


class CriterionScore(BaseModel):
    """Score for a single grading criterion."""

    score: int = Field(..., ge=1, le=5, description="Score from 1 (poor) to 5 (excellent).")
    feedback: str = Field(
        ...,
        description="Specific, actionable feedback. Required if score < 4.",
    )


class PRGrade(BaseModel):
    """Structured grading result from the evaluator node."""

    clarity: CriterionScore = Field(
        ...,
        description="Is the PR title and description immediately understandable?",
    )
    completeness: CriterionScore = Field(
        ...,
        description="Does the PR body mention ALL modified/added/deleted files?",
    )
    branch_name_quality: CriterionScore = Field(
        ...,
        description="Does the branch name follow conventions (feature/kebab-case, 2-4 words)?",
    )
    commit_message_quality: CriterionScore = Field(
        ...,
        description="Is the commit message imperative mood, specific, ≤72 chars?",
    )
    pr_body_structure: CriterionScore = Field(
        ...,
        description="Does the PR body follow the template sections?",
    )
    overall_feedback: str = Field(
        ...,
        description="Overall summary of what needs to be improved, or confirmation that the draft is good.",
    )

    @property
    def average_score(self) -> float:
        scores = [
            self.clarity.score,
            self.completeness.score,
            self.branch_name_quality.score,
            self.commit_message_quality.score,
            self.pr_body_structure.score,
        ]
        return sum(scores) / len(scores)

    @property
    def passes(self) -> bool:
        """Quality passes if average score >= 3.0."""
        return self.average_score >= 3.0

