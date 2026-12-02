from pathlib import Path
import yaml
import os

from dotenv import load_dotenv

KEY_FILE = Path.home() / ".config" / "gemini" / "keys.env"

if KEY_FILE.exists():
    load_dotenv(KEY_FILE)

CONFIG_PATH = Path(__file__).parent / "settings.yaml"


def load_config():

    with open(CONFIG_PATH, "r") as f:
        return yaml.safe_load(f)


def get_key(name: str):

    value = os.getenv(name)

    if not value:
        raise RuntimeError(
            f"Missing key: {name}"
        )

    return value
