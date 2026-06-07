"""
Context Builder — assembles LLM context from multiple data sources.

Fluent builder pattern. Each .add_*() method fetches/formats one data source
and appends it as a labeled section. .build() returns the final context string.

Usage:
    context = (
        ContextBuilder(directory=dir, last_commit_from_store=sha1,
                       latest_commit_from_repo=sha2, current_content=content)
        .add_git_context()
        .build()
    )

Future sources (add methods as needed):
    .add_jira_context(jira_client)
    .add_pr_context(gh_client)
    .add_design_docs(wiki_client)
"""

from mcp_tools.git_tools import run_git
from utils import log_step

_TAG = "doc_updater"

# Files to exclude from all git queries (pathspec format)
_EXCLUDE_PATHS = [":!agents.md"]


class ContextBuilder:
    """Builds a structured context string from multiple data sources.

    Each source is added as a labeled section. Sources that fail or return
    empty data are silently skipped — the builder never raises.
    """

    def __init__(
        self,
        directory: str,
        last_commit_from_store: str,
        latest_commit_from_repo: str,
        current_content: str = "",
    ):
        """Initialize the builder with repo coordinates and file content.

        Args:
            directory:                Absolute path to the checked-out repo.
            last_commit_from_store:   Last-processed commit (from checkpoint KV store).
            latest_commit_from_repo:  Current HEAD commit (from repo).
            current_content:          Current agents.md content (read by the caller).
        """
        self._directory = directory
        self._last_commit_from_store = last_commit_from_store
        self._latest_commit_from_repo = latest_commit_from_repo
        self._current_content = current_content
        self._sections: list[str] = []
        self._commit_count: int = 0

    @property
    def commit_count(self) -> int:
        """Number of commits found in the delta (set after add_commit_messages)."""
        return self._commit_count

    @property
    def current_content(self) -> str:
        """The agents.md content passed in at construction time."""
        return self._current_content

    @property
    def range_spec(self) -> str:
        """Git range spec for the delta."""
        return f"{self._last_commit_from_store}..{self._latest_commit_from_repo}"

    # ── Content sources ───────────────────────────────────────────────

    def add_current_agents_md(self) -> "ContextBuilder":
        """Add the current agents.md content as a context section.

        Uses the content passed via the constructor — no file I/O.
        """
        if self._current_content is not None:
            self._add_section(title="Current agents.md", content=self._current_content)
            log_step(tag=_TAG, message=f"context_builder.agents_md ✅ ({len(self._current_content)} chars)")
        else:
            log_step(tag=_TAG, message="context_builder.agents_md ⚠️ no content provided")
        return self

    # ── Git sources ────────────────────────────────────────────────────

    def add_commit_messages(self) -> "ContextBuilder":
        """Add commit messages (one-line format) for the delta.

        Runs: git log --oneline <from>..<to> -- . ':!agents.md'
        """
        data = self._run_git_safe(
            args=["log", "--oneline", self.range_spec, "--"] + ["."] + _EXCLUDE_PATHS,
            label="commit_messages",
        )
        if data:
            self._commit_count = len(data.strip().splitlines())
            self._add_section(
                title=f"Commit messages ({self._commit_count} commits)",
                content=data,
            )
        return self

    def add_diff_stat(self) -> "ContextBuilder":
        """Add file-level change summary for the delta.

        Runs: git diff --stat <from>..<to> -- . ':!agents.md'
        """
        data = self._run_git_safe(
            args=["diff", "--stat", self.range_spec, "--"] + ["."] + _EXCLUDE_PATHS,
            label="diff_stat",
        )
        if data:
            self._add_section(title="Files changed (summary)", content=data)
        return self

    def add_code_diff(self) -> "ContextBuilder":
        """Add the actual code diff for the delta.

        Runs: git diff <from>..<to> -- . ':!agents.md'
        """
        data = self._run_git_safe(
            args=["diff", self.range_spec, "--"] + ["."] + _EXCLUDE_PATHS,
            label="code_diff",
        )
        if data:
            self._add_section(title="Code changes (diff)", content=data)
        return self

    # ── Convenience recipes ──────────────────────────────────────────

    def add_git_context(self) -> "ContextBuilder":
        """Add all standard git sources: commit messages + diff stat + code diff."""
        return self.add_commit_messages().add_diff_stat().add_code_diff()

    # ── Future sources (stubs) ─────────────────────────────────────────

    # def add_jira_context(self, jira_client) -> "ContextBuilder":
    #     """Fetch Jira stories linked to commits and add as context."""
    #     ...
    #     return self

    # def add_pr_context(self, gh_client) -> "ContextBuilder":
    #     """Fetch PR descriptions that originated these commits."""
    #     ...
    #     return self

    # ── Build ──────────────────────────────────────────────────────────

    def build(self) -> str:
        """Assemble all sections into a single formatted context string.

        Returns:
            Formatted context with labeled sections, or empty string if no data.
        """
        if not self._sections:
            return ""
        context = "\n\n".join(self._sections)

        # Display the assembled context being sent to the LLM
        log_step(tag=_TAG, message="=" * 80)
        log_step(tag=_TAG, message="📋 CONTEXT PREPARED FOR LLM")
        log_step(tag=_TAG, message=f"   Range: {self.range_spec}")
        log_step(tag=_TAG, message=f"   Sections: {len(self._sections)} | Total chars: {len(context)}")
        log_step(tag=_TAG, message="-" * 80)
        print(context)
        log_step(tag=_TAG, message="=" * 80)

        return context

    # ── Private helpers ────────────────────────────────────────────────

    def _add_section(self, title: str, content: str) -> None:
        """Append a labeled section to the context.

        Args:
            title:   Section heading (e.g. "Commit messages").
            content: Raw content for this section.
        """
        self._sections.append(f"### {title}\n```\n{content}\n```")

    def _run_git_safe(self, args: list[str], label: str) -> str:
        """Run a git command, returning output or empty string on failure.

        Logs warnings on failure but never raises — the builder is fault-tolerant.

        Args:
            args:  Git command arguments.
            label: Human-readable label for logging.

        Returns:
            Command stdout, or empty string on error.
        """
        try:
            result = run_git(args=args, cwd=self._directory)
            log_step(tag=_TAG, message=f"context_builder.{label} ✅ ({len(result)} chars)")
            return result
        except Exception as e:
            log_step(tag=_TAG, message=f"context_builder.{label} ⚠️ skipped: {e}")
            return ""


