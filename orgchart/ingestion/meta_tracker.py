import json
import os

class MetaTracker:
    def __init__(self, meta_file, base_dir):
        self.meta_file = meta_file
        self.base_dir = base_dir
        self.state = self._load()

    def _load(self):
        if os.path.exists(self.meta_file):
            with open(self.meta_file, 'r') as f:
                return json.load(f)
        return {}

    def update_progress(self, relative_file_path, record_num):
        self.state[relative_file_path] = record_num
        with open(self.meta_file, 'w') as f:
            json.dump(self.state, f, indent=2)

    def get_last_record(self, relative_file_path):
        return self.state.get(relative_file_path, 0)

    def should_skip(self, relative_file_path, record_num):
        return record_num < self.get_last_record(relative_file_path)
