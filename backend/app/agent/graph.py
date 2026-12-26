"""The research graph:

plan -> approve (waits for the user) -> research (parallel) -> check gaps -> write
     -> verify -> conflicts -> finish
"""

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.agent.nodes import Deps, Nodes
from app.agent.schemas import State


def build_graph(deps: Deps, checkpointer: BaseCheckpointSaver) -> CompiledStateGraph:
    nodes = Nodes(deps)
    graph = StateGraph(State)
    graph.add_node("plan", nodes.plan)
    graph.add_node("approve", nodes.wait_for_approval)
    graph.add_node("research", nodes.research)
    graph.add_node("check_gaps", nodes.check_gaps, destinations=("research", "write"))
    graph.add_node("write", nodes.write)
    graph.add_node("verify", nodes.verify)
    graph.add_node("conflicts", nodes.find_conflicts)
    graph.add_node("finish", nodes.finish)

    graph.add_edge(START, "plan")
    graph.add_edge("plan", "approve")
    graph.add_conditional_edges("approve", nodes.start_research, ["research"])
    graph.add_edge("research", "check_gaps")
    graph.add_edge("write", "verify")
    graph.add_edge("verify", "conflicts")
    graph.add_edge("conflicts", "finish")
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer)
