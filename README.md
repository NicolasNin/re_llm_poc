Simple POC pipeline to analyze jar via llm
## Goal
The goal is to generate descriptions of "important" function from the pov of a reverse engineer.  

## Pipeline description
- decompilation step: we use fernflower, d8 and baksmali to extract both some java file and smali file.
- building a call graph: we parse the java decompiled, we use the smali to get more precise information about the call (fqcn) without the need for type resolution, there are still ambiguite left on function signature, since we dont infer type, we keep the args count.
- llm step, we recursively call an llm to analyze a function, we start at the entrypoint, then ask the llm for a summary of the function and which call might be interesting, then we recursively call the llm on the "important" ones
- send the llm the call tree we just extracted with the descriptions and try to get a report describing the overall code. We can use a more expensive llm at this step.
