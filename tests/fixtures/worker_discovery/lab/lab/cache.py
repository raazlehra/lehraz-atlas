import tomllib
from pathlib import Path

def cache_limit():
    """Load cache capacity from settings."""
    return tomllib.loads(Path("config/cache.toml").read_text())["capacity"]
