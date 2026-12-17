"""Regenerate src/ja/form_database.json from taxonomy/catalogue/zoo.

Deterministic and structure-only; run after changing prototypes, the
question catalogue or zoo fixtures, and bump formdb.DATABASE_VERSION
when the shipped lessons change so every user imports the new version.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from ja import formdb  # noqa: E402

if __name__ == "__main__":
    pack = formdb.build_seed(ROOT)
    out = ROOT / "src/ja/form_database.json"
    out.write_text(json.dumps(pack, indent=1, sort_keys=True) + "\n", "utf-8")
    print(f"{out}: database v{pack['database_version']}, "
          f"{len(pack['entries'])} entries, sources {pack['sources']}")
