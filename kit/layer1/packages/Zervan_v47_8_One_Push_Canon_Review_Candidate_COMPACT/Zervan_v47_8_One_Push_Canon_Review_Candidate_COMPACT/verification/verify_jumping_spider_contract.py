#!/usr/bin/env python3
"""Check that the v47.8 staging contract keeps both spider functions distinct."""
from pathlib import Path

root = Path(__file__).resolve().parents[1]
cr = (root / "STAGING_DELTA/CR_V47_8_JUMPING_SPIDER_SPATIAL_INTERACTION.md").read_text()
summary = (root / "STAGING_DELTA/CANON_PREP_SUMMARY.md").read_text()
checks = {
    "web function named": "Web Spider — direct interrelation" in cr,
    "jumping function named": "Jumping Spider — spatial approach" in cr,
    "separation explicit": "Neither is a compression stage" in cr,
    "no added inventory": "adds no units" in cr,
    "route bounded by map": "NO_ROUTE/INSUFFICIENT_MAP" in cr,
    "human gate retained": "Human Gate" in cr and "ACTIVE" in cr,
    "not claimed native or canonical": "not a claim of an existing native persona" in cr,
    "summary includes omission and correction": "v47.7 candidate omitted Jumping Spider" in summary,
}
for label, passed in checks.items():
    print(f"{'PASS' if passed else 'FAIL'}: {label}")
assert all(checks.values())
print("LIMIT: contract text checks only; no runtime spider, route, map, or sensor is exercised.")
