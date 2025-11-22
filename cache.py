import os
import json
import hashlib

class SemanticCache:
    """Persistent Key-Value store for LLM responses."""
    def __init__(self, cache_file):
        self.cache_file = cache_file
        self.memory = {}
        self._load_from_disk()

    def _load_from_disk(self):
        if os.path.exists(self.cache_file):
            try:
                with open(self.cache_file, 'r') as f:
                    self.memory = json.load(f)
            except json.JSONDecodeError:
                self.memory = {}

    def _save_to_disk(self):
        print(f"saving cache to disk {self.cache_file}" )
        with open(self.cache_file, 'w') as f:
            json.dump(self.memory, f, indent=2)

    def get(self, model, prompt):
        key = self._hash(model, prompt)
        print("cache key",key)

        return self.memory.get(key)

    def set(self, model, prompt, response):
        key = self._hash(model, prompt)
        self.memory[key] = response
        self._save_to_disk()

    def _hash(self, model, prompt):
        unique_str = f"{model}::{prompt}"
        return hashlib.sha256(unique_str.encode('utf-8')).hexdigest()
    
