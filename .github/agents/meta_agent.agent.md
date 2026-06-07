# Meta Agent — Design Document

> Auto-maintained documentation of the AI Agent system architecture, design decisions, and trade-offs.
> Last updated: April 27, 2026

---

## 1. Overview

A **LangGraph-based AI agent** powered by Claude (via Google Vertex AI) that automates repository documentation management. The system follows a modular sub-graph architecture where each workflow (checkout, doc update, PR creation) is an independent, compiled graph exposed to the main LLM as a callable tool.

**Primary workflow ("Ground"):** Given a repo name, the agent checks it out, analyzes recent commits, updates `agents.md` using LLM-generated content with quality grading, and raises a PR — all autonomously.

---

## 2. Architecture

### 2.1 Main Graph

```mermaid
graph LR
    A([User Input]) --> B[llm_node]
    B --> C{route}
    C -->|tool_calls| D[tool_node]
    D --> E[plan_update_node]
    E -->|continue| B
    C -->|no tool_calls| F([END])
    E -->|plan_halted| F
```

| Component | Responsibility |
|-----------|---------------|
| `llm_node` | Builds dynamic system prompt (with plan context if active), invokes LLM. Hard-stops on `plan_halted`. |
| `tool_node` | LangGraph `ToolNode` — executes any tool the LLM calls. |
| `plan_update_node` | Maps tool results to plan steps, marks done/failed. On failure, invokes `FailureAnalyzerNode` and halts. |

**State:** `messages` (append-only), `plan` (last-write-wins), `plan_halted` (bool).

### 2.2 Sub-graphs

All sub-graphs are compiled independently and wrapped as `@tool` functions via `make_subgraph_tools()`. The main LLM sees them as regular tools — no special routing needed.

#### Repo Checkout

```mermaid
graph TD
    S([START]) --> P[prepare_checkout]
    P --> R1{route}
    R1 -->|"failed (missing token/url)"| FA1[failure_analyzer]
    FA1 --> E([END])
    R1 -->|ok| C[checkout_repo]
    C --> R2{route}
    R2 -->|succeeded| PL[pull_latest]
    PL --> E
    R2 -->|"failed, retries left"| C
    R2 -->|"failed, exhausted"| FA2[failure_analyzer]
    FA2 --> E
```

- Idempotent clone-or-pull with PAT authentication
- `pull_latest` auto-detects default branch via `get_default_branch()` (env override or `git symbolic-ref`)
- Always checks out the default branch and uses deterministic `git pull origin <branch> --ff-only`
- Max 2 retries with failure analysis on exhaustion

#### Doc Updater

```mermaid
graph TD
    S([START]) --> BC[build_context]
    BC --> R1{context_route}
    R1 -->|"skip=True (no delta / first run)"| E([END])
    R1 -->|"skip=False"| GU[generate_update]
    GU --> GR[grade_update]
    GR --> R2{grade_route}
    R2 -->|"approved"| WU[write_update]
    R2 -->|"max iterations reached"| WU
    R2 -->|"not approved, retries left"| GU
    WU --> E
```

- `BuildContextNode` — Checkpoint-based delta detection via SQLite
- `ContextBuilder` — Fluent builder assembling git log + diff stat + code diff
- `GenerateUpdateNode` — LLM structured output (`DocUpdateDraft`)
- `GradeUpdateNode` — LLM structured output (`DocUpdateGrade`, 4 criteria)
- `WriteUpdateNode` — Persists updated agents.md to disk
- Max 2 grade iterations

#### PR Creator

```mermaid
graph TD
    S([START]) --> PW[prepare_workflow_params]
    PW --> BC[build_context]
    BC --> GP[generate_pr_draft]
    GP --> GD[grade_draft]
    GD --> R{grade_route}
    R -->|"approved"| EP[execute_pr]
    R -->|"max iterations reached"| EP
    R -->|"not approved, retries left"| GP
    EP --> SC[save_checkpoint]
    SC --> E([END])
```

- `PrepareWorkflowParametersNode` — Resolves `repo_name` from directory, `latest_commit_from_repo` from HEAD
- `BuildContextNode` — Deterministic (no LLM): diffs, stages, assembles context via `PRContextBuilder`
- `PRContextBuilder` — Fluent builder: `.add_diff()`, `.add_staged_files()`, `.add_validation_rules()`, `.add_grade_feedback()`
- `GeneratePRDraftNode` — LLM structured output (`PRDraft`), reads `state["context"]`
- `GradeDraftNode` — 5 criteria grading (clarity, completeness, branch name, commit message, PR body)
- `ExecutePRNode` — Switches to default branch, cleans up leftover feature branches, creates branch + PR, switches back
- `SaveCheckpointNode` — Persists latest SHA after successful PR
- `pr_url` stored in state and surfaced to user via tool wrapper
- Max 3 grade iterations

#### Error Handling — Failure Analyzer Flow

The `FailureAnalyzerNode` provides LLM-powered error analysis at two levels:

**Level 1 — Within Repo Checkout sub-graph** (dedicated graph node):

```mermaid
graph TD
    E[Error in checkout_repo] --> R{retries left?}
    R -->|yes| RETRY[checkout_repo retry]
    R -->|no| FA[FailureAnalyzerNode]
    
    E2[Error in prepare_checkout] --> FA

    FA --> LLM["LLM analyzes error:<br/>root cause + category + fix"]
    LLM --> MSG["AIMessage with analysis<br/>🔍 Operation failed..."]
    MSG --> END1([END])
```

**Level 2 — Main Graph `plan_update_node`** (catches all sub-graph failures):

```mermaid
graph TD
    TN[tool_node executes<br/>checkout / doc_update / create_pr] --> PU[plan_update_node]
    PU --> CHECK{step status?}
    
    CHECK -->|"✅ done"| UPDATE[Update plan] --> LLM_NODE[llm_node<br/>continues to next step]
    
    CHECK -->|"❌ failed"| FA[FailureAnalyzerNode]
    FA --> ANALYZE["LLM analyzes:<br/>root cause + category + suggested fix"]
    ANALYZE --> HALT["plan_halted = True<br/>+ analysis message added"]
    HALT --> STOP([END — agent stops])
```

**Error propagation by sub-graph:**

| Sub-graph | Internal Error Handling | Escalation to Main Graph |
|-----------|------------------------|--------------------------|
| **Repo Checkout** | `FailureAnalyzerNode` as graph node (2 retries → analyze → END) | Tool returns error message → `plan_update_node` detects failure → halts |
| **Doc Updater** | `GenerateUpdateNode` fallback (structured → plain text). `BuildContextResult.error()` / `GenerateUpdateResult.error()` set `last_error` | Tool returns error/skip message → `plan_update_node` marks step done/failed |
| **PR Creator** | `ExecutePRNode` captures full tracebacks. Grade loop retries up to 3× | Tool returns error message → `plan_update_node` detects failure → halts |

---

### 2.3 End-to-End Ground Workflow

The consolidated flow showing the main graph orchestrating all three sub-graphs, with plan tracking and error handling:

```mermaid
graph TD
    %% ── Entry ──
    USER(["👤 User: Ground repo_name"]) --> DETECT[detect_ground_command<br/>Initialize 3-step plan]
    DETECT --> LLM1[llm_node<br/>Plan injected into system prompt]

    %% ── Step 1 ──
    LLM1 -->|"Step 1"| TN1[tool_node]
    TN1 -->|"invokes"| CO{{"🔧 checkout_repo<br/>(sub-graph)"}}
    CO -->|result| PU1[plan_update_node]
    PU1 -->|"✅ continue"| LLM2[llm_node<br/>Step 1 ✅, Step 2 ⏳]
    PU1 -->|"❌ failed"| FA1[FailureAnalyzerNode] --> HALT1([🛑 Agent stops])

    %% ── Step 2 ──
    LLM2 -->|"Step 2"| TN2[tool_node]
    TN2 -->|"invokes"| DU{{"📝 update_agents_md<br/>(sub-graph)"}}
    DU -->|result| PU2[plan_update_node]
    PU2 -->|"✅ continue"| LLM3[llm_node<br/>Step 2 ✅, Step 3 ⏳]
    PU2 -->|"❌ failed"| FA2[FailureAnalyzerNode] --> HALT2([🛑 Agent stops])
    PU2 -->|"no changes"| DONE_EARLY([✅ Complete<br/>No PR needed])

    %% ── Step 3 ──
    LLM3 -->|"Step 3"| TN3[tool_node]
    TN3 -->|"invokes"| PR{{"🚀 create_pr<br/>(sub-graph)"}}
    PR -->|result| PU3[plan_update_node]
    PU3 -->|"✅ done"| COMPLETE(["✅ Ground complete<br/>PR URL returned"])
    PU3 -->|"❌ failed"| FA3[FailureAnalyzerNode] --> HALT3([🛑 Agent stops])

    %% ── Styling ──
    style USER fill:#4CAF50,color:#fff
    style COMPLETE fill:#4CAF50,color:#fff
    style DONE_EARLY fill:#4CAF50,color:#fff
    style HALT1 fill:#f44336,color:#fff
    style HALT2 fill:#f44336,color:#fff
    style HALT3 fill:#f44336,color:#fff
    style CO fill:#1565C0,color:#fff
    style DU fill:#1565C0,color:#fff
    style PR fill:#1565C0,color:#fff
```

---

## 3. Design Decisions & Trade-offs

### 3.1 Sub-graphs as Tools (not direct graph composition)

**Decision:** Wrap each sub-graph as a `@tool` function rather than composing them as nested graphs.

**Why:**
- The main LLM sees all capabilities uniformly — file tools, MCP tools, and sub-graphs are all just "tools"
- No special routing logic needed in the main graph
- Each sub-graph can be tested, invoked, and evolved independently
- The LLM can call `checkout_repo` standalone (not just as part of Ground)

**Trade-off:** Async-to-sync bridge required (`ThreadPoolExecutor` + new event loop) to invoke async sub-graphs from sync tool context. Adds threading complexity but is isolated in `subgraphs/__init__.py`.

### 3.2 SQLite3 over SQLAlchemy for Checkpoint Store

**Decision:** Use stdlib `sqlite3` with a simple KV table.

**Why:**
- Zero external dependencies
- Single table, two columns (`key TEXT, value TEXT`), three methods (`get_latest_commit`, `set_latest_commit`, `delete`)
- Keys are normalized (lowercase + trimmed) via `_normalize_key()` for case-insensitive lookups
- SQLAlchemy adds engine setup, session management, Base model, Alembic migrations — all overkill for a KV store
- The interface is abstracted behind `CheckpointStore` — swapping to SQLAlchemy later changes only internals

**When to reconsider:** If the project grows to need multiple tables, foreign keys, complex queries, or a shared Postgres backend.

### 3.3 ContextBuilder (Builder Pattern) over Separate Nodes

**Decision:** Both `doc_updater` and `pr_creator` use a `BuildContextNode` that uses a fluent builder internally.

**Why:**
- Context sources (git log, diff stat, code diff) are data-gathering steps, not independent workflow stages
- A single node with `.add_commit_messages().add_diff_stat().add_code_diff().build()` is simpler than 3 nodes with conditional routing between them
- Adding a new source (Jira, PR descriptions) = one new method, not a new node + edges + state fields
- Error handling is simpler — if one source fails, the builder skips it silently

**Two builders, same pattern:**
- `doc_updater/context_builder.py` — `ContextBuilder` for commit delta analysis (git log, diff stat, code diff)
- `pr_creator/context_builder.py` — `PRContextBuilder` for PR creation (git diff, staged files, validation rules, grade feedback)

**Convenience methods:**
```python
# Doc updater
ContextBuilder(...).add_git_context().build()
# PR creator
PRContextBuilder(directory=dir).add_pr_context().build()
```

### 3.4 Consolidated Diff (one LLM call) over Per-Commit Analysis

**Decision:** `git diff <from>..<to>` in one shot → single LLM call for summarize + generate.

**Alternatives considered:**
| Approach | LLM Calls | Accuracy | Cost |
|----------|-----------|----------|------|
| Log + stat only | 1 | Low — guesses from file names | Low |
| **Consolidated diff (chosen)** | **1** | **High — sees actual code** | **Medium** |
| Per-commit diff + LLM | N + 1 | Highest but conflicting summaries | Very High |

**Why not per-commit:** A file changed in commit 3 might change again in commit 7. Per-commit analysis produces conflicting summaries. The consolidated diff shows the **net effect**, which is what `agents.md` needs. Also: 10 commits = 10 LLM calls = slow and expensive.

### 3.5 Reflection/Grading Loop (generate → grade → retry)

**Decision:** Use a generate → grade → retry loop with structured LLM output for quality control.

**Why:**
- First-pass LLM output is often 70-80% quality; one feedback iteration gets it to 90%+
- Structured grading (`DocUpdateGrade` with 4 scored criteria) gives actionable feedback the regenerator can use
- Matches the proven `pr_creator` pattern — same architecture, different criteria

**Iteration limits:**
- Doc updater: 2 max (POC — minimize LLM cost)
- PR creator: 3 max (PRs are more public-facing)

### 3.6 Routing Decisions in Router Functions, Not Nodes

**Decision:** Nodes only produce data. All "go back to node X" decisions live in routing functions.

**Why:**
- Clear separation of concerns: grader says "score is 3.2, doesn't pass", router says "but we've hit max iterations, accept it"
- Easier to test: route functions are pure functions of state
- Easier to change: adjusting retry limits doesn't touch node code
- Consistent across all sub-graphs

**Example:** `GradeUpdateNode` sets `draft_approved = grade.passes`. `grade_route` decides: approved → save_checkpoint, max iterations → save_checkpoint, otherwise → regenerate.

### 3.7 Plan-Aware System Prompt over Hardcoded Workflow

**Decision:** The Ground workflow is driven by a plan injected into the system prompt, not by hardcoded orchestration.

**Why:**
- The LLM sees the full plan status and acts on the next step
- Progress is visible to the user at every step
- The same LLM + tools work for both planned (Ground) and ad-hoc requests
- Plan steps map to tools — adding a step = adding a line to `GROUND_PLAN_TEMPLATE`

**Guardrails added:**
- Strict plan rules in system prompt (use ONLY the mapped tool, STOP on failure)
- `plan_halted` flag — code-level hard stop if a step fails (LLM never runs)
- `FailureAnalyzerNode` invoked automatically on plan failure

### 3.8 First Run = Checkpoint Only, No Analysis

**Decision:** On first run (no previous SHA in SQLite), checkpoint HEAD and skip analysis.

**Why:**
- First run could span thousands of commits — would blow context limits
- No baseline to compare against — the `agents.md` was just created by the developer
- Sets a clean starting point for future delta processing

**Token-guard for large diffs:** Deferred to future work. Since the system runs at least weekly, deltas should be manageable. A `max_diff_chars` config is noted as scope for enhancement.

### 3.9 Script Runner over FastAPI

**Decision:** Run as a Python script, not a web service.

**Why:**
- POC stage — FastAPI adds auth, error handling, async lifecycle overhead
- Scheduled via cron / Task Scheduler / GitHub Actions
- The sub-graph is a pure function: `build_doc_updater_subgraph(llm) → compiled_graph` — wrapping it in FastAPI later is ~20 lines

**When to reconsider:** When multiple users need concurrent access or webhook-triggered runs.

### 3.10 Excluding `agents.md` from Diffs via Git Pathspec

**Decision:** Use `-- . ':!agents.md'` in all git commands to exclude the agents file from analysis.

**Alternatives considered:**
- Prompt the LLM to ignore agents.md changes → unreliable, wastes tokens
- Filter commits by author → complex, our commit may not be the latest
- Post-process the diff → adds code, still processes unnecessary data

**Why pathspec:** Pure git solution — zero LLM cost, zero ambiguity, applied at the data source. The LLM never sees agents.md changes in the context.

### 3.11 LangChain PromptTemplate over f-strings

**Decision:** Use `PromptTemplate` with `.partial()` and `.format()` for all prompts.

**Why:**
- Variables are explicit and named (`{current_content}`, `{context}`, `{grade_feedback}`)
- `.partial()` enables filling some variables early (grade feedback) and others late (content)
- IDE support for template variables
- Consistent with LangChain ecosystem patterns

### 3.12 Deterministic Diff/Stage over LLM Tool-Calling

**Decision:** PR creator's `BuildContextNode` calls `git_diff` and `stage_files` directly instead of via LLM tool-calling.

**Why:**
- These are two deterministic operations — no reasoning needed
- LLM adds zero value: it always makes the same two calls with the same arguments
- Eliminates 1 LLM call + `ToolNode` + routing loop per run
- Simpler graph: linear `build_context → generate_pr_draft` instead of `prepare_pr_params ⇄ pr_tool_node → generate_pr_draft`

**Trade-off:** If future sources need LLM reasoning to decide *what* to diff (e.g., selective file analysis), this would need to change. Current use case is always "diff everything, stage filtered files."

### 3.13 Auto-Detecting Default Branch over Hardcoded Config

**Decision:** `get_default_branch(directory)` auto-detects from `git symbolic-ref refs/remotes/origin/HEAD`, with env override fallback.

**Why:**
- Different repos use different default branches (`main` vs `master`)
- Hardcoding `DEFAULT_BRANCH=master` broke repos using `main`
- `git symbolic-ref` is the authoritative source — set by GitHub/remote during clone
- Env var override (`DEFAULT_BRANCH`) still available for edge cases

**Where used:**
- `pull_latest` — switches to default branch before pulling
- `clone_or_pull` — checks out default branch on existing repos
- `execute_pr` — switches to default branch before/after feature branch creation

### 3.14 Feature Branch Cleanup in ExecutePR

**Decision:** `ExecutePRNode` switches to default branch, deletes existing local feature branch, creates fresh branch, and switches back after PR.

**Why:**
- Previous runs leave the repo on a feature branch (e.g., `feature/add-flask-app-docs`)
- Next run's `git checkout -b feature/...` fails because branch already exists locally
- Switching back to default branch after PR ensures clean state for next run

**Sequence:**
1. `git checkout main` (default branch)
2. `git branch -D feature/...` (delete if exists)
3. `git checkout -b feature/...` → commit → push
4. `gh pr create ...`
5. `git checkout main` (switch back)

### 3.15 PR URL in State over Message Parsing

**Decision:** Store `pr_url` as a dedicated `PRState` field, not buried in message content.

**Why:**
- The tool wrapper needs to surface the PR URL prominently to the main LLM
- Parsing URLs from message text is fragile
- State field is explicit, typed, and directly readable: `result.get("pr_url", "")`

### 3.16 GitHub CLI (`gh`) with Full-Path Resolution

**Decision:** Use `shutil.which("gh")` with hardcoded fallback path for the `create_pr` tool.

**Why:**
- `gh pr create` is the only external CLI dependency (not a Python package)
- The agent process may be started before `gh` is installed, inheriting a stale `PATH`
- `shutil.which("gh")` resolves dynamically at call time; fallback to `C:\Program Files\GitHub CLI\gh.exe` handles Windows edge cases
- `GH_TOKEN` env var is set from `GITHUB_TOKEN` — no OAuth/browser login needed

**Dockerization consideration:**
- The `gh` CLI must be installed in the Docker image (`apt-get install gh` or `winget`)
- `GH_TOKEN` must be passed as an env var to the container
- The hardcoded Windows fallback path won't exist in Linux containers — `shutil.which("gh")` handles this, but ensure `gh` is on `PATH` in the image
- Alternative: replace `gh` CLI with direct GitHub REST API calls (`requests` + PAT header) to eliminate the external dependency entirely

### 3.17 Error Handling — Full Context, No Truncation

**Decisions:**

1. **`run_git` includes stdout on failure** — Git commands like `git commit` report errors on stdout (not stderr). `run_git` falls back to `result.stdout` when `result.stderr` is empty, so error messages like "nothing to commit, working tree clean" are captured.

2. **No plan detail truncation** — `update_plan_from_tool_result` stores the full tool result content in `plan[step]["detail"]`, not truncated. The `llm_node` halt handler also displays the full error without truncation.

3. **Failure analyzer output surfaced** — When `plan_halted=True`, `llm_node` searches messages for the `FailureAnalyzerNode` analysis and includes it alongside the raw error. Previously, the analysis was computed but never displayed.

4. **Execute PR results first** — `ExecutePRNode` message puts `✅/❌` results before the draft details (branch, title, body). This ensures the important status is visible even in long messages.

5. **Full tracebacks** — All `ExecutePRNode` exceptions include `traceback.format_exc()` in both the state message and log output, covering branch creation, PR creation, and default branch switching.

---

## 4. File Structure

```
AI/
├── main.py                          # Main graph: LLM loop, plan tracking, tool routing
├── constants.py                     # GITHUB_ORG, GROUND_PLAN_TEMPLATE, SYSTEM_PROMPT
├── utils.py                         # Logging (log_step), plan formatting, system prompt builder
├── checkpoint_cli.py                # CLI to manage SQLite checkpoints
├── cleanup_branches.py              # CLI to delete all non-default branches (local + remote)
├── checkpoints.db                   # SQLite DB (auto-created)
├── .env                             # Environment config (tokens, model, filters, branch)
├── mcp_tools/
│   ├── __init__.py                  # FILE_TOOLS list, BASE_DIR
│   ├── file_tools.py                # create_file, write_file, update_file, read_file
│   └── git_tools.py                 # run_git, get_default_branch, git_diff, stage_files, create_branch, create_pr, clone_or_pull
├── subgraphs/
│   ├── __init__.py                  # make_subgraph_tools(), @tool wrappers, async bridge
│   ├── shared/
│   │   ├── checkpoint_store.py      # CheckpointStore (SQLite3 KV, case-insensitive keys) — shared across sub-graphs
│   │   └── failure_analyzer.py      # FailureAnalyzerNode (reusable LLM error analysis)
│   ├── repo_checkout/
│   │   ├── config.py                # CheckoutState, MAX_RETRIES
│   │   ├── main.py                  # build_checkout_subgraph(), routing
│   │   └── nodes/                   # PrepareCheckout, CheckoutRepo, PullLatest, ResetRepo
│   ├── doc_updater/
│   │   ├── config.py                # DocUpdaterState, MAX_GRADE_ITERATIONS
│   │   ├── main.py                  # build_doc_updater_subgraph(), routing
│   │   ├── context_builder.py       # ContextBuilder (fluent builder for LLM context)
│   │   ├── doc_models.py            # All models + result dataclasses
│   │   └── nodes/                   # BuildContext, GenerateUpdate, GradeUpdate, WriteUpdate
│   └── pr_creator/
│       ├── config.py                # PRState, MAX_GRADE_ITERATIONS, PROMPTS_CONTENT
│       ├── main.py                  # build_pr_subgraph(), routing
│       ├── context_builder.py       # PRContextBuilder (fluent builder for PR context)
│       ├── pr_creator.py            # Legacy re-export file (backward compatibility)
│       ├── pr_models.py             # PRDraft, PRGrade, CriterionScore
│       ├── pr_prompts.md            # Editable PR validation rules / system prompts
│       └── nodes/                   # PrepareWorkflowParams, BuildContext, GeneratePRDraft, GradeDraft, ExecutePR, SaveCheckpoint
└── .github/agents/
    ├── meta_agent.agent.md          # This file
    └── learnings.md                 # Trial & error log — debugging lessons, LLM pitfalls
```

---

## 5. Models Summary

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `DocUpdateDraft` | LLM output for agents.md update | `updated_content`, `change_summary` |
| `DocUpdateGrade` | LLM grading of update quality | 4× `CriterionScore` + `overall_feedback`. Passes ≥ 3.5 |
| `PRDraft` | LLM output for PR creation | `branch_name`, `commit_message`, `pr_title`, `pr_body` |
| `PRGrade` | LLM grading of PR quality | 5× `CriterionScore` + `overall_feedback`. Passes ≥ 3.0 |
| `BuildContextResult` | Node result (dataclass) | Factories: `.error()`, `.first_run()`, `.no_changes()`, `.success()` |
| `GenerateUpdateResult` | Node result (dataclass) | Factories: `.error()`, `.success()` |
| `GradeUpdateResult` | Node result (dataclass) | Factories: `.error()`, `.no_draft()`, `.success()` |

---

## 6. Design Patterns

| Pattern | Where | Why |
|---------|-------|-----|
| **Builder** | `ContextBuilder`, `PRContextBuilder` | Fluent assembly of multi-source LLM context |
| **Static Factory** | All `*Result` dataclasses | Consistent, named constructors per outcome |
| **Graph Factory** | `make_graph()`, `build_*_subgraph()` | Configurable graph compilation |
| **Adapter/Wrapper** | `make_subgraph_tools()` | Sub-graphs → `@tool` functions |
| **Strategy** | Routing functions | Encapsulated branching logic |
| **Decorator** | `@require_github_token` | Cross-cutting auth validation |
| **Callable Class** | All node classes | Constructor-injected dependencies |
| **Key Normalization** | `CheckpointStore._normalize_key()` | Case-insensitive, trimmed repo name lookups |

---

## 7. Utility Functions (`utils.py`)

All nodes and sub-graphs use centralized helpers from `utils.py` for consistent behavior.

### Logging

| Function | Signature | Purpose |
|----------|-----------|---------|
| `log_step` | `(tag: str, message: str, icon: str = "")` | Consistent prefixed logging across all nodes/sub-graphs. Output: `  [tag] 📋 message` |
| `log_tool_call` | `(tool_call: dict)` | Logs a single LLM-issued tool call: `  📞 Tool call: name(args)` |
| `log_tool_calls` | `(response)` | Logs all tool calls from an LLM response (calls `log_tool_call` per call) |

**Convention:** Every node file defines a module-level `_TAG` constant (e.g., `_TAG = "pr_creator"`, `_TAG = "doc_updater"`) and passes it to `log_step`. This ensures all log output is traceable to its source sub-graph.

### Plan Helpers

| Function | Purpose |
|----------|---------|
| `format_plan(plan)` | Renders plan as human-readable status string with icons |
| `update_plan_from_tool_result(plan, messages)` | Maps latest ToolMessage to plan step, marks done/failed |
| `detect_ground_command(messages)` | Parses `Ground <repo>` from latest HumanMessage, initializes plan |
| `build_system_prompt(plan)` | Builds full system prompt via `PromptTemplate`, injecting plan context |

---

## 8. Learnings Reference

Debugging lessons, LLM behavior pitfalls, and trial-and-error findings are tracked in a dedicated file:

➡️ **[learnings.md](learnings.md)**

This separates "what we built and why" (this document) from "what broke and how we fixed it" (learnings).

---

## 9. Future Work

- **Token-guard large diffs** — `max_diff_chars` config with chunking/sliding window for 50+ commit deltas
- **Jira context** — `ContextBuilder.add_jira_context()` to fetch linked stories per commit
- **PR context** — `ContextBuilder.add_pr_context()` to fetch PR descriptions that originated commits
- **FastAPI wrapper** — For webhook-triggered or multi-user concurrent runs
- **Branch naming convention** — `feature/<jira_id>_<target_branch>_<name>` per company policy
- **Headless script runner** — `run_doc_updater.py` for scheduled batch processing across multiple repos
- **SQLAlchemy migration** — If multiple tables or shared DB required

