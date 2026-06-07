# Learnings — Trial & Error Log

> Hard-won lessons from building and debugging the AI Agent system.
> Each entry documents a real issue, the investigation, and the fix.
> Last updated: April 29, 2026

---

## 1. Claude via Vertex AI Drops Large Fields in Structured Output (Tool Calling)

**Date:** April 29, 2026
**Component:** `doc_updater` → `GenerateUpdateNode`
**Symptom:**

```
generate_update ❌ LLM failed: 1 validation error for DocUpdateDraft
updated_content
  Field required [type=missing, input_value={'change_summary': 'Gener...'}, input_type=dict]
```

The LLM consistently returned only the shorter `change_summary` field and omitted `updated_content` entirely. This happened on every attempt (2/2 retries exhausted), resulting in no draft being written.

**Root cause:**

`llm.with_structured_output(DocUpdateDraft)` uses **tool calling** under the hood. LangChain translates the Pydantic model into a tool schema with two parameters:
- `updated_content` — requires generating a potentially large markdown document (especially from scratch when `agents.md` is empty)
- `change_summary` — a short 1-2 sentence string

Claude via Vertex AI generates tool call parameters as JSON. When one field requires very large content (generating full documentation from scratch for an empty `agents.md`), the model generates the shorter field and **skips the longer one entirely**. The resulting dict `{'change_summary': '...'}` fails Pydantic validation because `updated_content` is required.

**What didn't work:**
1. ❌ **Stronger prompts** — Adding "CRITICAL: you MUST return both fields", "REQUIRED", "never omit it" to system prompt, user prompt, and Pydantic field descriptions. The LLM still omitted the field because this is a tool-calling behavior issue, not a prompt comprehension issue.
2. ❌ **Clearing `__pycache__`** — Ensured updated `.py` files were used, but the issue persisted because the root cause was LLM behavior, not stale bytecode.

**What worked:**

Added a **fallback strategy** in `GenerateUpdateNode`:

```
Primary path:  structured_llm.invoke() (tool calling with DocUpdateDraft)
    ↓ on failure
Fallback path: raw_llm.invoke() (plain text) → summary_llm.invoke() (lightweight structured call)
```

1. **Try structured output first** — works when `agents.md` has existing content and updates are small
2. **On failure, fall back to plain-text generation** — bypasses tool calling entirely; the LLM generates markdown content as free-form text (much more reliable for large outputs)
3. **Extract summary separately** — a lightweight single-field structured call (`_ChangeSummary`) that always succeeds because it's a short string
4. **Manually construct `DocUpdateDraft`** — combine the plain-text content + extracted summary

**Key insight:** LLMs are significantly more reliable at generating large content as free-form text than as a parameter value inside a tool call JSON structure. The tool-calling format constrains the model's output in ways that cause field omission for large values.

**Files changed:**
- `subgraphs/doc_updater/nodes/generate_update.py` — Added `_raw_llm`, `_summary_llm`, `_fallback_generate()`, `_extract_summary()`, `_ChangeSummary` model
- `subgraphs/doc_updater/doc_models.py` — Enhanced `DocUpdateDraft.updated_content` field description (supplementary, not the fix)

**Design pattern:** This is the **Circuit Breaker / Fallback** pattern — try the preferred path, and on repeated failure, switch to a degraded but reliable alternative. Common in production LLM systems.

---

## 2. First Run Produces Empty agents.md — No Content to Analyze

**Date:** April 27, 2026
**Component:** `doc_updater` → `BuildContextNode`
**Symptom:** On the very first run for a repo, the system checkpoints HEAD and skips analysis, leaving `agents.md` empty.

**Root cause:** By design (see Design Decision §3.8). First run could span thousands of commits — would blow context limits. No baseline to compare against.

**Consequence for downstream:** When the *second* run triggers `GenerateUpdateNode`, the current `agents.md` is empty, so the LLM must generate documentation from scratch. This is the exact scenario that triggers Learning #1 above — the LLM needs to produce large `updated_content` via tool calling and fails.

**Lesson:** Design decisions have cascading effects. The "first run = checkpoint only" decision is correct for safety, but it means the second run always hits the "generate from scratch" path, which must be robust.

---

## Template for New Entries

```markdown
## N. Title

**Date:** YYYY-MM-DD
**Component:** `subsystem` → `NodeName`
**Symptom:** What you observed (error messages, unexpected behavior).

**Root cause:** Why it happened.

**What didn't work:** (optional) Approaches tried that failed and why.

**What worked:** The fix and why it works.

**Key insight:** The generalizable lesson.

**Files changed:** List of modified files.
```

