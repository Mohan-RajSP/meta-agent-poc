"""
PR Context Builder — assembles LLM context from git diff, staging, and validation rules.

Fluent builder pattern matching doc_updater's ContextBuilder.
Each .add_*() method appends a labeled section. .build() returns the final string.

Usage:
    context = (
        PRContextBuilder(directory=dir)
        .add_diff()
        .add_staged_files()
        .add_validation_rules()
        .build()
    )

    # Convenience shortcut:
    context = PRContextBuilder(directory=dir).add_pr_context().build()

Future sources:
    .add_jira_context(jira_client)
    .add_linked_prs(gh_client)
"""

from subgraphs.pr_creator.config import PROMPTS_CONTENT, git_diff, stage_files
from subgraphs.pr_creator.pr_models import PRGrade
from utils import log_step

_TAG = "pr_creator"


class PRContextBuilder:
    """Builds a structured context string for PR draft generation.

    Each source is added as a labeled section. Sources that fail or return
    empty data are silently skipped — the builder never raises.
    """

    def __init__(self, directory: str):
        """Initialize the builder with the repo directory.

        Args:
            directory: Absolute path to the checked-out git repository.
        """
        self._directory = directory
        self._sections: list[str] = []

    # ── Git sources ───────────────────────────────────────────────────

    def add_diff(self) -> "PRContextBuilder":
        """Add git diff output (staged, unstaged, untracked, full diff)."""
        output = self._invoke_tool_safe(git_diff, label="git_diff")
        if output:
            self._add_section(title="Git Diff", content=output)
        return self

    def add_staged_files(self) -> "PRContextBuilder":
        """Stage filtered files and add the staging summary."""
        output = self._invoke_tool_safe(stage_files, label="stage_files")
        if output:
            self._add_section(title="Staged Files", content=output)
        return self

    # ── Static sources ────────────────────────────────────────────────

    def add_validation_rules(self) -> "PRContextBuilder":
        """Add PR validation rules from pr_prompts.md."""
        if PROMPTS_CONTENT:
            self._add_section(title="Validation Rules", content=PROMPTS_CONTENT)
        return self

    def add_grade_feedback(self, grade_data: dict, iteration: int) -> "PRContextBuilder":
        """Add previous grade feedback for re-generation iterations.

        Args:
            grade_data: Serialized PRGrade dict from state.
            iteration:  Current grade iteration number.
        """
        grade = PRGrade(**grade_data)
        feedback = (
            f"Average score: {grade.average_score:.1f}/5.0\n"
            f"Clarity: {grade.clarity.score}/5 — {grade.clarity.feedback}\n"
            f"Completeness: {grade.completeness.score}/5 — {grade.completeness.feedback}\n"
            f"Branch name: {grade.branch_name_quality.score}/5 — {grade.branch_name_quality.feedback}\n"
            f"Commit message: {grade.commit_message_quality.score}/5 — {grade.commit_message_quality.feedback}\n"
            f"PR body structure: {grade.pr_body_structure.score}/5 — {grade.pr_body_structure.feedback}\n"
            f"Overall: {grade.overall_feedback}\n"
            f"\nIMPROVE the draft based on this feedback. Address every low-scoring criterion."
        )
        self._add_section(title=f"Previous Grade (iteration {iteration})", content=feedback)
        return self

    # ── Convenience recipes ───────────────────────────────────────────

    def add_pr_context(self) -> "PRContextBuilder":
        """Add all standard PR sources: diff + staged files + validation rules."""
        return self.add_diff().add_staged_files().add_validation_rules()

    # ── Future sources (stubs) ────────────────────────────────────────

    # def add_jira_context(self, jira_client) -> "PRContextBuilder":
    #     """Fetch Jira stories linked to the changes."""
    #     ...
    #     return self

    # def add_linked_prs(self, gh_client) -> "PRContextBuilder":
    #     """Fetch related PR descriptions for additional context."""
    #     ...
    #     return self

    # ── Build ─────────────────────────────────────────────────────────

    def build(self) -> str:
        """Assemble all sections into a single formatted context string.

        Returns:
            Formatted context with labeled sections, or empty string if no data.
        """
        if not self._sections:
            return ""

        context = "\n\n".join(self._sections)

        log_step(tag=_TAG, message="=" * 60)
        log_step(tag=_TAG, message="📋 PR CONTEXT PREPARED", icon="📋")
        log_step(tag=_TAG, message=f"   Sections: {len(self._sections)} | Total chars: {len(context)}")
        log_step(tag=_TAG, message="=" * 60)

        return context

    # ── Private helpers ───────────────────────────────────────────────

    def _add_section(self, title: str, content: str) -> None:
        """Append a labeled section to the context."""
        self._sections.append(f"### {title}\n```\n{content}\n```")

    def _invoke_tool_safe(self, tool_fn, label: str) -> str:
        """Invoke a LangChain tool, returning output or empty string on failure.

        Args:
            tool_fn: The @tool function to invoke.
            label:   Human-readable label for logging.

        Returns:
            Tool output string, or empty string on error.
        """
        try:
            result = tool_fn.invoke({"directory": self._directory})
            log_step(tag=_TAG, message=f"context_builder.{label} ✅ ({len(result)} chars)")
            return result
        except Exception as e:
            log_step(tag=_TAG, message=f"context_builder.{label} ⚠️ skipped: {e}")
            return ""

