"""
Failure Analyzer Node - reusable across sub-graphs.
Receives error context, uses LLM to analyze the failure, and suggests next steps.
"""
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage


FAILURE_ANALYSIS_PROMPT = (
    "You are a failure analysis assistant. A sub-graph operation has failed after exhausting all retries.\n\n"
    "Your job:\n"
    "1. Analyze the error message and traceback to identify the root cause.\n"
    "2. Classify the failure: network issue, auth issue, path issue, permission issue, git issue, or other.\n"
    "3. Suggest concrete, actionable steps the user can take to fix it.\n"
    "4. If the error is transient (network timeout, rate limit), say so.\n"
    "5. Keep your response concise and helpful.\n\n"
    "Format your response as:\n"
    "**Root Cause:** ...\n"
    "**Category:** ...\n"
    "**Suggested Fix:**\n"
    "- step 1\n"
    "- step 2\n"
)


class FailureAnalyzerNode:
    """Analyzes errors using LLM and returns actionable suggestions to the user.
    Reusable across any sub-graph. Reads 'last_error' from state.
    """

    def __init__(self, llm):
        self.llm = llm

    def __call__(self, state: dict) -> dict:
        last_error = state.get("last_error", "Unknown error")
        retry_count = state.get("retry_count", 0)

        # Gather context from the operation
        context_parts = [f"**Error after {retry_count} attempt(s):**\n```\n{last_error}\n```"]

        # Add any relevant state info
        if state.get("repo_url"):
            context_parts.append(f"**Repo URL:** {state['repo_url']}")
        if state.get("directory"):
            context_parts.append(f"**Target directory:** {state.get('directory', '')}")
        if state.get("branch"):
            context_parts.append(f"**Branch:** {state.get('branch', '')}")
        context = "\n".join(context_parts)
        print(f"  [failure_analyzer] analyzing error after {retry_count} attempt(s)...")

        response = self.llm.invoke([
            SystemMessage(content=FAILURE_ANALYSIS_PROMPT),
            HumanMessage(content=f"Analyze this failure:\n\n{context}"),
        ])
        analysis = response.content
        return {
            "messages": [AIMessage(content=(
                f"🔍 **Operation failed after {retry_count} attempt(s).** "
                f"Here is the analysis:\n\n{analysis}"
            ))],
        }
