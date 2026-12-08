"""Chef command-line interface.

    python main.py "Build a todo app in HTML, CSS and JS"
    python main.py --project <id> "Add dark mode"        # follow-up on an existing project
"""

import argparse
import logging
import os
import sys

from agent.errors import ChefError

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
    parser = argparse.ArgumentParser(description="Chef — multi-agent AI software engineer (runs as a registered account)")
    parser.add_argument("prompt", nargs="?", help="What to build (prompted for if omitted)")
    parser.add_argument("--email", "-e", default=os.getenv("CHEF_CLI_EMAIL"),
                        help="Account to run as (its role decides the API key). Env: CHEF_CLI_EMAIL")
    parser.add_argument("--project", "-p", help="Existing project id (owned by that account) for a follow-up change")
    parser.add_argument("--repair-rounds", "-r", type=int, default=None, help="Max validation repair rounds")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)
    if not args.email:
        print("error: pass --email (or set CHEF_CLI_EMAIL) for the account to run as.", file=sys.stderr)
        sys.exit(2)

    from sqlalchemy import select

    from app.db import session_scope
    from app.deps import assert_ready
    from app.models import User
    from app.runs import execute_run, prepare_run

    try:
        prompt = args.prompt or input("What should Chef build? ")
        with session_scope() as db:
            user = db.scalar(select(User).where(User.email == args.email.strip().lower()))
            if user is None or not user.is_active:
                raise ChefError("unauthenticated", "No active account with that email.")
            assert_ready(user)
            prep = prepare_run(db, user, prompt, args.project)
        print(f"project {prep.project_id}")
        run = execute_run(prep, print_event, max_repair_rounds=args.repair_rounds)
    except KeyboardInterrupt:
        print("\nCancelled.")
        sys.exit(130)
    except ChefError as e:
        print(f"error [{e.code}]: {e.message}", file=sys.stderr)
        sys.exit(1)

    if run.get("status") in ("completed", "completed_with_issues"):
        print(f"\n{run['summary']}  ({run['elapsed_s']}s)")
    else:
        sys.exit(1)


if __name__ == "__main__":
    main()
