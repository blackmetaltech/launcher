"""`settings.json` in the launcher's folder: the motion setting and when each game was last played."""
import json
import os


class Settings:
    """A small JSON file of preferences; a file that cannot be read or written is no error."""

    def __init__(self, home):
        self.path = os.path.join(str(home), "settings.json")
        self.data = {}
        try:
            with open(self.path) as f:
                loaded = json.load(f)
            self.data = loaded if isinstance(loaded, dict) else {}
        except (OSError, ValueError):
            pass

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(self.data, f, indent=2)
            os.replace(tmp, self.path)
        except OSError:
            pass  # a setting that cannot be kept is lost with the session, nothing more
