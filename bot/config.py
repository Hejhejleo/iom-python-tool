import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILE = ROOT / "config.json"


def load():
    return json.loads(FILE.read_text())


def save(data):
    FILE.write_text(json.dumps(data, indent=2))
