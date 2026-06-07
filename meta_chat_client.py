"""
Meta Chat Client — interactive CLI for the LangGraph agent.

Starts an interactive chat session where you can:
  - Talk to the agent directly (file ops, GitHub, etc.)
  - Use 'Ground <repo>' to trigger the planned multi-step workflow.

Usage:
    python meta_chat_client.py

The graph factory and all infrastructure live in main.py — this file
is purely the interactive chat loop.
"""

import asyncio
import uuid

# ── Load environment variables FIRST — before any local imports that read os.environ ──
from dotenv import load_dotenv
load_dotenv()

from langchain_core.messages import HumanMessage

from mcp_tools import BASE_DIR


# ── Main loop ──────────────────────────────────────────────────────────────────
async def main():
    print("LangGraph Agent — File Tools + MCP + Sub-agents (Claude on Vertex AI)")
    print(f"Files will be created in: {BASE_DIR}\n")

    from main import make_graph

    async with make_graph() as graph:
        # Unique thread_id for this session — enables checkpointed state across turns
        thread_id = str(uuid.uuid4())
        config = {"configurable": {"thread_id": thread_id}}
        conversation_history: list = []
        current_plan: list = []
        print(f"Session thread: {thread_id}")
        print("Type 'exit' to quit.  Use 'Ground <repo>' to start grounding.\n")

        try:
            while True:
                user_input = input("You: ").strip()
                if user_input.lower() in ("exit", "quit"):
                    print("Goodbye!")
                    break
                if not user_input:
                    continue

                conversation_history.append(HumanMessage(content=user_input))
                result = await graph.ainvoke({
                    "messages": conversation_history,
                    "plan": current_plan,
                    "plan_halted": False,
                }, config)
                conversation_history = result["messages"]
                current_plan = result.get("plan", current_plan)
                print(f"Claude: {conversation_history[-1].content}\n")
        except KeyboardInterrupt:
            print("\nInterrupted. Goodbye!")
        except Exception as e:
            print(f"❌ Error: {e}")
            raise


if __name__ == "__main__":
    asyncio.run(main())


