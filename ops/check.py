import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "services" / "release-worker"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import json_schema
import rules

SEED = ROOT / "apps" / "mobile" / "assets" / "seed" / "en-US.json"
DEFAULT_PROFILE = Path(__file__).resolve().parent / "profiles" / "default.json"


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def check_file(recipe_path, profile_path=DEFAULT_PROFILE):
    try:
        recipe = load(recipe_path)
    except (OSError, ValueError) as exc:
        return {"ok": False, "errors": [{"rule": "schema", "path": "", "message": f"cannot read recipe: {exc}"}], "warnings": []}
    errors = [{"rule": "schema", "path": "", "message": str(e)} for e in json_schema.validate("recipe.schema.json", recipe)]
    warnings = []
    if not errors:
        errors, warnings = rules.check_recipe(recipe, load(profile_path), load(SEED))
    return {"ok": not errors, "errors": errors, "warnings": warnings}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("recipe")
    parser.add_argument("--profile", default=str(DEFAULT_PROFILE))
    args = parser.parse_args()
    result = check_file(args.recipe, args.profile)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
