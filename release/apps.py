#!/usr/bin/env python3
import json
from pathlib import Path
import re
import sys

BUILD = r"[1-9][0-9]{0,7}(\.[0-9]{1,4}){0,2}"
RULES = {
    "repo": r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+",
    "bundle": r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+",
    "branch": r"[A-Za-z0-9._/-]+",
    "dir": r"[A-Za-z0-9._/-]+",
    "scheme": r"[A-Za-z0-9 ._-]+",
    "prepare": r"[^\n]+",
}


def load(name, path=Path(__file__).resolve().parent.parent / "apps.json"):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", name):
        sys.exit("Invalid app name")
    app = json.loads(Path(path).read_text()).get(name)
    if app is None:
        sys.exit(f"{name} is not in apps.json")
    for field, value in app.items():
        rule = RULES.get(field)
        if rule is None or not isinstance(value, str) or not re.fullmatch(rule, value):
            sys.exit(f"Invalid {field} for {name} in apps.json")
        if field != "prepare" and ".." in value:
            sys.exit(f"Invalid {field} for {name} in apps.json")
    if "repo" not in app or "bundle" not in app or app.get("dir", ".").startswith("/"):
        sys.exit(f"{name} needs a repo, a bundle and a relative dir in apps.json")
    return app


if __name__ == "__main__":
    print(load(sys.argv[1]).get(sys.argv[2], ""))
