import os
from pathlib import Path
import tree_sitter_java as tsjava
from tree_sitter import Language, Parser
import re
from collections import defaultdict

class Librarian:
    """Maps ClassNames -> FilePaths and holds Semantic Data."""
    def __init__(self, root_dir, smali_dir):
        self.root_dir = Path(root_dir)
        self.smali_dir = Path(smali_dir)
        
        self.file_index = {} # FQCN -> Java Path
        self.call_graph = {} # FQCN -> Method Data
        self.entry_point = None
        
        self.parser = JavaParser() # Assumes CodeParser from previous steps
        self.smali_parser = SmaliParser()
        
        self._find_entry_point()
        self._build_index()

    def _find_entry_point(self):
        candidates = [
            self.root_dir / "resources/META-INF/MANIFEST.MF",
            self.root_dir / "META-INF/MANIFEST.MF"
        ]
        for p in candidates:
            if p.exists():
                try:
                    with open(p, 'r') as f:
                        for line in f:
                            if "Main-Class:" in line:
                                self.entry_point = line.split(":")[1].strip()
                                print(f"🎯 Entry Point Found: {self.entry_point}")
                                return
                except Exception:
                    pass

    def _build_index(self):
        print("📚 Indexing and Parsing files...")
        java_files = list(self.root_dir.rglob("*.java"))
        
        for path in java_files:
            try:
                rel_path = path.relative_to(self.root_dir)
            except ValueError:
                continue 

            fqcn = str(rel_path.with_suffix("")).replace(os.sep, ".")
            self.file_index[fqcn] = str(path)
            
            # 2. Parse Java (Ground Truth)
            # Returns { ("methodName", argsCount): { "calls": [("callName", argCount)], ... } }
            methods_data = self.parser.parse_file(str(path))
            
            # 3. Enrich with Smali (Precision Layer)
            if methods_data:
                self._enrich_with_smali(fqcn, methods_data)
                self.call_graph[fqcn] = methods_data
        self._hacky_correction()
        print(f"   -> Call Graph built for {len(self.file_index)} classes.")

    def _hacky_correction(self):
        #for methods in com.android.apksig.ApkSignerEngine its an interface redirect to code from com.android.apksig.DefaultApkSignerEngine
        iface = "com.android.apksig.ApkSignerEngine"
        impl = "com.android.apksig.DefaultApkSignerEngine"
        for key in self.call_graph["com.android.apksig.ApkSignerEngine"]:
            if self.call_graph[iface][key]["body"]=="":
                self.call_graph[iface][key]=self.call_graph[impl][key]

    def _enrich_with_smali(self, fqcn, java_methods):
        base_rel_path = fqcn.replace(".", os.sep)
        smali_base = self.smali_dir / base_rel_path
        
        parent_dir = smali_base.parent
        class_name = smali_base.name 
        
        if not parent_dir.exists(): return

        candidates = list(parent_dir.glob(f"{class_name}.smali")) + \
                     list(parent_dir.glob(f"{class_name}$*.smali"))

        for s_file in candidates:
            smali_methods = self.smali_parser.parse_file(str(s_file))
            
            for s_meth in smali_methods:
                s_name = s_meth['name']
                s_args = s_meth['arg_count']
                key = (s_name, s_args)

                if s_name == "<init>":
                    simple_name = fqcn.split('.')[-1]
                    key = (simple_name, s_args)

                if key in java_methods:
                    if 'smali_calls' not in java_methods[key]:
                        java_methods[key]['smali_calls'] = []
                    
                    java_methods[key]['smali_calls'].extend(s_meth['calls'])
                    java_methods[key]['smali_calls'] = list(set(java_methods[key]['smali_calls']))

        # --- NEW: RESOLUTION PHASE ---
        # Matches Java calls [("sign", 2)] to Smali calls [("com.pkg.Tool.sign", 2)]
        for key, method_data in java_methods.items():
            java_calls = method_data.get('calls', [])
            smali_calls = method_data.get('smali_calls', [])
            
            if java_calls and smali_calls:
                method_data['resolved_calls'] = self._resolve_calls(java_calls, smali_calls)

    def _resolve_calls(self, java_calls, smali_calls):
        """
        Matches short Java calls to fully qualified Smali calls based on Name + ArgCount.
        Returns a list of resolved strings for the agent.
        """
        resolved_map = {} # ("sign", 2) -> ["com.pkg.Tool.sign"]
        
        for j_name, j_count in java_calls:
            matches = []
            for s_fqcn, s_count in smali_calls:
                if s_count != j_count: continue
                
                # Check if Smali FQCN ends with .java_name
                # e.g. "com.android.Tool.sign" ends with ".sign"
                if s_fqcn.split('.')[-1] == j_name:
                    class_only = s_fqcn.rsplit('.', 1)[0].split("$")[0]
                    matches.append(class_only)            
            if matches:
                # We found explicit candidates for this Java call
                resolved_map[(j_name, j_count)] = sorted(list(set(matches)))
        #reorder
        return order_dict(resolved_map)

    def get_source(self, fqcn):
        path = self.file_index.get(fqcn)
        if not path: return None
        with open(path, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.readlines()
        clean_lines = [l for l in content if not l.startswith(('import ', 'package '))]
        return "".join(clean_lines)


            
    def get_source(self, class_name):
        path = self.file_index.get(class_name)
        if not path: return None
        
        with open(path, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.readlines()
        clean_lines = [l for l in content if not l.startswith(('import ', 'package '))]
        return "".join(clean_lines)


class JavaParser:
    """
    Uses Tree-sitter to extract a Call Graph from Java Code.
    """
    def __init__(self):
            
        self.JAVA_LANG = Language(tsjava.language())
        self.parser = Parser(self.JAVA_LANG)
        self.ready = True

        # Query to find method definitions (includes body capture)
        self.method_def_query = self.JAVA_LANG.query("""
            (method_declaration
                name: (identifier) @name
                parameters: (formal_parameters) @params
                body: (block)? @body
            ) @def
        """)

        # Query to find method calls INSIDE a block
        self.method_call_query = self.JAVA_LANG.query("""
            (method_invocation
                name: (identifier) @callname
                arguments: (argument_list) @args
            ) @call
        """)

    def parse_file(self, file_path):
        """
        Returns a dictionary keyed by (MethodName, ArgCount):
        {
            ("verify", 2): {
                "line": 10,
                "args_text": "String a, int b",
                "calls": [("print", 1)],
                "body": "{ print(a); }"
            }
        }
        """
        if not self.ready: return {}

        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            code = f.read()
        
        tree = self.parser.parse(bytes(code, "utf8"))
        methods = {}

        cursor = tree.walk()
        self._visit_nodes(cursor, methods, code.encode('utf8'))
        
        return methods

    def _visit_nodes(self, cursor, methods, source_bytes):
        """
        Recursive walk to find methods and then find calls inside them.
        """
        reached_leaf = False
        while not reached_leaf:
            node = cursor.node
            
            if node.type == 'method_declaration':
                # --- Extract Definition Info ---
                name_node = node.child_by_field_name('name')
                params_node = node.child_by_field_name('parameters')
                body_node = node.child_by_field_name('body')
                
                if name_node:
                    method_name = source_bytes[name_node.start_byte:name_node.end_byte].decode('utf-8')
                    start_line = node.start_point[0] + 1
                    
                    # 1. Calculate Args Length
                    args_len = 0
                    params_text = ""
                    if params_node:
                        # named_child_count ignores commas/parens, counts actual params
                        args_len = params_node.named_child_count
                        params_text = source_bytes[params_node.start_byte:params_node.end_byte].decode('utf-8')

                    # 2. Extract Body Source Code
                    body_text = ""
                    if body_node:
                        body_text = source_bytes[body_node.start_byte:body_node.end_byte].decode('utf-8')

                    # 3. Extract Calls
                    calls = self._extract_calls(node, source_bytes)
                    
                    # Key is now the Tuple (Name, Count)
                    key = (method_name, args_len)
                    if key not in  methods or  len(body_text)>len(methods[key]["body"]):
                        methods[key] = {
                            "line": start_line,
                            "args_text": params_text,
                            "calls": calls,
                            "body": body_text
                        }

            
            if cursor.goto_first_child():
                continue
            
            if cursor.goto_next_sibling():
                continue
            
            # Backtrack
            while True:
                if not cursor.goto_parent():
                    reached_leaf = True
                    break
                if cursor.goto_next_sibling():
                    break

    def _extract_calls(self, method_node, source_bytes):
        calls = []
        matches = self.method_call_query.matches(method_node)
        
        for _, capture_dict in matches:
            name_nodes = capture_dict.get('callname', [])
            args_nodes = capture_dict.get('args', [])
            
            if name_nodes and args_nodes:
                name_node = name_nodes[0]
                args_node = args_nodes[0]
                
                call_name = source_bytes[name_node.start_byte:name_node.end_byte].decode('utf-8')
                arg_count = args_node.named_child_count
                
                calls.append((call_name, arg_count))
        
        return list(set(calls))

    
class SmaliParser:
    """
    Parses Smali files to extract Method Definitions and their Invokes.
    """
    def __init__(self):
        # Matches: .method <access> <name>(<signature>)<return>
        self.rx_method = re.compile(r'^\.method.+?(\w+|"<init>"|"<clinit>")(\(.*\).+)')
        # Matches: invoke-kind {v0}, LClass;->Method(Sig)Ret
        self.rx_invoke = re.compile(r'invoke-\w+(?:\/range)?\s+\{.*\},\s+(L[^;]+;)->([^(\s]+)(\(.*\).+)')

    def parse_file(self, smali_path):
        """
        Returns a list of method dicts:
        [
            {
                "name": "sign",
                "arg_count": 2,
                "calls": [("com.example.Target.doThing", 1)] # (Name, ArgCount)
            },
            ...
        ]
        """
        methods = []
        current_method = None
        
        try:
            with open(smali_path, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if not line: continue

                    if line.startswith(".method"):
                        m = self.rx_method.search(line)
                        if m:
                            name = m.group(1)
                            sig = m.group(2)
                            
                            if name == '"<init>"': name = "<init>"
                            
                            current_method = {
                                "name": name,
                                "arg_count": self._count_smali_args(sig),
                                "calls": []
                            }
                            methods.append(current_method)
                            
                    elif line.startswith(".end method"):
                        current_method = None

                    elif line.startswith("invoke-") and current_method:
                        m = self.rx_invoke.search(line)
                        if m:
                            raw_class = m.group(1) # Lcom/android/Test;
                            raw_method = m.group(2) # method
                            raw_sig = m.group(3)    # (I)V
                            
                            # Normalize: com.android.Test
                            norm_class = raw_class[1:-1].replace('/', '.')
                            
                            call_str = f"{norm_class}.{raw_method}"
                            target_arg_count = self._count_smali_args(raw_sig)
                            
                            current_method["calls"].append((call_str, target_arg_count))
                            
        except FileNotFoundError:
            return []
            
        return methods

    def _count_smali_args(self, signature):
        if not signature.startswith('('): return 0
        params = signature[1:].split(')')[0]
        count = 0
        i = 0
        while i < len(params):
            char = params[i]
            if char == 'L': 
                while i < len(params) and params[i] != ';': i += 1
            elif char == '[':
                i += 1; continue 
            count += 1; i += 1
        return count
    

def order_dict(d):
    newd = {}
    keys = list(d.keys())
    keys.sort()
    for k in keys:
        newd[k] = d[k]
    return newd

def check_missing_smali(call_graph):
    for fqcn in call_graph:
        for method_id in call_graph[fqcn]:
            if "smali_calls" not in call_graph[fqcn][method_id]:
                print(f"{fqcn}:{method_id} no smali")


    

def match_smali_path(root,smali_root):
    root = Path(root)
    smali_root = Path(smali_root)
    for path in Path(root).rglob("*.java"):
        rel_path = path.relative_to(root)
        stem = path.stem
        smali_path = smali_root.joinpath(rel_path).with_suffix(".smali")
        if  not smali_path.exists():
            print(smali_path)
        
