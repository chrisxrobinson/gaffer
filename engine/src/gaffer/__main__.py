"""One JSON request on stdin, one JSON answer on stdout: `python -m gaffer fetch|plan|players|clubs|score`.

A mistake the manager can put right comes back as {"error": "..."}. Anything else is a crash, with a traceback on stderr.
"""

from __future__ import annotations

import json
import sys

from .state import UserError


def run(command: str, request: dict) -> dict:
    if command == "fetch":
        from .fetch import snapshot

        return snapshot(int(request["team"]), request.get("previous"))
    if command == "plan":
        from .plan import plan

        return plan(request)
    if command == "players":
        from .plan import players

        return players(request)
    if command == "clubs":
        from .clubs import clubs

        return clubs(request)
    if command == "score":
        from .score import score

        return score(request)
    raise SystemExit(f"There is no command {command!r}.")


def main() -> None:
    try:
        answer = run(sys.argv[1] if len(sys.argv) > 1 else "", json.load(sys.stdin))
    except UserError as e:
        answer = {"error": str(e)}
    json.dump(answer, sys.stdout, ensure_ascii=False, separators=(",", ":"))


if __name__ == "__main__":
    main()
