import json
import os
class ConfigLoader:
    """
    Loads configuration from multiple sources in priority order:
    1. Environment Variables
    2. secrets.json (API Keys)
    3. config.json (General Settings)
    4. Defaults
    """
    def __init__(self):
        self.config = {
            "TARGET_JAR": "apksigner.jar",
            "OUTPUT_DIR": "./decompiled_source",
            "SMALI_DIR": "./smali",
            "MOCK_LLM": True,
            "OPENROUTER_MODEL": "google/gemini-flash-1.5",
            "OPENROUTER_API_KEY": "",
            "CACHE_FILE": "llm_cache.json"
        }
        self._load_json("config.json")
        self._load_json("secrets.json")
        self._load_env_vars()

    def _load_json(self, filename):
        if os.path.exists(filename):
            print(f"⚙️  Loading config from {filename}...")
            with open(filename, 'r') as f:
                self.config.update(json.load(f))

    def _load_env_vars(self):
        if os.environ.get("OPENROUTER_API_KEY"):
            self.config["OPENROUTER_API_KEY"] = os.environ["OPENROUTER_API_KEY"]

    def get(self, key):
        return self.config.get(key)