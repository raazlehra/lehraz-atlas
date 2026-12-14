import json
from pathlib import Path

def compute_total(prices, discount=0):
    """Apply basket discounts, tax rate and currency rounding."""
    settings = json.loads(Path("config/settings.json").read_text())
    return round(sum(prices) * (1 - discount) * (1 + settings["tax_rate"]), 2)
