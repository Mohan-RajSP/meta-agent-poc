"""
Main graph — utility functions.
Plan formatting, system prompt building via langchain PromptTemplate, logging helpers.
"""
import re

from langchain_core.messages import HumanMessage, ToolMessage
from langchain_core.prompts import PromptTemplate

from constants import GITHUB_ORG, GROUND_PLAN_TEMPLATE, STATUS_ICONS, SYSTEM_PROMPT_TEMPLATE_STR


# ── Logging helpers ────────────────────────────────────────────────────────────
def log_step(tag: str, message: str, icon: str = "") -> None:
    """Print a prefixed log line. Consistent format across all nodes/subgraphs.

    Args:
        tag:     Short context label, e.g. "checkout", "pr", "plan".
        message: The log message body.
        icon:    Optional emoji prefix (e.g. "✅", "❌").
    """
    prefix = f"  [{tag}]"
    print(f"{prefix} {icon} {message}" if icon else f"{prefix} {message}")


def log_tool_call(tool_call: dict) -> None:
    """Log an LLM-issued tool call in a standard format.

    Args:
        tool_call: A dict with 'name' and 'args' keys (from response.tool_calls).
    """
    print(f"  📞 Tool call: {tool_call['name']}({tool_call['args']})")


def log_tool_calls(response) -> None:
    """Log all tool calls from an LLM response, if any.

    Args:
        response: The LLM response object (AIMessage with optional tool_calls).
    """
    if hasattr(response, "tool_calls") and response.tool_calls:
        for tc in response.tool_calls:
            log_tool_call(tool_call=tc)


# ── Plan helpers ───────────────────────────────────────────────────────────────
_ERROR_KEYWORDS = ("error", "failed", "failure")


def update_plan_from_tool_result(plan: list[dict], messages: list) -> list[dict] | None:
    """Parse the most recent ToolMessage and update the matching plan step.

    Walks backward through messages to find the latest ToolMessage, maps its
    tool name to the corresponding plan step (via the 'tool' field), and marks
    that step 'done' or 'failed' based on the response content.

    Args:
        plan:     Current plan (list of step dicts with 'tool', 'status', 'detail').
        messages: Conversation messages (searches for the most recent ToolMessage).

    Returns:
        Updated plan list if a matching step was found, otherwise None.
    """
    # Build tool-name → plan-index map
    tool_step_map = {
        s["tool"]: i for i, s in enumerate(plan) if s.get("tool")
    }
    # Find the most recent ToolMessage
    for msg in reversed(messages):
        if isinstance(msg, ToolMessage):
            idx = tool_step_map.get(msg.name)
            if idx is not None:
                updated = [s.copy() for s in plan]
                content = msg.content or ""
                is_error = any(w in content.lower() for w in _ERROR_KEYWORDS)
                updated[idx]["status"] = "failed" if is_error else "done"
                updated[idx]["detail"] = content
                status = "❌ failed" if is_error else "✅ done"
                log_step(tag="plan", message=f"Step {idx + 1} → {status}")
                print(format_plan(plan=updated))
                return updated
            break  # only check the most recent ToolMessage
    return None


def detect_ground_command(messages: list) -> list[dict] | None:
    """Check if the latest HumanMessage is a 'Ground <repo>' command.

    Scans backward for the most recent HumanMessage. If it matches
    'Ground <repo_name>', returns an initialized plan with step 1
    set to 'in_progress'. Otherwise returns None.

    Args:
        messages: Conversation message list.

    Returns:
        Initialized plan list, or None if not a Ground command.
    """
    for msg in reversed(messages):
        if isinstance(msg, HumanMessage):
            match = re.match(r"ground\s+(\S+)", msg.content, re.IGNORECASE)
            if match:
                plan = [s.copy() for s in GROUND_PLAN_TEMPLATE]
                plan[0]["status"] = "in_progress"
                log_step(tag="plan", message=f"Grounding plan initialized for '{match.group(1)}'")
                print(format_plan(plan=plan))
                return plan
            break  # only check the most recent HumanMessage
    return None


# ── System prompt via langchain PromptTemplate ─────────────────────────────────
# Two runtime variables: {github_org} and {plan_context}.
# GITHUB_ORG is read at call time (after load_dotenv), not at import time.
_SYSTEM_PROMPT = PromptTemplate(
    input_variables=["github_org", "plan_context"],
    template=SYSTEM_PROMPT_TEMPLATE_STR,
)


def format_plan(plan: list[dict]) -> str:
    """Render the plan as a human-readable status string.

    Example output:
        📋 **Current Plan:**
          1. ✅ Checkout repository — Cloned at commit abc123
          2. ⏳ Fetch commit delta
          3. ⬚ Generate agents.md update — Not yet implemented
    """
    lines = ["📋 **Current Plan:**"]
    for s in plan:
        icon = STATUS_ICONS.get(s["status"], "⬚")
        line = f"  {s['step']}. {icon} {s['name']}"
        if s["detail"]:
            line += f" — {s['detail']}"
        lines.append(line)
    return "\n".join(lines)


def build_system_prompt(plan: list | None = None) -> str:
    """Build the full system prompt using langchain PromptTemplate.

    Passes GITHUB_ORG at runtime (after load_dotenv has been called).
    When a plan is active, appends the formatted plan and execution instructions
    into the {plan_context} slot. Otherwise, leaves it empty.
    """
    if plan:
        plan_context = "\n" + format_plan(plan=plan) + (
            "\n\nExecute the next 'in_progress' step. "
            "After it completes, report the full plan status.\n"
        )
    else:
        plan_context = ""
    return _SYSTEM_PROMPT.format(github_org=GITHUB_ORG, plan_context=plan_context)

