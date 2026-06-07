"""
Sub-graph: PR Creator (legacy file — kept for reference).
─────────────────────
All logic has been moved to the modular structure:
- config.py        — state, helpers, env patterns
- pr_models.py     — Pydantic models (PRDraft, PRGrade)
- pr_prompts.md    — editable system prompts / validation rules
- context_builder.py   — PRContextBuilder (fluent builder for LLM context)
- main.py          — graph assembly, edge routing, build_pr_subgraph()
- nodes/
    prepare_workflow_params.py — resolve repo_name, HEAD commit, directory
    build_context.py           — deterministic diff, stage, assemble context
    generate_pr_draft.py       — LLM-generated structured PR draft
    grade_draft.py             — LLM-graded PR quality
    execute_pr.py              — create branch, commit, push, open PR
    save_checkpoint.py         — persist latest commit to checkpoint store

Import from the package instead:
    from subgraphs.pr_creator import build_pr_subgraph, PRState
"""

# Re-export for backward compatibility
from subgraphs.pr_creator.main import build_pr_subgraph  # noqa: F401
from subgraphs.pr_creator.config import PRState  # noqa: F401
