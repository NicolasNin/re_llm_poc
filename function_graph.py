from dataclasses import dataclass, field
from prompts import build_user_prompt_from_librarian,is_external
from typing import Set, List, Dict, Optional
from pprint import pprint

@dataclass
class MethodSummary:
    id: tuple                 # canonical id (fqcn,name,args_count)
    fqcn: str
    line:int
    class_name: str
    method_name: str
    arg_count: int
    llm: dict                # raw llm JSON
    internal_callees: list[tuple]  # (fqcn,name,args_count)

@dataclass
class CallTreeNode:
    method_id: str
    is_router: bool
    children: List["CallTreeNode"] = field(default_factory=list)
    # optional extra: how LLM prioritized children, useful for debugging / visualization
    priorities: Dict[int, str] = field(default_factory=dict)  # callee_index -> "high"/"medium"/"low"


def build_summary_from_llm_result(method_id, librarian,llm_result):
        fqcn,method_name,args_count = method_id
        method_data = librarian.call_graph[fqcn][(method_name,args_count)]
        callees = method_data.get("resolved_calls",[])
        internal_calls  = [(callees[x][0],x[0],x[1]) for x in callees if not is_external(callees[x][0])]
        return MethodSummary(
        fqcn=fqcn,
        id=(fqcn,method_id[0],method_id[1]),
        line=method_data["line"],
        class_name=fqcn.split(".")[-1],
        method_name=method_id[0],
        arg_count=method_id[1],
        llm=llm_result,
        internal_callees=internal_calls,
       )

def print_summary(result):
    if "function_summary" in result:
        print(result["function_summary"])
    if "next_functions" in result:
        for nf in result["next_functions"]:
            if nf["priority"]=="high":
                pprint(nf)

def analyze_method(method_id, librarian, llm_client):
    print(f"Analyzing with llm  {method_id}")
    user_prompt = build_user_prompt_from_librarian(method_id, librarian)
    try:
        result = llm_client.query_openrouter(user_prompt)
        print(f"query successful")
        #print(user_prompt)
        #print_summary(result)
        return build_summary_from_llm_result(method_id, librarian,result)
    except Exception as E:
        print(E)
        #build a summary without the llm result, this will stop the search here.
        return build_summary_from_llm_result(method_id, librarian,{"error":str(E)})

def getIndicePrio(summary):
    llm = summary.llm
    prio = {}
    for nf in llm.get("next_functions", []):
        idx = nf.get("callee_index")
        priority = nf.get("priority")
        if idx is None or priority is None:
            continue
        prio[idx] = priority
    return prio


def build_call_tree(
    entry_id: str,
    librarian,
    llm_client,
    max_depth: int = 5,
) -> CallTreeNode:
    """
    Build a call tree starting from entry_id, following only 'high' priority next_functions.
    """

    summaries: Dict[str, any] = {}  # method_id -> summary
    visited: Set[str] = set()

    def dfs(method_id: str, depth: int) -> Optional[CallTreeNode]:
        if depth > max_depth:
            return None
        if method_id in visited:
            # we hit a cycle; represent as leaf to avoid infinite recursion
            return CallTreeNode(method_id=method_id, is_router=False, children=[])

        visited.add(method_id)

        # reuse or compute LLM summary
        if method_id in summaries:
            summary = summaries[method_id]
        else:
            summary = analyze_method(method_id, librarian, llm_client)
            summaries[method_id] = summary

        llm = summary.llm
        if "error" in llm:
            return CallTreeNode(method_id=method_id, is_router=False, children=[])
        is_router = bool(llm.get("is_router"))
        priorities = getIndicePrio(summary)
        next_functions = llm.get("next_functions")
        internal_callees = getattr(summary, "internal_callees", [])
        children_nodes: List[CallTreeNode] = []
        #we want to follow the order of nf

        for nf in next_functions:
            idx = nf.get("callee_index",0)
            callee_id = internal_callees[idx]
            priority = nf.get("priority","None")
            if priority!="high":
                continue
            child_node = dfs(callee_id, depth + 1)
            if child_node is not None:
                children_nodes.append(child_node)
        """
        for idx, callee_id in enumerate(internal_callees):
            prio = priorities.get(idx)

            # only follow 'high' priority edges as you requested
            if prio != "high":
                continue

            child_node = dfs(callee_id, depth + 1)
            if child_node is not None:
                children_nodes.append(child_node)
        """
        return CallTreeNode(
            method_id=method_id,
            is_router=is_router,
            children=children_nodes,
            priorities=priorities,
        )

    root = dfs(entry_id, depth=0)
    return root,summaries