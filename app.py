from config import ConfigLoader
from cache import SemanticCache
from decompiler import Decompiler
from parse_decompile import Librarian
import json
import requests
from textwrap import shorten
from prompts import SYSTEM_PROMPT_SYNTHESIS,build_user_prompt_synthesis
from openrouter import LLMClient
from function_graph import *

DO_SYNTHESHIS = False

def main():
    config = ConfigLoader()
    cache = SemanticCache(config.get("CACHE_FILE"))
    llm_client = LLMClient(cache)
    decompiler = Decompiler(config)
    decompiler.run()
    librarian = Librarian(config.get("OUTPUT_DIR"),config.get("SMALI_DIR"))
    fqcn = librarian.entry_point
    entry_id = (fqcn,"main",1)
    tree,summaries = build_call_tree(entry_id,librarian,llm_client,max_depth=6)
    llm_client.model ="google/gemini-3-pro-preview" # config.get("OPENROUTER_BIG_MODEL")
    #"anthropic/claude-sonnet-4.5"
    #"openai/gpt-5.1"
    #"google/gemini-3-pro-preview"
    if DO_SYNTHESHIS:
        llm_client.system_prompt = SYSTEM_PROMPT_SYNTHESIS
        user_prompt_synthesis = build_user_prompt_synthesis(tree,summaries,librarian)
        synthesis = llm_client.query_openrouter(user_prompt_synthesis,ensure_json=False)

        filename = llm_client.model.replace("/","_")+"_synthesis.md"
        with open(filename,"w") as f:
            f.write(synthesis)


if __name__ == "__main__":
    main()

