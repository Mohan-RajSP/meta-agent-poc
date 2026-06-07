import asyncio
import os
import sys
from contextlib import asynccontextmanager, AsyncExitStack
from typing import Annotated

# ── Load environment variables FIRST — before any local imports that read os.environ ──
from dotenv import load_dotenv
load_dotenv()

import google.auth
from langchain_core.messages import SystemMessage
from langchain_google_vertexai.model_garden import ChatAnthropicVertex
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode
from langgraph.checkpoint.memory import MemorySaver
from typing_extensions import TypedDict

from constants import AUTONOMOUS
from mcp_tools import FILE_TOOLS
from subgraphs import build_pr_subgraph, build_checkout_subgraph, build_doc_updater_subgraph, CheckpointStore, make_subgraph_tools
from utils import build_system_prompt, log_tool_calls, \
    update_plan_from_tool_result, detect_ground_command


# ── Credentials ────────────────────────────────────────────────────────────────
GCP_PROJECT = os.environ["GCP_PROJECT"]
GCP_LOCATION = os.environ["GCP_LOCATION"]
CLAUDE_MODEL = os.environ["CLAUDE_MODEL"]

credentials, _ = google.auth.default(
    scopes=["https://www.googleapis.com/auth/cloud-platform"]
)
credentials = credentials.with_quota_project(GCP_PROJECT)

# ── LLM ────────────────────────────────────────────────────────────────────────
BASE_LLM = ChatAnthropicVertex(
    model_name=CLAUDE_MODEL,
    project=GCP_PROJECT,
    location=GCP_LOCATION,
    credentials=credentials,
)

# On Windows npx is a .cmd batch file — use full path to avoid PATH issues
NPX = r"C:\Program Files\nodejs\npx.cmd" if sys.platform == "win32" else "npx"

github_token = os.environ.get("GITHUB_TOKEN", "")

# Build env for MCP subprocess — ensure Node.js is on PATH
_mcp_env = {**os.environ, "GITHUB_PERSONAL_ACCESS_TOKEN": github_token}
if sys.platform == "win32":
    nodejs_dir = os.path.dirname(NPX)
    _mcp_env["PATH"] = nodejs_dir + ";" + _mcp_env.get("PATH", "")

mcp_client = MultiServerMCPClient({
    "github": {
        "command": NPX,
        "args": ["-y", "@modelcontextprotocol/server-github"],
        "env": _mcp_env,
        "transport": "stdio",
    }
}) if github_token else None

MCP_SERVERS = list(mcp_client.connections.keys()) if mcp_client else []



# ── Graph state ────────────────────────────────────────────────────────────────
class State(TypedDict):
    messages: Annotated[list, add_messages]
    plan: list          # list of plan step dicts — last-write-wins
    plan_halted: bool   # True if a plan step failed — prevents LLM from continuing


# ── Edge routing ───────────────────────────────────────────────────────────────
def route(state: State) -> str:
    """Simple router: tool calls → tool_node, otherwise → END."""
    last = state["messages"][-1]
    if hasattr(last, "tool_calls") and last.tool_calls:
        return "tool_node"
    return END


# ── Graph factory ──────────────────────────────────────────────────────────────
@asynccontextmanager
async def make_graph():
    async with AsyncExitStack() as stack:
        sessions = []
        for server in MCP_SERVERS:
            try:
                session = await stack.enter_async_context(mcp_client.session(server))
                sessions.append(session)
                print(f"✅ MCP session opened: {server}")
            except (Exception, BaseExceptionGroup) as e:
                print(f"⚠️  Skipping MCP server '{server}': {e}")

        mcp_tools = sum(await asyncio.gather(*map(load_mcp_tools, sessions)), []) if sessions else []
        if mcp_tools:
            print(f"✅ MCP tools loaded: {[t.name for t in mcp_tools]}")
        else:
            print("⚠️  No MCP tools loaded — running with file tools only.")

        # Build sub-graphs and wrap them as tools (shared checkpoint store)
        checkpoint_store = CheckpointStore()

        # Each sub-graph gets its own MemorySaver; PR sub-graph needs it for
        # interrupt-based approval when AUTONOMOUS=false.
        pr_checkpointer = MemorySaver()
        checkout_checkpointer = MemorySaver()
        doc_updater_checkpointer = MemorySaver()

        pr_subgraph = build_pr_subgraph(BASE_LLM, store=checkpoint_store, checkpointer=pr_checkpointer)
        checkout_subgraph = build_checkout_subgraph(BASE_LLM, checkpointer=checkout_checkpointer)
        doc_updater_subgraph = build_doc_updater_subgraph(llm=BASE_LLM, store=checkpoint_store, checkpointer=doc_updater_checkpointer)
        subgraph_tools = make_subgraph_tools(pr_subgraph, checkout_subgraph, doc_updater_subgraph)

        # All tools — file + MCP + sub-graph wrappers — unified
        all_tools = FILE_TOOLS + mcp_tools + subgraph_tools
        llm_with_tools = BASE_LLM.bind_tools(all_tools)

        for t in all_tools:
            print(f"  🔧 {t.name}: {getattr(t, 'description', '')[:80]}...")

        # ── Nodes ─────────────────────────────────────────────────────────
        def llm_node(state: State) -> dict:
            """Core LLM reasoning node.

            Builds a dynamic system prompt (injecting the current plan status
            when a grounding workflow is active), sends the full conversation
            to the LLM, and returns the response.  If the LLM decides to call
            tools, the response will contain tool_calls that the router sends
            to tool_node.

            On a 'Ground <repo>' message, auto-initializes the plan before
            the LLM sees it — so the first LLM turn already has plan context.

            If plan_halted is True (a step failed), returns a halt message
            without invoking the LLM — code-level guardrail.
            """
            # Hard stop if a plan step failed
            if state.get("plan_halted", False):
                from langchain_core.messages import AIMessage
                plan = state.get("plan", [])
                failed_steps = [s for s in plan if s.get("status") == "failed"]
                detail = failed_steps[0]["detail"] if failed_steps else "Unknown error"

                # Include failure analyzer output if available (last AIMessage from plan_update_node)
                analysis = ""
                for msg in reversed(state["messages"]):
                    if isinstance(msg, AIMessage) and "analysis" in msg.content.lower():
                        analysis = msg.content
                        break

                parts = [
                    "⛔ **Plan halted.** A step failed and the workflow has stopped.",
                    f"\n**Error:** {detail}",
                ]
                if analysis:
                    parts.append(f"\n{analysis}")
                parts.append("\nUse `Ground <repo>` to retry, or investigate the error above.")

                return {"messages": [AIMessage(content="\n".join(parts))]}

            plan = state.get("plan")

            # Auto-detect "Ground <repo>" and initialize plan if not already active
            if not plan:
                plan = detect_ground_command(messages=state["messages"])

            system_prompt = build_system_prompt(plan=plan)
            system_message = SystemMessage(content=system_prompt)

            response = llm_with_tools.invoke([system_message] + state["messages"])
            log_tool_calls(response=response)

            result = {"messages": [response]}
            if plan:
                result["plan"] = plan
            return result

        def plan_update_node(state: State) -> dict:
            """Plan tracking node — runs after every tool execution.

            Inspects the most recent ToolMessage, maps the tool name to its
            corresponding plan step (via the 'tool' field in GROUND_PLAN_TEMPLATE),
            and marks that step as 'done' or 'failed' based on the tool output.

            Sets plan_halted=True if a step fails, preventing the LLM from continuing.
            On failure, invokes FailureAnalyzerNode to analyze the error.
            """
            plan = state.get("plan")
            if not plan:
                return {}
            updated = update_plan_from_tool_result(plan=plan, messages=state["messages"])
            if not updated:
                return {}
            # Check if any step just failed → analyze and halt
            failed = [s for s in updated if s.get("status") == "failed"]
            if failed:
                from subgraphs.shared import FailureAnalyzerNode
                analyzer = FailureAnalyzerNode(BASE_LLM)
                analysis = analyzer({"last_error": failed[0].get("detail", ""), "retry_count": 1})
                return {
                    "plan": updated,
                    "plan_halted": True,
                    "messages": analysis.get("messages", []),
                }
            return {"plan": updated}

        tool_node = ToolNode(all_tools, handle_tool_errors=True)

        # ── Assemble graph — llm ⇄ tools with plan tracking ──────────
        graph = StateGraph(State)
        graph.add_node("llm_node", llm_node)
        graph.add_node("tool_node", tool_node)
        graph.add_node("plan_update_node", plan_update_node)

        graph.add_edge(START, "llm_node")
        graph.add_conditional_edges("llm_node", route)
        graph.add_edge("tool_node", "plan_update_node")
        graph.add_edge("plan_update_node", "llm_node")

        # Main graph checkpointer — enables thread_id-based state persistence
        main_checkpointer = MemorySaver()

        print(f"\n✅ {len(all_tools)} tools available (including sub-agents as tools)")
        print(f"   Autonomous mode: {'ON' if AUTONOMOUS else 'OFF (PR approval required)'}")
        yield graph.compile(checkpointer=main_checkpointer)


