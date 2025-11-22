from textwrap import shorten
import json

def is_external(fqcn):
    return fqcn.startswith("java")

prompts_path={"system":"prompts/system",
              "function":"prompts/function_template",
              "system_synthesis":"prompts/system_synthesis",
              "user_synthesis":"prompts/user_synthesis"}
prompts = {}
for p in prompts_path:
    path = prompts_path[p]
    with open(path,"r") as f:
        prompt = f.read()
        prompts[p] = prompt
SYSTEM_PROMPT = prompts["system"]
SYSTEM_PROMPT_SYNTHESIS = prompts["system_synthesis"]

def build_callees_list_str(resolved_calls):
    lines = []
    for idx, ((name, argc), fqcn_list) in enumerate(resolved_calls.items()):
        fqcn_str = ", ".join(fqcn_list)
        lines.append(f"[{idx}] name={name}, args_count={argc}, targets=[{fqcn_str}]")
    callees_list = "\n".join(lines)
    return callees_list

def build_user_prompt(
                      function_name,
                      signature,
                      decompiled_source,
                      resolved_calls,
                      max_chars=20000):
    
    function_template = prompts["function"]
    decompiled_source = shorten(
        decompiled_source,
        width=max_chars,
        placeholder="\n/* truncated */"
    )

    callees_list = build_callees_list_str(resolved_calls)

    return (
        function_template
        .replace("[[function_name]]", function_name)
        .replace("[[signature]]", signature)
        .replace("[[decompiled_source]]", decompiled_source)
        .replace("[[callees_list]]", callees_list)
    )

def build_user_prompt_from_librarian(method_id, librarian):
    fqcn,method_name,args_count = method_id
    method_data = librarian.call_graph[fqcn][(method_name,args_count)]

    decompiled_source = method_data["body"]
    signature = method_data["args_text"]

    callees = method_data.get("resolved_calls",[])
    internal_callees = {x:callees[x] for x in callees if not is_external(callees[x][0])}

    user_prompt = build_user_prompt(method_name,signature,decompiled_source,internal_callees)
    return user_prompt

def build_user_prompt_synthesis(tree,summaries,librarian):
    """replace user prompt with json
    [[call_graph]]
    [[function_summary]]
    """
    build_summary_for_synthesis(tree,summaries,librarian,strId=False) #bad design
    call_graph_flat = build_flat_call_tree_for_llm(tree,summaries)
    print(len(call_graph_flat))
    sum_dict = build_summary_for_synthesis(tree,summaries,librarian).copy()
    remove_callee(sum_dict)
    print(len(sum_dict))

    user_template = prompts["user_synthesis"]
    call_graph_flat_json = json.dumps(call_graph_flat,indent=1)
    sum_dict_json = json.dumps(sum_dict,indent=1)
    return (user_template
            .replace("[[call_graph]]",call_graph_flat_json)
            .replace("[[function_summary]]",sum_dict_json))

def remove_callee(d):
    for mid in d:
        for nf in d[mid]["next_functions"]:
            del nf["callee_index"]

def method_id_to_str(method_id):
    return f"{method_id[0]}.{method_id[1]} args_count={method_id[2]}"

#
def get_function_list_from_tree(tree,indint=0):
    #to get a "nice" order
    child_functions= []
    for c in tree.children:
        child_functions.extend(get_function_list_from_tree(c,indint=indint+1))

    all_functions = [tree.method_id]
    all_functions.extend(child_functions)
    return all_functions

def build_flat_call_tree_for_llm(tree,summaries):
    """
    generate a flat dict describing main functions calls
    """
    functions_list = get_function_list_from_tree(tree)
    tree_dict_flat={}
    for method_id in functions_list:
        summary = summaries[method_id]
        childrens = []
        for nf in summary.llm["next_functions"]:
            if nf["method_id"] in functions_list: 
                childrens.append(method_id_to_str(nf["method_id"]))
        tree_dict_flat[method_id_to_str(method_id)]=childrens
    return tree_dict_flat

def build_summary_for_synthesis(tree,summaries,librarian,strId=True):
    """
    build a simple json to give to the big llm 
    This is basically the summary with some tweaks, namely we replace callee_index, by the actual id
    """
    sum_dict={}
    for method_id in summaries:
        method_id_str= method_id_to_str(method_id)
        fqcn,method_name,args_count = method_id
        method_data = librarian.call_graph[fqcn][(method_name,args_count)]
        line = method_data["line"]
        summaries[method_id].llm["line_in_file"] = line
        callees = method_data.get("resolved_calls",[])
        internal_calls  = [(callees[x][0],x[0],x[1]) for x in callees if not is_external(callees[x][0])]
        next_functions = summaries[method_id].llm["next_functions"]
        for nf in next_functions:
            if strId:
                nf["method_id"] = method_id_to_str(internal_calls[nf["callee_index"]])
            else:
                nf["method_id"] = internal_calls[nf["callee_index"]]

        sum_dict[method_id_str] = summaries[method_id].llm.copy()
    return sum_dict
