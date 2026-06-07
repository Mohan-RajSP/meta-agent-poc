"""
Doc Updater sub-graph — builds context from commit delta, generates and grades agents.md updates.

Graph flow:
    START → build_context → (route: context_route)
                              |→ skip=True  → END  (no delta / first run / error)
                              |→ skip=False → generate_update → grade_update → (route: grade_route)
                                                   ↑                             |
                                                   └── (not approved, retries)  ─┘
                                                   |
                                                   ↓ (approved OR max iterations)
                                              write_update → END
"""

from langgraph.graph import END, START, StateGraph

from subgraphs.doc_updater.config import DocUpdaterState, MAX_GRADE_ITERATIONS
from subgraphs.doc_updater.nodes import BuildContextNode, GenerateUpdateNode, GradeUpdateNode, WriteUpdateNode
from utils import log_step

_TAG = "doc_updater"


# ── Routing functions ──────────────────────────────────────────────────────────

def context_route(state: DocUpdaterState) -> str:
    """Route after build_context: skip to END if no delta, else generate update.

    Args:
        state: Current graph state with 'skip' flag set by BuildContextNode.

    Returns:
        "end" if nothing to process, "generate_update" if there is a delta.
    """
    if state.get("skip", True):
        log_step(tag=_TAG, message="route: build_context → END (no delta)")
        return "end"
    log_step(tag=_TAG, message="route: build_context → generate_update")
    return "generate_update"


def grade_route(state: DocUpdaterState) -> str:
    """Route after grade_update: accept, re-generate, or force-accept on max iterations.

    Decision logic (owned by the router, not the grader):
        1. draft_approved=True  → END (quality passed)
        2. iterations >= MAX    → END (force-accept, best effort)
        3. otherwise            → generate_update (retry)

    Args:
        state: Current graph state with 'draft_approved' and 'grade_iteration'.

    Returns:
        "generate_update" to retry, or "end" if approved/exhausted.
    """
    if state.get("draft_approved", False):
        log_step(tag=_TAG, message="route: grade_update → write_update (approved)")
        return "write_update"

    iteration = state.get("grade_iteration", 0)
    if iteration >= MAX_GRADE_ITERATIONS:
        log_step(tag=_TAG, message=f"route: grade_update → write_update (max iterations {iteration}/{MAX_GRADE_ITERATIONS})")
        return "write_update"

    log_step(tag=_TAG, message=f"route: grade_update → generate_update (retry {iteration}/{MAX_GRADE_ITERATIONS})")
    return "generate_update"


# ── Graph builder ──────────────────────────────────────────────────────────────

def build_doc_updater_subgraph(llm, store=None, checkpointer=None):
    """Build and return the compiled doc-updater sub-graph.

    Args:
        llm:   LLM instance for generate and grade nodes.
        store: Optional CheckpointStore instance. If None, BuildContextNode creates one.

    Returns:
        A compiled LangGraph that accepts DocUpdaterState.
        :param checkpointer:
    """
    graph = StateGraph(DocUpdaterState)

    # ── Nodes ──────────────────────────────────────────────────────────
    graph.add_node("build_context", BuildContextNode(store=store))
    graph.add_node("generate_update", GenerateUpdateNode(llm=llm))
    graph.add_node("grade_update", GradeUpdateNode(llm=llm))
    graph.add_node("write_update", WriteUpdateNode())

    # ── Edges ──────────────────────────────────────────────────────────
    graph.add_edge(START, "build_context")

    graph.add_conditional_edges("build_context", context_route, {
        "end": END,
        "generate_update": "generate_update",
    })

    graph.add_edge("generate_update", "grade_update")

    graph.add_conditional_edges("grade_update", grade_route, {
        "write_update": "write_update",
        "generate_update": "generate_update",
    })

    graph.add_edge("write_update", END)

    return graph.compile(checkpointer=checkpointer)

