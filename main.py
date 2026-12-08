"""Chef command-line interface.

    python main.py "Build a todo app in HTML, CSS and JS"
    python main.py --project <id> "Add dark mode"        # follow-up on an existing project
"""

import argparse
import logging
import sys

from agent.errors import ChefError
from agent.runner import run_chef

COLORS = {"planner": "\033[96m", "architect": "\033[95m", "coder": "\033[92m", "validator": "\033[93m"}
RESET = "\033[0m"


def print_event(event: dict) -> None:
    kind = event.get("type")
    agent = event.get("agent") or event.get("source") or ""
    tag = f"{COLORS.get(agent, '')}[{agent or 'chef'}]{RESET}"
    if kind == "run_started":
        print(f"project {event['project_id']} ({event['mode']})")
    elif kind == "agent_started":
        print(f"{tag} {event['activity']}")
    elif kind == "plan_ready":
        plan = event["plan"]
        print(f"{tag} plan '{plan['name']}' — {len(plan['files'])} files: {plan['techstack']}")
    elif kind == "tasks_ready":
        print(f"{tag} {len(event['tasks'])} tasks")
    elif kind == "task_completed":
        print(f"{tag}   ✓ {event['filepath']} ({event['lines']} lines)")
    elif kind == "validation_report":
        status = "passed" if event["passed"] else f"{len(event['issues'])} issue(s)"
        print(f"{tag} {event['stage']} validation {status}: {event['summary']}")
    elif kind == "llm_retry":
        print(f"{tag} retrying after {event['reason']} (attempt {event['attempt']})")
    elif kind == "handoff":
        print(f"  → {event['source']} ⇒ {event['target']}: {event['message']}")
    elif kind == "error":
        print(f"\033[91merror [{event['code']}]: {event['message']}{RESET}", file=sys.stderr)


def main() -> None:
    parser = argparse.ArgumentParser(description="Chef — multi-agent AI software engineer")
    parser.add_argument("prompt", nargs="?", help="What to build (prompted for if omitted)")
    parser.add_argument("--project", "-p", help="Existing project id for a follow-up change")
    parser.add_argument("--repair-rounds", "-r", type=int, default=None, help="Max validation repair rounds")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)

    try:
        prompt = args.prompt or input("What should Chef build? ")
        run = run_chef(prompt, project_id=args.project, on_event=print_event,
                       max_repair_rounds=args.repair_rounds)
    except KeyboardInterrupt:
        print("\nCancelled.")
        sys.exit(130)
    except ChefError as e:
        print(f"error [{e.code}]: {e.message}", file=sys.stderr)
        sys.exit(1)

    if run["status"] in ("completed", "completed_with_issues"):
        print(f"\n{run['summary']}  ({run['elapsed_s']}s)")
    else:
        sys.exit(1)


if __name__ == "__main__":
    main()
