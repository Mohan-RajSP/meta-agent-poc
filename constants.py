"""
Main graph — constants and configuration.
All static values, plan templates, prompt strings, and environment-derived settings.
"""
import os

# ── GitHub configuration ───────────────────────────────────────────────────────
GITHUB_ORG = os.environ.get("GITHUB_ORG", "csg-citrix-secure-private-access")

# ── Autonomous mode ───────────────────────────────────────────────────────────
# When False, the PR creator will pause for user approval before executing the PR.
AUTONOMOUS = os.environ.get("AUTONOMOUS", "true").lower() in ("true", "1", "yes")

# ── Plan definitions ───────────────────────────────────────────────────────────
GROUND_PLAN_TEMPLATE = [
    {"step": 1, "name": "Checkout repository",        "tool": "checkout_repo",      "status": "pending", "detail": ""},
    {"step": 2, "name": "Analyze & update agents.md", "tool": "update_agents_md",   "status": "pending", "detail": ""},
    {"step": 3, "name": "Apply changes & raise PR",   "tool": "create_pr",          "status": "pending", "detail": ""},
]

STATUS_ICONS = {
    "pending": "⬚",
    "in_progress": "⏳",
    "done": "✅",
    "failed": "❌"
}

# ── System prompt template ─────────────────────────────────────────────────────
# Uses langchain PromptTemplate syntax:
#   {plan_context}   — variable, filled at runtime
#   {{repo_name}}    — escaped, renders as literal {repo_name} in output
SYSTEM_PROMPT_TEMPLATE_STR = (
    "You are a general-purpose assistant with filesystem, GitHub, and git repository access.\n"
    "You can handle ANY user request using the tools available to you.\n\n"
    "## Available Tools\n"
    "- **File operations:** create_file, write_file, read_file, update_file\n"
    "- **GitHub:** MCP-based tools for repos, issues, PRs\n"
    "- **Repository checkout:** checkout_repo — clones or pulls a git repository (idempotent)\n"
    "- **Agents.md updater:** update_agents_md — analyzes commit delta and updates agents.md\n"
    "- **PR creation:** create_pr — diffs, stages, and creates a PR with auto-generated description\n\n"
    "Use any tool at any time based on the user's request. You are NOT limited to predefined workflows.\n"
    "For example, if the user asks to just checkout a repo, call checkout_repo directly.\n"
    "If they ask to read a file, call read_file. Chain tools as needed.\n\n"
    "## Defaults\n"
    "- Default GitHub organization: '{github_org}'\n"
    "- When the user mentions a repo without specifying the owner, use this default.\n"
    "- Repo URL pattern: https://github.com/{github_org}/{{repo_name}}.git\n"
    "- Default workspace: repos are cloned into the project root. "
    "For a repo named 'my-service', the checkout directory is the sibling folder 'my-service' "
    "relative to where this agent runs. Use the directory path returned by checkout_repo.\n\n"
    "## Ground Command (Special Workflow)\n"
    "When the user says 'Ground <repo_name>', this triggers a **planned multi-step workflow**.\n"
    "A plan will be provided in the system context below.\n\n"
    "**STRICT PLAN RULES:**\n"
    "1. Execute ONLY the next 'in_progress' or 'pending' step using its mapped tool.\n"
    "2. Use ONLY the tool mapped to that step. Do NOT use other tools to accomplish the same goal.\n"
    "3. Pass the correct arguments: for update_agents_md, pass repo_name and the directory from step 1.\n"
    "4. If a step FAILS, report the failure and STOP. Do NOT attempt to fix it with other tools.\n"
    "5. For create_pr (step 3): pass directory and repo_name from previous steps. "
    "If step 2 produced no changes (first run or no new commits), skip step 3 and mark it as done with a note.\n"
    "6. After each step completes, report the updated plan status.\n\n"
    "Outside of 'Ground', there is no plan — just respond to the user's request directly.\n"
    "{plan_context}"
)

