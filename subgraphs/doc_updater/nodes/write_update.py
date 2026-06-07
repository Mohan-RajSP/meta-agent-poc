"""
Write Update node — writes the approved agents.md draft to disk.

Runs after grading is approved (or max iterations reached).
Single responsibility: persist the LLM-generated content to the file system.
"""

import os

from langchain_core.messages import AIMessage

from utils import log_step

_TAG = "doc_updater"


class WriteUpdateNode:
    """Writes the approved agents.md draft content to disk."""

    def __call__(self, state: dict) -> dict:
        """Write the approved draft to agents.md on disk.

        Args:
            state: Graph state with 'directory' and 'current_draft'.

        Returns:
            State update dict with success/failure message.
        """
        directory = state.get("directory", "")
        draft_data = state.get("current_draft") or {}
        updated_content = draft_data.get("updated_content", "")

        if not updated_content:
            log_step(tag=_TAG, message="write_update ⚠️ no draft content to write")
            return {
                "messages": [AIMessage(content="⚠️ No draft content to write — skipping file update.")],
            }

        if not directory:
            log_step(tag=_TAG, message="write_update ⚠️ missing directory")
            return {
                "messages": [AIMessage(content="⚠️ Missing directory — cannot write agents.md.")],
            }

        agents_path = os.path.join(directory, "agents.md")
        try:
            with open(agents_path, "w", encoding="utf-8") as f:
                f.write(updated_content)
            log_step(tag=_TAG, message=f"write_update ✅ wrote agents.md to {agents_path}")
        except OSError as e:
            log_step(tag=_TAG, message=f"write_update ❌ failed to write agents.md: {e}")
            return {
                "messages": [AIMessage(content=f"❌ Failed to write agents.md: {e}")],
            }

        return {
            "messages": [AIMessage(content=f"✅ agents.md written to disk ({agents_path}).")],
        }

