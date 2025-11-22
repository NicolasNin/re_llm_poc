def print_tree(node,summaries=None, indent=0, max_depth=None):
    """
    Dumb DFS pretty printer.
    node: {
        'id': str,
        'summary': str,
        'children': [ ... ]
    }
    """
    pad = "    " * indent
    name = node.method_id
    name_str = name[0]+"."+name[1]
    print(f"{pad}- {name_str}")
    if summaries is not None:
        sum = summaries[name].llm["function_summary"]
        print(sum)
    if max_depth is not None and indent >= max_depth:
        return

    for child in node.children:
        print_tree(child,summaries, indent + 1, max_depth)

