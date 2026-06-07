"""
Generate Update node — uses LLM to produce updated agents.md content.

Responsibilities:
    1. Read context (includes current agents.md + commit delta) from state
    2. Build a prompt with the context
    3. Invoke the LLM with structured output (DocUpdateDraft)
    4. If structured output fails (e.g. LLM omits a field), fall back to a
       plain-text LLM call for content + separate summary extraction
    5. Return the draft for grading

Note: agents.md reading and creation is handled upstream by BuildContextNode
and ContextBuilder. This node only consumes the assembled context from state.

Fallback strategy:
    Claude via Vertex AI uses tool calling for structured output. When the
    `updated_content` field requires generating large content (especially from
    scratch), the LLM sometimes emits only the shorter `change_summary` field
    and omits `updated_content`, causing Pydantic validation to fail. The
    fallback path bypasses tool calling entirely: a plain-text LLM call
    generates the content, then a second structured call extracts the summary.
"""

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.prompts import PromptTemplate
from pydantic import BaseModel, Field

from subgraphs.doc_updater.doc_models import DocUpdateDraft, GenerateUpdateResult
from utils import log_step

_TAG = "doc_updater"

# ── Prompt templates ───────────────────────────────────────────────────────────

_SYSTEM_PROMPT = (
    "You are a technical documentation specialist. Your job is to update an agents.md file "
    "based on recent code changes in a repository.\n\n"
    "Rules:\n"
    "- The current agents.md content is included in the context below.\n"
    "- If the current agents.md has content, preserve its structure and formatting.\n"
    "- Only modify sections that are directly affected by the new commits.\n"
    "- Add new sections if the commits introduce entirely new components/agents.\n"
    "- Remove or update sections if the commits delete or refactor components.\n"
    "- If the current agents.md is empty or has no meaningful content, create the FULL "
    "documentation from scratch based on the code changes and repository structure.\n"
    "- Be precise — reference actual file names, function names, and module paths.\n"
    "- Do NOT invent information that isn't supported by the commit log.\n"
    "- Return the COMPLETE updated file content, not just the diff.\n"
)

_USER_PROMPT = PromptTemplate(
    input_variables=["context", "grade_feedback"],
    template=(
        "## Repository context\n"
        "{context}\n\n"
        "{grade_feedback}"
        "Generate the COMPLETE updated agents.md file content based on the changes above.\n"
        "If the current agents.md is empty or has no content, "
        "generate comprehensive documentation from scratch based on the code changes.\n"
        "If it has existing content, preserve the structure and only modify what the commits affect.\n\n"
        "Return ONLY the markdown content for agents.md — no wrapping, no explanation."
    ),
)


_GRADE_FEEDBACK_TEMPLATE = PromptTemplate(
    input_variables=["iteration", "score", "feedback"],
    template=(
        "## Previous grade feedback (iteration {iteration})\n"
        "Score: {score}/5.0\n"
        "Feedback: {feedback}\n"
        "IMPROVE the update based on this feedback.\n\n"
    ),
)

# ── Lightweight model for summary extraction (fallback path) ───────────────────

class _ChangeSummary(BaseModel):
    """Extract a concise summary of what changed."""
    change_summary: str = Field(
        ...,
        description=(
            "A concise summary of what was changed in agents.md and why. "
            "Reference specific commits or file changes that motivated each update."
        ),
    )


class GenerateUpdateNode:
    """Generates an updated agents.md draft using the LLM.

    Primary path: structured output via tool calling (DocUpdateDraft).
    Fallback path: plain-text content generation + separate summary extraction.

    The fallback exists because Claude via Vertex AI sometimes omits the large
    `updated_content` field from tool call parameters while returning only the
    shorter `change_summary`.
    """

    def __init__(self, llm):
        """Initialize with an LLM that supports structured output.

        Args:
            llm: Base LLM instance. Will be bound to DocUpdateDraft structured output.
        """
        self._structured_llm = llm.with_structured_output(DocUpdateDraft)
        self._raw_llm = llm                                    # plain-text fallback
        self._summary_llm = llm.with_structured_output(_ChangeSummary)  # summary extraction

    def __call__(self, state: dict) -> dict:
        """Execute the node: build prompt from context → invoke LLM → return draft.

        Tries structured output first. On failure, falls back to plain-text
        content generation + separate summary extraction.

        Args:
            state: Graph state with 'context' (includes agents.md + commit delta).

        Returns:
            State update dict via GenerateUpdateResult.to_dict().
        """
        context = state.get("context", "")

        log_step(tag=_TAG, message="generate_update → building prompt from context")

        # 1. Build prompt (context already includes current agents.md)
        messages = self._build_prompt(
            context=context,
            previous_grade=state.get("current_grade"),
            iteration=state.get("grade_iteration", 0),
        )

        # 2. Try structured output first
        log_step(tag=_TAG, message="generate_update → invoking LLM (structured output)")
        try:
            draft: DocUpdateDraft = self._structured_llm.invoke(messages)
        except Exception as e:
            log_step(tag=_TAG, message=f"generate_update ⚠️ structured output failed: {e}")
            log_step(tag=_TAG, message="generate_update → falling back to plain-text generation")
            return self._fallback_generate(messages)

        return self._emit_success(draft)

    # ── Fallback path ──────────────────────────────────────────────────

    def _fallback_generate(self, messages: list) -> dict:
        """Generate content via plain-text LLM call, then extract summary separately.

        This bypasses tool calling entirely, avoiding the field-omission issue.

        Args:
            messages: The already-built prompt messages.

        Returns:
            State update dict via GenerateUpdateResult.to_dict().
        """
        # Step 1: Plain-text call for full content
        try:
            response = self._raw_llm.invoke(messages)
            content = response.content.strip()
        except Exception as e:
            log_step(tag=_TAG, message=f"generate_update ❌ fallback content generation failed: {e}")
            return GenerateUpdateResult.error(message=f"LLM invocation failed: {e}").to_dict()

        if not content:
            log_step(tag=_TAG, message="generate_update ❌ fallback returned empty content")
            return GenerateUpdateResult.error(message="LLM returned empty content").to_dict()

        # Step 2: Extract summary via lightweight structured call
        change_summary = self._extract_summary(content)

        draft = DocUpdateDraft(updated_content=content, change_summary=change_summary)
        log_step(tag=_TAG, message="generate_update ✅ fallback succeeded")
        return self._emit_success(draft)

    def _extract_summary(self, content: str) -> str:
        """Extract a change summary from the generated content.

        Uses a lightweight structured output call. Falls back to a generic
        summary if the call fails.

        Args:
            content: The generated agents.md content.

        Returns:
            A concise change summary string.
        """
        try:
            result: _ChangeSummary = self._summary_llm.invoke([
                SystemMessage(content="Summarize what changed in this agents.md update in 1-2 sentences."),
                HumanMessage(content=content),
            ])
            return result.change_summary
        except Exception as e:
            log_step(tag=_TAG, message=f"generate_update ⚠️ summary extraction failed: {e}, using default")
            return "Documentation updated based on recent commits (summary auto-generated)."

    # ── Shared helpers ─────────────────────────────────────────────────

    @staticmethod
    def _emit_success(draft: DocUpdateDraft) -> dict:
        """Log and return a successful draft.

        Args:
            draft: The validated DocUpdateDraft.

        Returns:
            State update dict via GenerateUpdateResult.to_dict().
        """
        log_step(tag=_TAG, message=f"generate_update ✅ summary: {draft.change_summary[:80]}...")

        # Display the LLM-generated content
        log_step(tag=_TAG, message="=" * 80)
        log_step(tag=_TAG, message="📝 LLM-GENERATED AGENTS.MD UPDATE")
        log_step(tag=_TAG, message=f"   Change summary: {draft.change_summary}")
        log_step(tag=_TAG, message="-" * 80)
        print(draft.updated_content)
        log_step(tag=_TAG, message="=" * 80)

        return GenerateUpdateResult.success(draft=draft).to_dict()


    @staticmethod
    def _build_prompt(
        context: str,
        previous_grade: dict | None = None,
        iteration: int = 0,
    ) -> list:
        """Build the LLM message list for generating the update.

        The context string already contains the current agents.md content
        (added by ContextBuilder.add_current_agents_md) plus commit messages,
        diff stats, and code diffs.

        Args:
            context:         Assembled context from ContextBuilder (agents.md + commits + diffs).
            previous_grade:  Serialized grade dict from a previous iteration, if any.
            iteration:       Current grade iteration (0 = first attempt).

        Returns:
            List of langchain messages [SystemMessage, HumanMessage].
        """
        grade_feedback = ""
        if previous_grade and iteration > 0:
            grade_feedback = _GRADE_FEEDBACK_TEMPLATE.format(
                iteration=iteration,
                score=previous_grade.get("average_score", "N/A"),
                feedback=previous_grade.get("overall_feedback", "N/A"),
            )

        user_content = (
            _USER_PROMPT
            .partial(grade_feedback=grade_feedback)
            .format(context=context)
        )

        return [
            SystemMessage(content=_SYSTEM_PROMPT),
            HumanMessage(content=user_content),
        ]

