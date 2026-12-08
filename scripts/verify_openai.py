"""Live verification against the real OpenAI API (uses your OPENAI_API key and costs a few cents).

    .venv\Scripts\python.exe scripts\verify_openai.py

Checks, in order:
  1. configuration is present (the key itself is never printed)
  2. a full Chef run: planner, architect, coder and validator all call OpenAI
  3. voice: text-to-speech, then speech-to-text on the generated audio (round trip)
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.config import get_settings  # noqa: E402
import tempfile  # noqa: E402
import uuid  # noqa: E402

from agent.errors import ChefError  # noqa: E402
from agent.llm import platform_credential  # noqa: E402
from agent.runner import run_chef  # noqa: E402
from agent.workspace import Workspace  # noqa: E402
from agent.voice import synthesize, transcribe  # noqa: E402

PROMPT = "Create a single-page tip calculator using HTML, CSS and vanilla JavaScript in separate files."


def main() -> int:
    s = get_settings()
    print(f"model={s.model} stt={s.stt_model} tts={s.tts_model} key_configured={s.openai_configured}")
    if not s.openai_configured:
        print("FAIL: OPENAI_API is not set in .env")
        return 1

    calls: dict[str, int] = {}
    failures = []

    def on_event(e: dict) -> None:
        t = e["type"]
        if t == "llm_call":
            calls[e["agent"]] = calls.get(e["agent"], 0) + 1
            print(f"  llm_call  {e['agent']:<9} {e['duration_ms']:>6} ms  in={e['input_tokens']} out={e['output_tokens']}")
        elif t == "agent_started":
            print(f"[{e['agent']}] {e['activity']}")
        elif t == "task_completed":
            print(f"    wrote {e['filepath']} ({e['lines']} lines)")
        elif t == "validation_report":
            print(f"  validation ({e['stage']}): passed={e['passed']} issues={len(e['issues'])}")
        elif t == "llm_retry":
            print(f"  retry {e['agent']} after {e['reason']}")
        elif t == "error":
            print(f"  ERROR {e['code']}: {e['message']}")

    print("\n== Agent workflow ==")
    # Uses the platform key directly and a throwaway workspace; nothing is written to the database.
    cred = platform_credential()
    ws = Workspace.for_project(uuid.uuid4(), uuid.uuid4(), root=Path(tempfile.mkdtemp(prefix="chef-verify-")))
    run = run_chef(PROMPT, workspace=ws, credential=cred, on_event=on_event)
    print(f"status={run.status} elapsed={run.elapsed_s}s files={len(run.files_changed)}")
    for agent in ("planner", "architect", "coder", "validator"):
        ok = calls.get(agent, 0) > 0
        print(f"  {'PASS' if ok else 'FAIL'}  {agent} communicated with OpenAI ({calls.get(agent, 0)} call(s))")
        if not ok:
            failures.append(agent)

    print("\n== Voice round trip ==")
    try:
        audio = synthesize("Build a markdown note taking app with dark mode.", cred)
        print(f"  PASS  text-to-speech returned {len(audio)} bytes of mp3")
        text, _ = transcribe(audio, "speech.mp3", "audio/mpeg", cred)
        print(f"  PASS  speech-to-text: {text!r}")
    except ChefError as e:
        print(f"  FAIL  voice: {e.code}: {e.message}")
        failures.append("voice")

    print("\nRESULT:", "ALL CHECKS PASSED" if not failures else f"FAILED: {failures}")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
