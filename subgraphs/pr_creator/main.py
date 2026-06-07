"""
PR Creator sub-graph — main entry point.
─────────────────────────────────────────
Graph assembly, edge routing, compilation, and public build function.

Graph flow (autonomous):
    START → prepare_workflow_params → build_context → generate_pr_draft → grade_draft ─┐
                                                           ↑                            │
                                                           └── (avg < 3.0, iter < 3) ──┘
                                                           │
                                                           ↓ (avg ≥ 3.0 OR iter = 3)
                                                       execute_pr → save_checkpoint → END

Graph flow (non-autonomous — AUTONOMOUS=false):
    ... same as above until grade passes, then:
        → approval (interrupt) → (approved) → execute_pr → save_checkpoint → END
                               → (rejected) → END
"""

from langgraph.graph import END, START, StateGraph

from constants import AUTONOMOUS
from subgraphs.pr_creator.config import MAX_GRADE_ITERATIONS, PRState
from subgraphs.pr_creator.pr_models import PRDraft, PRGrade
from subgraphs.pr_creator.nodes import (
    PrepareWorkflowParametersNode,
    BuildContextNode,
    GeneratePRDraftNode,
    GradeDraftNode,
    ExecutePRNode,
    SaveCheckpointNode,
    ApprovalNode,
)
from utils import log_step

_TAG = "pr_creator"

# ── Target after grading — depends on AUTONOMOUS mode ─────────────────────────
_POST_GRADE_TARGET = "execute_pr" if AUTONOMOUS else "approval"


# ── Edge routing helpers ──────────────────────────────────────────────────────
def grade_route(state: PRState) -> str:
    """After grading: loop back to regenerate or proceed to execute (or approval)."""
    grade_data = state.get("current_grade")
    iteration = state.get("grade_iteration", 0)

    if grade_data:
        grade = PRGrade(**grade_data)
        avg = grade.average_score
        log_step(tag=_TAG, message=f"Grade iteration {iteration}/{MAX_GRADE_ITERATIONS} — avg score: {avg:.1f}/5.0", icon="📊")
        if grade.passes:
            log_step(tag=_TAG, message=f"Draft approved (score {avg:.1f} ≥ 3.0)", icon="✅")
            return _POST_GRADE_TARGET
        if iteration >= MAX_GRADE_ITERATIONS:
            log_step(tag=_TAG, message=f"Max iterations reached ({MAX_GRADE_ITERATIONS}). Proceeding with best effort.", icon="⚠️")
            return _POST_GRADE_TARGET
        log_step(tag=_TAG, message=f"Draft needs improvement (score {avg:.1f} < 3.0). Regenerating...", icon="🔄")
        return "generate_pr_draft"

    # No grade yet — shouldn't happen, but fall through
    return _POST_GRADE_TARGET


def approval_route(state: PRState) -> str:
    """After user approval: execute PR or halt."""
    if state.get("approval_status") == "approved":
        log_step(tag=_TAG, message="route: approval → execute_pr", icon="✅")
        return "execute_pr"
    log_step(tag=_TAG, message="route: approval → END (rejected)", icon="❌")
    return END


# ── Build the sub-graph ──────────────────────────────────────────────────────
def build_pr_subgraph(llm, store=None, checkpointer=None):
    """Build and return the compiled PR-creator sub-graph with generate→grade loop.

    Args:
        llm:          The base LLM (will be bound with structured output as needed).
        store:        Optional CheckpointStore instance. If None, SaveCheckpointNode creates one.
        checkpointer: Optional LangGraph checkpointer (required for interrupt-based approval).

    Returns:
        A compiled LangGraph that accepts PRState.
    """
    # Bind LLM variants
    draft_llm = llm.with_structured_output(PRDraft)
    grade_llm = llm.with_structured_output(PRGrade)

    # Create node instances
    prepare_workflow_params_node = PrepareWorkflowParametersNode()
    build_context_node = BuildContextNode()
    generate_pr_draft_node = GeneratePRDraftNode(draft_llm)
    grade_draft_node = GradeDraftNode(grade_llm)
    execute_pr_node = ExecutePRNode()
    save_checkpoint_node = SaveCheckpointNode(store=store)

    # Assemble the graph
    graph = StateGraph(PRState)

    # Nodes
    graph.add_node("prepare_workflow_params", prepare_workflow_params_node)
    graph.add_node("build_context", build_context_node)
    graph.add_node("generate_pr_draft", generate_pr_draft_node)
    graph.add_node("grade_draft", grade_draft_node)
    graph.add_node("execute_pr", execute_pr_node)
    graph.add_node("save_checkpoint", save_checkpoint_node)

    # Conditionally add approval node (non-autonomous mode)
    if not AUTONOMOUS:
        log_step(tag=_TAG, message="Non-autonomous mode: approval node enabled", icon="⏸️")
        graph.add_node("approval", ApprovalNode())

    # Edges — linear until grade loop
    graph.add_edge(START, "prepare_workflow_params")
    graph.add_edge("prepare_workflow_params", "build_context")
    graph.add_edge("build_context", "generate_pr_draft")
    graph.add_edge("generate_pr_draft", "grade_draft")
    graph.add_conditional_edges("grade_draft", grade_route)

    if not AUTONOMOUS:
        graph.add_conditional_edges("approval", approval_route)

    graph.add_edge("execute_pr", "save_checkpoint")
    graph.add_edge("save_checkpoint", END)

    return graph.compile(checkpointer=checkpointer)
