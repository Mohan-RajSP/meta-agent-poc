"""
Repo Checkout sub-graph - with preparation, retry, pull, and failure analysis.
Graph flow:
    START -> prepare_checkout -> (route)
                                  |-> failed (missing token/url) -> failure_analyzer -> END
                                  |-> ok -> checkout_repo -> (route)
                                              |-> succeeded     -> pull_latest -> END
                                              |-> failed, retries left -> checkout_repo (loop)
                                              |-> failed, exhausted    -> failure_analyzer -> END
"""
from langgraph.graph import END, START, StateGraph
from subgraphs.repo_checkout.config import CheckoutState, MAX_RETRIES
from subgraphs.repo_checkout.nodes import PrepareCheckoutNode, CheckoutRepoNode, PullLatestNode, ResetRepoNode
from subgraphs.shared import FailureAnalyzerNode


def prepare_route(state: CheckoutState) -> str:
    """Route after preparation: proceed to checkout if auth_url is ready, otherwise fail."""
    if state.get("auth_url"):
        print("  [checkout] route: prepare_checkout → checkout_repo")
        return "checkout_repo"
    print("  [checkout] route: prepare_checkout → failure_analyzer")
    return "failure_analyzer"


def checkout_route(state: CheckoutState) -> str:
    """Route after checkout attempt: retry, succeed, or pull latest."""
    if state.get("succeeded"):
        print("  [checkout] route: checkout_repo → pull_latest")
        return "pull_latest"
    retry_count = state.get("retry_count", 0)
    if retry_count < MAX_RETRIES:
        print(f"  [checkout] route: checkout_repo → retry ({retry_count}/{MAX_RETRIES})")
        return "checkout_repo"
    print(f"  [checkout] route: checkout_repo → failure_analyzer (retries exhausted)")
    return "failure_analyzer"


def build_checkout_subgraph(llm=None, checkpointer=None):
    """Build and return the compiled repo-checkout sub-graph.
    Args:
        llm: Optional LLM for the failure analyzer. If None, failure analyzer is skipped.
    Returns:
        A compiled LangGraph that accepts CheckoutState.
        :param checkpointer:
    """
    graph = StateGraph(CheckoutState)
    graph.add_node("prepare_checkout", PrepareCheckoutNode())
    graph.add_node("reset_repo", ResetRepoNode())
    graph.add_node("checkout_repo", CheckoutRepoNode())
    graph.add_node("pull_latest", PullLatestNode())
    if llm:
        graph.add_node("failure_analyzer", FailureAnalyzerNode(llm))
        graph.add_edge("failure_analyzer", END)
    graph.add_edge(START, "prepare_checkout")
    graph.add_conditional_edges("prepare_checkout", prepare_route)
    graph.add_edge("reset_repo", "checkout_repo")
    graph.add_conditional_edges("checkout_repo", checkout_route)
    graph.add_edge("pull_latest", END)
    return graph.compile(checkpointer=checkpointer)
