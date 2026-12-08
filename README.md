# Chef AI 2.0

**Chef** is a multi-agent AI software engineer. Describe the software you want, by typing or by
voice, and four collaborating agents plan it, design its integration contract, write every file,
check the result, and repair what fails. Afterwards you can keep refining the same project with
follow-up requests.

Built with **LangGraph**, **OpenAI**, **FastAPI**, **React 19** and **React Three Fiber**.

---

## How it works

```mermaid
graph LR
  START([request]) --> planner
  planner --> architect
  architect --> coder
  coder -. next task .-> coder
  coder -. queue empty .-> validator
  validator -. blocking issues, rounds left .-> coder
  validator -. passed / out of rounds .-> finalize
  finalize --> END([project + run record])
```

| Agent | Responsibility | Output (strict JSON schema) |
|---|---|---|
| **Planner** | Turns the request into the smallest complete project. For follow-ups it plans only the delta. | `Plan`: files, features, `changed_files`, run instructions, assumptions |
| **Architect** | Writes the **integration contract** (exports, signatures, routes, DOM ids) and orders one task per file with explicit dependencies | `TaskPlan` |
| **Coder** | Writes one complete file per graph step, given the plan, the contract, the interfaces of the files already written, and the full source of its dependencies | `CodeArtifact`: content + public-interface summary |
| **Validator** | Runs deterministic static checks first (syntax via `ast`, JSON and `node --check`, missing files, broken HTML, JS, CSS and Python references). If those pass, it does an LLM code review against the contract and the request. Blocking issues become **repair tasks** that go back to the Coder | `ReviewReport` |

Every structured output is checked semantically (safe paths, no duplicates, every changed file
has a task, dependencies exist). If a check fails, the agent is re-prompted with the specific
problems.

### Real-time events

Nodes publish events through LangGraph's custom stream (`get_stream_writer`). The runner consumes
`graph.stream(stream_mode=["custom", "updates"])` and the server forwards those events over a
WebSocket: `agent_started`, `plan_ready`, `tasks_ready`, `task_started` / `task_completed`,
`validation_report`, `repair_scheduled`, `handoff`, `llm_call` (with real token usage),
`llm_retry`, `run_completed` and `error`. The agent network, the timeline, the task board and the
progress bar are all driven by these events, never by timers.

### Project workspaces

Each project lives in its own folder, `workspaces/<id>/files/`, with a `project.json` that stores
the plan, the integration contract, file interfaces and the full run history. Reopening a project
and sending a follow-up runs the same pipeline in *modify* mode, with that context loaded.

---

## Setup (Windows, PowerShell)

Prerequisites: Python 3.11+, [uv](https://docs.astral.sh/uv/), Node.js 20+, and an OpenAI API key.

```powershell
cd C:\path\to\Chef

# 1. Backend dependencies
uv sync

# 2. Configure OpenAI: copy .env.example to .env (if you don't have one) and set:
#    OPENAI_API=sk-...           (OPENAI_API_KEY is also accepted)
#    OPENAI_MODEL=gpt-4.1        (optional; this is the default)

# 3. Frontend dependencies
cd frontend
npm install
```

### Run

Terminal 1, backend:

```powershell
cd C:\path\to\Chef
.\.venv\Scripts\python.exe -m uvicorn server:app --host 127.0.0.1 --port 8000
```

Terminal 2, frontend:

```powershell
cd C:\path\to\Chef\frontend
npm run dev
```

Open <http://localhost:5173>. Voice input needs microphone permission. Browsers allow it on
`localhost`.

### CLI

```powershell
.\.venv\Scripts\python.exe main.py "Build a todo app in HTML, CSS and JS"
.\.venv\Scripts\python.exe main.py --project <id> "Add dark mode"
```

---

## Configuration

All settings come from `.env` (see `.env.example`):

| Variable | Default | Purpose |
|---|---|---|
| `OPENAI_API` | (required) | API key, server-side only |
| `OPENAI_MODEL` | `gpt-4.1` | Model for all four agents |
| `OPENAI_STT_MODEL` | `gpt-4o-mini-transcribe` | Speech to text |
| `OPENAI_TTS_MODEL` / `OPENAI_TTS_VOICE` | `gpt-4o-mini-tts` / `alloy` | Spoken replies |
| `OPENAI_MAX_RETRIES` | `4` | Retries with exponential backoff and jitter for 429, 5xx and network errors |
| `CHEF_MAX_REPAIR_ROUNDS` | `2` | Validator → Coder repair loops |
| `CHEF_MAX_FILES` | `25` | Max files per project |
| `CHEF_WORKSPACES_DIR` | `./workspaces` | Where projects are stored |

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q          # offline: scripted fake LLM, no API calls
.\.venv\Scripts\python.exe scripts\verify_openai.py   # live: real OpenAI, all agents + voice round trip
cd frontend; npm run build                       # type-check + production build
```

## Security notes

* The OpenAI key never leaves the server. `/api/config` only reports whether a key is configured.
* Generated code is **never executed**. Validation only parses it. `node --check` runs without a
  shell, reads its input from stdin and has a timeout.
* Every file path is normalised and confined to its project folder.
* Errors sent to clients are sanitised codes and messages. Tracebacks stay in the server log.
* The WebSocket rejects unknown browser origins. "Open folder" only works for requests from
  localhost.

## Project layout

```
agent/        config, llm (OpenAI + retries), prompts, states, graph, checks, workspace, runner, voice, events
server.py     FastAPI: WebSocket run stream, projects, files, voice
main.py       CLI
tests/        pytest suite (offline)
scripts/      verify_openai.py (live check)
frontend/     React + Vite + Tailwind 4 + React Three Fiber
```
