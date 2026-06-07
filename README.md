# 🤖 AI Agent — Autonomous Repository Documentation Manager

A **LangGraph-based AI agent** powered by Claude (via Google Vertex AI) that automates repository documentation management. The system follows a modular sub-graph architecture where each workflow (checkout, doc update, PR creation) is an independent, compiled graph exposed to the main LLM as a callable tool.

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

## Table of Contents

- [Overview](#overview)
- [Getting Started](#getting-started)
- [Main Agent Flow](#main-agent-flow)
- [Sub-Agent Flows](#sub-agent-flows)
  - [Repo Checkout](#1-repo-checkout-sub-agent)
  - [Doc Updater](#2-doc-updater-sub-agent)
  - [PR Creator](#3-pr-creator-sub-agent)
- [Client Modes](#client-modes)
  - [Chatbot Client (Interactive)](#chatbot-client-interactive---mainpy)
  - [Script Client (Headless Batch)](#script-client-headless-batch---meta_clientpy)
- [Ground Workflow (End-to-End)](#ground-workflow-end-to-end)
- [Future Scope](#future-scope)

---

## Overview

**Primary workflow ("Ground"):** Given a repo name, the agent checks it out, analyzes recent commits, updates `agents.md` using LLM-generated content with quality grading, and raises a PR — all autonomously.

### Key Capabilities

| Capability | Description |
|------------|-------------|
| **Repository Checkout** | Clone or pull repos with PAT authentication, auto-retry, and default branch detection |
| **Doc Analysis & Update** | Checkpoint-based delta detection, consolidated diff analysis, LLM-generated content with quality grading |
| **PR Creation** | Auto-generated branch names, commit messages, PR descriptions — all graded for quality |
| **Flexible Invocation** | Use as an interactive chatbot or a headless batch script |

### Tech Stack

- **LLM:** Claude (Anthropic) via Google Vertex AI
- **Orchestration:** LangGraph (state machines with conditional routing)
- **Tools Integration:** LangChain tools, MCP (Model Context Protocol) for GitHub
- **Checkpoint Store:** SQLite3 (stdlib, zero dependencies)
- **PR Creation:** GitHub CLI (`gh`)
- **Config:** `.env` file with `python-dotenv`

---

## Getting Started

### Prerequisites

- Python 3.12+
- Google Cloud credentials configured (`gcloud auth application-default login`)
- GitHub Personal Access Token (PAT) in `.env`
- GitHub CLI (`gh`) installed and on PATH
- Node.js (for MCP GitHub server)

### Installation

```bash
pip install -r requirements.txt
```

### Environment Variables (`.env`)

```env
GCP_PROJECT=your-gcp-project
GCP_LOCATION=us-east5
CLAUDE_MODEL=claude-sonnet-4-20250514
GITHUB_TOKEN=ghp_xxxxx
GITHUB_ORG=your-org
# Optional
DEFAULT_BRANCH=main
```

---

## Main Agent Flow

The main agent (`main.py`) is a LangGraph state machine that orchestrates all interactions:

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

### Components

| Component | Responsibility |
|-----------|---------------|
| **`llm_node`** | Builds a dynamic system prompt (injecting current plan status when a Ground workflow is active), invokes the LLM, and returns the response. Hard-stops on `plan_halted`. |
| **`tool_node`** | LangGraph `ToolNode` — executes any tool the LLM calls (file tools, MCP tools, or sub-graph wrappers). |
| **`plan_update_node`** | Maps tool results to plan steps, marks done/failed. On failure, invokes `FailureAnalyzerNode` and halts. |

### State

| Field | Type | Behavior |
|-------|------|----------|
| `messages` | `list` | Append-only conversation history |
| `plan` | `list[dict]` | Last-write-wins plan tracking (step name, tool, status, detail) |
| `plan_halted` | `bool` | Code-level guardrail — prevents LLM from continuing after a failure |

### Available Tools

All tools are unified and available to the LLM simultaneously:

- **File operations:** `create_file`, `write_file`, `read_file`, `update_file`
- **GitHub (MCP):** Repository, issue, and PR operations via Model Context Protocol
- **Sub-agent tools:** `checkout_repo`, `update_agents_md`, `create_pr` (each backed by a full sub-graph)

The LLM can use any tool at any time — it is **not limited** to the Ground workflow. For example, a user can say "just checkout repo X" and only `checkout_repo` will be called.

---

## Sub-Agent Flows

Each sub-agent is a compiled LangGraph sub-graph, wrapped as a `@tool` function via `make_subgraph_tools()`. The main LLM sees them as regular tools — no special routing needed.

> **Async Bridge:** Sub-graphs are async, but tools are sync. A `ThreadPoolExecutor` with a fresh event loop bridges the gap (isolated in `subgraphs/__init__.py`).

---

### 1. Repo Checkout Sub-Agent

**Tool name:** `checkout_repo`
**Purpose:** Clone a git repository (or pull latest if already cloned). Idempotent.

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

#### Nodes

| Node | Description |
|------|-------------|
| **`PrepareCheckoutNode`** | Validates inputs, builds authenticated URL with PAT, resolves target directory |
| **`CheckoutRepoNode`** | Runs `git clone` (or detects existing repo). Increments retry counter on failure |
| **`PullLatestNode`** | Auto-detects default branch via `git symbolic-ref`, runs `git pull --ff-only` |
| **`ResetRepoNode`** | Resets repo to clean state (used before retry) |
| **`FailureAnalyzerNode`** | LLM-based error analysis — explains what went wrong and suggests fixes |

#### Key Behaviors

- **Idempotent:** If the repo is already cloned, switches to default branch and pulls latest
- **Auto-detect default branch:** Uses `git symbolic-ref refs/remotes/origin/HEAD` with env override fallback
- **Max 2 retries** with failure analysis on exhaustion

---

### 2. Doc Updater Sub-Agent

**Tool name:** `update_agents_md`
**Purpose:** Analyze recent commits and generate/update `agents.md` in a repository.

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

#### Nodes

| Node | Description |
|------|-------------|
| **`BuildContextNode`** | Checkpoint-based delta detection via SQLite. Uses `ContextBuilder` to assemble git log + diff stat + code diff |
| **`GenerateUpdateNode`** | LLM structured output (`DocUpdateDraft`) — generates updated `agents.md` content |
| **`GradeUpdateNode`** | LLM structured output (`DocUpdateGrade`) — scores across 4 criteria (accuracy, completeness, clarity, preservation). Pass threshold: ≥ 3.5/5.0 |
| **`WriteUpdateNode`** | Persists the updated `agents.md` to disk |

#### ContextBuilder (Fluent Builder Pattern)

```python
ContextBuilder(directory, repo_name, store)
    .add_commit_messages()
    .add_diff_stat()
    .add_code_diff()
    .build()
# Convenience:
ContextBuilder(...).add_git_context().build()
```

#### Key Behaviors

- **First run:** Checkpoints HEAD and skips analysis (no baseline to compare against)
- **Consolidated diff:** `git diff <from>..<to>` in one shot — single LLM call for the **net effect**
- **Excludes `agents.md`** from diffs via git pathspec (`-- . ':!agents.md'`)
- **Max 2 grade iterations** (POC — minimize LLM cost)

#### Grading Criteria

| Criterion | What it Measures |
|-----------|-----------------|
| Accuracy | Do the documented changes match the actual code diff? |
| Completeness | Are all significant changes captured? |
| Clarity | Is the writing clear and well-structured? |
| Preservation | Is existing content that's still valid preserved? |

---

### 3. PR Creator Sub-Agent

**Tool name:** `create_pr`
**Purpose:** Diff local changes, generate PR metadata, grade quality, create branch + PR on GitHub.

```mermaid
graph TD
    S([START]) --> PW[prepare_workflow_params]
    PW --> BC[build_context]
    BC --> GP[generate_pr_draft]
    GP --> GD[grade_draft]
    GD --> R{grade_route}
    R -->|"approved (≥ 3.0)"| EP[execute_pr]
    R -->|"max iterations (3)"| EP
    R -->|"not approved, retries left"| GP
    EP --> SC[save_checkpoint]
    SC --> E([END])
```

#### Nodes

| Node | Description |
|------|-------------|
| **`PrepareWorkflowParametersNode`** | Resolves `repo_name` from directory, `latest_commit_from_repo` from HEAD |
| **`BuildContextNode`** | Deterministic (no LLM): runs `git diff`, stages files via `PRContextBuilder` |
| **`GeneratePRDraftNode`** | LLM structured output (`PRDraft`) — branch name, commit message, PR title, PR body |
| **`GradeDraftNode`** | 5-criteria grading (clarity, completeness, branch name, commit message, PR body). Pass threshold: ≥ 3.0/5.0 |
| **`ExecutePRNode`** | Switches to default branch → deletes leftover feature branch → creates new branch → commits → pushes → `gh pr create` → switches back |
| **`SaveCheckpointNode`** | Persists latest SHA after successful PR |

#### PRContextBuilder (Fluent Builder Pattern)

```python
PRContextBuilder(directory=dir)
    .add_diff()
    .add_staged_files()
    .add_validation_rules()
    .add_grade_feedback()
    .build()
# Convenience:
PRContextBuilder(directory=dir).add_pr_context().build()
```

#### Key Behaviors

- **Deterministic context building:** No LLM call for diff/staging — these are always the same operations
- **Feature branch cleanup:** Deletes existing local feature branch before re-creating (handles re-runs)
- **PR URL in state:** Stored as a dedicated `PRState` field, not parsed from messages
- **Max 3 grade iterations** (PRs are more public-facing)
- **GitHub CLI:** Uses `gh pr create` with `shutil.which("gh")` resolution + Windows fallback

---

### Error Handling — Failure Analyzer Flow

The `FailureAnalyzerNode` is a shared, reusable component that uses the LLM to analyze errors and suggest fixes. It operates at two levels:

#### Level 1 — Within Repo Checkout (Dedicated Graph Node)

The checkout sub-graph has `FailureAnalyzerNode` as a first-class graph node, invoked when preparation fails or retries are exhausted:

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

#### Level 2 — Main Graph Plan Tracking (Catches All Sub-Graph Failures)

The `plan_update_node` in the main graph monitors every tool execution. When any sub-graph tool (checkout, doc update, or PR creation) returns a failure, it invokes `FailureAnalyzerNode` and halts the entire plan:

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

#### Error Propagation by Sub-Graph

| Sub-graph | Internal Error Handling | Escalation to Main Graph |
|-----------|------------------------|--------------------------|
| **Repo Checkout** | `FailureAnalyzerNode` as graph node (2 retries → analyze → END) | Tool returns error message → `plan_update_node` detects failure → halts |
| **Doc Updater** | `GenerateUpdateNode` fallback (structured → plain text). Result dataclasses with `.error()` factories set `last_error` | Tool returns error/skip message → `plan_update_node` marks step |
| **PR Creator** | `ExecutePRNode` captures full tracebacks. Grade loop retries up to 3× | Tool returns error message → `plan_update_node` detects failure → halts |

---

## Client Modes

The agent supports two client modes for different use cases:

### Chatbot Client (Interactive) — `main.py`

An interactive REPL loop where you chat with the agent in real-time.

```bash
python main.py
```

```
LangGraph Agent — File Tools + MCP + Sub-agents (Claude on Vertex AI)
Type 'exit' to quit.  Use 'Ground <repo>' to start grounding.

You: Ground ztna-ui-setup-mfe
Claude: 📋 **Current Plan:**
  1. ⏳ Checkout repository
  2. ⬚ Analyze & update agents.md
  3. ⬚ Apply changes & raise PR
...

You: read the file agents.md in the ztna-ui-setup-mfe directory
Claude: Here is the content of agents.md...

You: exit
Goodbye!
```

**When to use:**
- Development and debugging
- Ad-hoc queries (read files, check repos, ask questions)
- Exploratory work — use any tool interactively
- Testing individual sub-agents in isolation

**Features:**
- Full conversation history preserved across turns
- Plan state carries over between messages
- Can mix Ground workflows with ad-hoc tool usage
- `Ctrl+C` graceful shutdown

---

### Script Client (Headless Batch) — `meta_client.py`

A headless batch runner that executes the Ground workflow across multiple repositories sequentially.

```bash
python meta_client.py
```

**Configure repos in the script:**
```python
REPOS = [
    "ztna-ui-setup-mfe",
    "my-other-repo",
]
```

**Output:**
- Console output in real-time
- Full log written to `runs/YYYY-MM-DD_HHMMSS.md`
- Summary table at the end:

```
| Repo               | Status    | Duration | Notes                                |
|--------------------|-----------|----------|--------------------------------------|
| ztna-ui-setup-mfe  | ✅ success | 45.2s    | Updated agents.md with 3 new changes |
| my-other-repo      | ❌ failed  | 12.1s    | No GitHub token configured           |

**Total:** 2 repos, 1 passed, 1 failed, 57.3s total
```

**When to use:**
- Scheduled runs (cron, Task Scheduler, GitHub Actions)
- Processing multiple repositories in bulk
- CI/CD pipelines
- Audit trail — every run is logged as a markdown file

**Features:**
- `TeeWriter` — duplicates all output to both console and log file
- Per-repo isolation — each repo gets a fresh `Ground <repo>` invocation
- Summary table with status, duration, and notes
- Exception handling — one repo failure doesn't stop the batch

---

## Ground Workflow (End-to-End)

When a user says `Ground <repo_name>`, the main agent executes a **3-step plan**. Each step invokes a sub-graph as an opaque tool — the main graph only sees the result:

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

| Step | Name | Tool | What Happens |
|------|------|------|--------------|
| 1 | Checkout repository | `checkout_repo` | Clones or pulls the repo, returns the directory path |
| 2 | Analyze & update agents.md | `update_agents_md` | Fetches commit delta, builds context, generates + grades update, writes to disk |
| 3 | Apply changes & raise PR | `create_pr` | Diffs changes, generates + grades PR metadata, creates branch + PR on GitHub |

The plan is injected into the system prompt so the LLM is aware of progress at every step. Strict plan rules enforce:
- Execute **only** the next pending step using its mapped tool
- **Stop** on failure — do not attempt workarounds
- **Skip** step 3 if step 2 produced no changes (first run)

---

## Future Scope

### 1. In-Memory Database for the Main Agent

Replace the current `list`-based conversation history with an **in-memory database** (e.g., SQLite `:memory:` or Redis) for the main agent's state management.

**Motivation:**
- Current `conversation_history` is a plain Python list — lost on process restart
- An in-memory store enables **session persistence**, **conversation replay**, and **multi-turn context windowing**
- LangGraph supports checkpointer backends (e.g., `MemorySaver`, `SqliteSaver`) that can be plugged directly into `graph.compile(checkpointer=...)`
- Enables resuming interrupted Ground workflows from the last successful step instead of restarting

**Impact:**
- Main graph compilation changes from `graph.compile()` to `graph.compile(checkpointer=MemorySaver())`
- State snapshots saved after every node execution
- `meta_client.py` can resume failed repos without re-cloning

---

### 2. LangChain DeepAgent and SubAgent Architecture

Migrate from the current `@tool`-wrapped sub-graphs to LangChain's **DeepAgent** and **SubAgent** primitives for richer orchestration.

**Motivation:**
- Current sub-graphs are invoked as opaque tool calls — the main agent cannot introspect or steer mid-execution
- LangChain's `SubAgent` provides first-class nested agent support with shared memory, delegation, and reporting
- `DeepAgent` enables multi-level hierarchies: a planning agent delegates to specialist sub-agents (checkout, doc update, PR), each with their own tool sets and reasoning loops
- Native support for **inter-agent communication** — e.g., the doc updater can ask the checkout agent to refresh the repo mid-analysis

**Impact:**
- Replace `make_subgraph_tools()` with `SubAgent` registrations
- Main agent becomes a `DeepAgent` that delegates to sub-agents with structured handoff
- Sub-agents retain independent graphs but gain shared state access and bidirectional messaging

---

### 3. Human-in-the-Loop (Controlled by Flag)

Add an **opt-in human approval gate** at critical points in the workflow, controlled by an environment variable.

**Motivation:**
- The agent currently runs fully autonomously — no opportunity to review before changes are pushed
- High-risk actions (PR creation, `agents.md` overwrite) benefit from human review
- A flag-based approach keeps automation as the default while allowing oversight when needed

**Configuration:**
```env
# .env
HUMAN_IN_THE_LOOP=true   # Enable human approval gates
```

**Approval points:**
| Gate | When | What the User Sees |
|------|------|-------------------|
| Doc update review | After `GradeUpdateNode`, before `WriteUpdateNode` | Generated `agents.md` content + grade scores |
| PR review | After `GradeDraftNode`, before `ExecutePRNode` | Branch name, commit message, PR title, PR body |

**Implementation approach:**
- LangGraph's `interrupt()` / `Command(resume=...)` mechanism for pausing graph execution and waiting for user input
- When `HUMAN_IN_THE_LOOP=false` (default), the interrupt nodes are skipped — fully autonomous as today
- When `true`, the graph pauses at approval points, surfaces the pending content to the user, and waits for `approve` / `reject` / `edit` input
- In `meta_client.py` (batch mode), human-in-the-loop would log the pending content and auto-approve (or skip repos requiring review)

---

### 4. Optimizing LLM Call Count by Skipping Quality Grading

Add an option to **bypass the generate → grade → retry loop** and accept first-pass LLM output directly.

**Motivation:**
- Each grading cycle adds 1-2 LLM calls per sub-graph (grade + potential regenerate)
- For high-frequency scheduled runs with small deltas, the grading overhead may not be justified
- First-pass output is often 70-80% quality — acceptable for internal documentation updates

**Configuration:**
```env
# .env
SKIP_GRADING=true         # Skip quality grading loops
```

**Impact on LLM calls per Ground run:**

| Phase | With Grading | Without Grading | Savings |
|-------|-------------|-----------------|---------|
| Doc updater | 2-3 calls (generate + grade + optional retry) | 1 call (generate only) | 1-2 calls |
| PR creator | 2-4 calls (generate + grade + up to 2 retries) | 1 call (generate only) | 1-3 calls |
| **Total per Ground** | **4-7 LLM calls** | **2 LLM calls** | **50-70% reduction** |

**Implementation approach:**
- Add a `SKIP_GRADING` env var read in `config.py` of each sub-graph
- In the routing functions (`grade_route`), when `SKIP_GRADING=true`, always route directly to the write/execute node — bypassing the grade node entirely
- The grade node is still in the graph (no structural change) but never reached via routing
- Quality metrics (grade scores) will not be available in the tool output — the response will indicate grading was skipped

---

### 5. Additional Future Enhancements

| Enhancement | Description |
|-------------|-------------|
| **Token-guard for large diffs** | `max_diff_chars` config with chunking/sliding window for 50+ commit deltas |
| **Jira context integration** | `ContextBuilder.add_jira_context()` to fetch linked stories per commit |
| **PR description context** | `ContextBuilder.add_pr_context()` to fetch PR descriptions that originated commits |
| **FastAPI wrapper** | Web service for webhook-triggered or multi-user concurrent runs |
| **Docker support** | Containerized deployment with `gh` CLI and all dependencies |
| **Branch naming convention** | `feature/<jira_id>_<target_branch>_<name>` per company policy |
| **SQLAlchemy migration** | If the project grows to need multiple tables, foreign keys, or shared Postgres |

---

## Project Structure

```
AI/
├── main.py                          # Main graph: LLM loop, plan tracking, tool routing
├── meta_client.py                   # Headless batch runner for Ground workflow
├── constants.py                     # GITHUB_ORG, GROUND_PLAN_TEMPLATE, SYSTEM_PROMPT
├── utils.py                         # Logging, plan formatting, system prompt builder
├── requirements.txt                 # Python dependencies
├── checkpoint_cli.py                # CLI to manage SQLite checkpoints
├── cleanup_branches.py              # CLI to delete all non-default branches
├── checkpoints.db                   # SQLite DB (auto-created)
├── .env                             # Environment config
├── runs/                            # Batch run logs (markdown)
├── mcp_tools/
│   ├── __init__.py                  # FILE_TOOLS list, BASE_DIR
│   ├── file_tools.py                # create_file, write_file, update_file, read_file
│   └── git_tools.py                 # run_git, git_diff, stage_files, clone_or_pull, create_pr
└── subgraphs/
    ├── __init__.py                  # make_subgraph_tools(), @tool wrappers, async bridge
    ├── shared/
    │   ├── checkpoint_store.py      # CheckpointStore (SQLite3 KV)
    │   └── failure_analyzer.py      # FailureAnalyzerNode (reusable LLM error analysis)
    ├── repo_checkout/
    │   ├── config.py                # CheckoutState, MAX_RETRIES
    │   ├── main.py                  # build_checkout_subgraph(), routing
    │   └── nodes/                   # PrepareCheckout, CheckoutRepo, PullLatest, ResetRepo
    ├── doc_updater/
    │   ├── config.py                # DocUpdaterState, MAX_GRADE_ITERATIONS
    │   ├── main.py                  # build_doc_updater_subgraph(), routing
    │   ├── context_builder.py       # ContextBuilder (fluent builder)
    │   ├── doc_models.py            # DocUpdateDraft, DocUpdateGrade, result dataclasses
    │   └── nodes/                   # BuildContext, GenerateUpdate, GradeUpdate, WriteUpdate
    └── pr_creator/
        ├── config.py                # PRState, MAX_GRADE_ITERATIONS
        ├── main.py                  # build_pr_subgraph(), routing
        ├── context_builder.py       # PRContextBuilder (fluent builder)
        ├── pr_models.py             # PRDraft, PRGrade, CriterionScore
        ├── pr_prompts.md            # Editable PR validation rules
        └── nodes/                   # PrepareWorkflowParams, BuildContext, GeneratePRDraft, GradeDraft, ExecutePR, SaveCheckpoint
```

---

## License

Internal use only.

