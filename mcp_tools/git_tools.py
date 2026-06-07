"""
Git tools — helpers, env-based file filters, and LangChain @tool functions.
"""

import functools
import os
import subprocess

from langchain_core.tools import tool


# ── PAT validation decorator ───────────────────────────────────────────────────
def require_github_token(fn):
    """Decorator that validates GITHUB_TOKEN is set before any git @tool runs.

    Raises RuntimeError with a clear, actionable message so the failure
    analyzer can report it back to the user without retries.
    """
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        if not os.environ.get("GITHUB_TOKEN", ""):
            raise RuntimeError(
                "GITHUB_TOKEN environment variable is not set or is empty. "
                "PAT-based authentication is required for all git operations. "
                "Please set GITHUB_TOKEN to a valid Personal Access Token and restart."
            )
        return fn(*args, **kwargs)
    return wrapper


# ── Environment-based include/exclude patterns ─────────────────────────────────
PR_INCLUDE_PATTERNS = [
    p.strip()
    for p in os.environ.get("PR_INCLUDE_PATTERNS", "").split(",")
    if p.strip()
]
PR_EXCLUDE_PATTERNS = [
    p.strip()
    for p in os.environ.get("PR_EXCLUDE_PATTERNS", ".env,*.secret,*.key,*.pem,*.credentials").split(",")
    if p.strip()
]

# Default branch to checkout before pulling (configurable via env, auto-detected if empty)
DEFAULT_BRANCH = os.environ.get("DEFAULT_BRANCH", "").strip()


# ── Git helpers ────────────────────────────────────────────────────────────────


# Environment overrides that disable *all* interactive credential helpers
# (Git Credential Manager, OAuth browser flow, etc.).  We rely exclusively on
# the PAT token embedded in the HTTPS URL.
# Disable OAuth/SSH authentication to Github
_GIT_ENV = {
    **os.environ,
    "GCM_INTERACTIVE": "never",                 # Git Credential Manager v2
    "GIT_TERMINAL_PROMPT": "0",                 # no terminal prompts at all
    "GIT_ASKPASS": "",                          # disable askpass helpers
    "SSH_ASKPASS": "",                          # disable SSH askpass too
}


def run_git(args: list[str], cwd: str) -> str:
    """Run a git command and return stdout. Raises RuntimeError on failure."""
    result = subprocess.run(
        ["git"] + args,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        env=_GIT_ENV,
    )
    if result.returncode != 0:
        error = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"git {' '.join(args)} failed: {error}")
    return result.stdout.strip()


def get_default_branch(directory: str) -> str:
    """Detect the default branch for a repo.

    Checks (in order):
        1. DEFAULT_BRANCH env var (if set)
        2. git symbolic-ref refs/remotes/origin/HEAD (remote default)
        3. Falls back to 'main'

    Args:
        directory: Absolute path to the git repository.

    Returns:
        Branch name string (e.g. 'main' or 'master').
    """
    if DEFAULT_BRANCH:
        return DEFAULT_BRANCH
    try:
        ref = run_git(["symbolic-ref", "refs/remotes/origin/HEAD"], cwd=directory)
        # Returns e.g. "refs/remotes/origin/main" → extract "main"
        return ref.split("/")[-1]
    except RuntimeError:
        return "master"


def _matches_any(filepath: str, patterns: list[str]) -> bool:
    """Check if filepath matches any of the given glob-like patterns."""
    from fnmatch import fnmatch
    return any(fnmatch(filepath, p) or fnmatch(os.path.basename(filepath), p) for p in patterns)


def filter_files(files: list[str]) -> list[str]:
    """Apply include/exclude filters from env vars."""
    filtered = files
    if PR_INCLUDE_PATTERNS:
        filtered = [f for f in filtered if _matches_any(f, PR_INCLUDE_PATTERNS)]
    if PR_EXCLUDE_PATTERNS:
        filtered = [f for f in filtered if not _matches_any(f, PR_EXCLUDE_PATTERNS)]
    return filtered


# ── LangChain tools ────────────────────────────────────────────────────────────
@tool
@require_github_token
def git_diff(directory: str) -> str:
    """Run git diff on the given directory and return the diff output.

    Args:
        directory: Absolute path to the git repository directory.

    Returns:
        The git diff output as a string.
    """
    staged = run_git(["diff", "--cached", "--stat"], cwd=directory)
    unstaged = run_git(["diff", "--stat"], cwd=directory)
    full_diff = run_git(["diff"], cwd=directory)
    untracked = run_git(["ls-files", "--others", "--exclude-standard"], cwd=directory)

    parts = []
    if staged:
        parts.append(f"=== Staged changes ===\n{staged}")
    if unstaged:
        parts.append(f"=== Unstaged changes ===\n{unstaged}")
    if untracked:
        parts.append(f"=== Untracked files ===\n{untracked}")
    if full_diff:
        parts.append(f"=== Full diff ===\n{full_diff}")

    return "\n\n".join(parts) if parts else "No changes detected."


@tool
@require_github_token
def stage_files(directory: str) -> str:
    """Stage all modified and untracked files that pass the include/exclude filters.

    Args:
        directory: Absolute path to the git repository directory.

    Returns:
        A summary of staged files.
    """
    modified_raw = run_git(["diff", "--name-only"], cwd=directory)
    modified = modified_raw.splitlines() if modified_raw else []

    untracked_raw = run_git(["ls-files", "--others", "--exclude-standard"], cwd=directory)
    untracked = untracked_raw.splitlines() if untracked_raw else []

    all_files = list(set(modified + untracked))
    filtered = filter_files(all_files)

    if not filtered:
        return "No files to stage after applying include/exclude filters."

    for f in filtered:
        run_git(["add", f], cwd=directory)

    excluded = set(all_files) - set(filtered)
    msg = f"Staged {len(filtered)} file(s): {filtered}"
    if excluded:
        msg += f"\nExcluded {len(excluded)} file(s): {list(excluded)}"
    return msg


@tool
@require_github_token
def create_branch(
    directory: str,
    branch_name: str,
    commit_message: str,
) -> str:
    """Create a new branch, commit staged changes, and push to origin.

    Args:
        directory:      Absolute path to the git repository directory.
        branch_name:    Branch name, e.g. 'feature/add-login-validation'.
        commit_message: The commit message for staged changes.

    Returns:
        A status message indicating success or failure.
    """
    run_git(["checkout", "-b", branch_name], cwd=directory)
    run_git(["commit", "-m", commit_message], cwd=directory)
    run_git(["push", "-u", "origin", branch_name], cwd=directory)
    return f"Branch '{branch_name}' created, committed, and pushed to origin."


@tool
@require_github_token
def create_pr(
    directory: str,
    branch_name: str,
    pr_title: str,
    pr_body: str,
    base_branch: str = "main",
) -> str:
    """Create a pull request on GitHub using the GitHub CLI (gh).

    Args:
        directory:      Absolute path to the git repository directory.
        branch_name:    The head branch for the PR.
        pr_title:       Title for the pull request.
        pr_body:        Description body for the pull request.
        base_branch:    The base branch to merge into. Defaults to 'main'.

    Returns:
        The PR URL or an error message.
    """
    # gh CLI uses GH_TOKEN env var for PAT authentication (no OAuth needed)
    # Use full path on Windows — the agent process may not have gh on PATH
    import shutil
    gh_cmd = shutil.which("gh") or r"C:\Program Files\GitHub CLI\gh.exe"
    gh_env = {**os.environ, "GH_TOKEN": os.environ.get("GITHUB_TOKEN", "")}
    result = subprocess.run(
        [gh_cmd, "pr", "create",
         "--title", pr_title,
         "--body", pr_body,
         "--base", base_branch,
         "--head", branch_name],
        cwd=directory,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        env=gh_env,
    )
    if result.returncode != 0:
        return f"Error creating PR: {result.stderr.strip()}"
    return f"PR created successfully: {result.stdout.strip()}"


# ── Workspace buffer directory ─────────────────────────────────────────────────
WORKSPACE_DIR = os.environ.get("GIT_WORKSPACE_DIR", os.getcwd())


def is_git_repo(path: str) -> bool:
    """Check if a directory is already a git repository."""
    git_dir = os.path.join(path, ".git")
    return os.path.isdir(git_dir)


def normalize_remote_url(url: str) -> str:
    """Strip embedded credentials and trailing suffixes for reliable remote comparison."""
    import re
    bare = re.sub(r"https://[^@]+@", "https://", url)
    return bare.rstrip("/").removesuffix(".git")


def repo_name_from_url(repo_url: str) -> str:
    """Extract repository name from a git URL (e.g. 'my-repo' from 'https://github.com/org/my-repo.git')."""
    name = repo_url.rstrip("/").rsplit("/", 1)[-1]
    if name.endswith(".git"):
        name = name[:-4]
    return name


@tool
@require_github_token
def clone_or_pull(
    repo_url: str,
    directory: str = "",
    branch: str = "",
) -> str:
    """Idempotent repo checkout: clones if not present, pulls if already cloned.

    Expects repo_url to already contain credentials if needed (e.g. PAT in
    the HTTPS URL).  This tool does NOT build or modify the URL.

    Args:
        repo_url:  The ready-to-use git remote URL.
        directory: Absolute path where the repo should live.
                   If empty, defaults to WORKSPACE_DIR/repo_name.
        branch:    Branch to checkout. If empty, uses the remote default.

    Returns:
        Status message describing what happened.
    """
    repo_name = repo_name_from_url(repo_url)
    target = directory or os.path.join(WORKSPACE_DIR, repo_name)

    # ── Already cloned? ──────────────────────────────────────────────────
    if is_git_repo(target):
        # Verify the remote matches (strip embedded credentials for comparison)
        try:
            current_remote = run_git(["remote", "get-url", "origin"], cwd=target)
        except RuntimeError:
            current_remote = ""

        if normalize_remote_url(current_remote) != normalize_remote_url(repo_url):
            return (
                f"Directory '{target}' exists but points to a different remote. "
                f"Expected {normalize_remote_url(repo_url)}. Skipping."
            )

        # Update remote URL so fetch/pull use current credentials
        try:
            run_git(["remote", "set-url", "origin", repo_url], cwd=target)
        except RuntimeError:
            pass

        # Fetch + pull latest
        run_git(["fetch", "--all", "--prune"], cwd=target)
        checkout_branch = branch or get_default_branch(target)
        try:
            run_git(["checkout", checkout_branch], cwd=target)
        except RuntimeError:
            # Branch might be remote-only
            run_git(["checkout", "-b", checkout_branch, f"origin/{checkout_branch}"], cwd=target)
        run_git(["pull", "origin", checkout_branch, "--ff-only"], cwd=target)

        current_branch = run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=target)
        commit = run_git(["rev-parse", "--short", "HEAD"], cwd=target)
        return (
            f"Repo already cloned at '{target}'. "
            f"Pulled latest on branch '{current_branch}' (commit {commit})."
        )

    # ── Fresh clone ──────────────────────────────────────────────────────
    os.makedirs(target, exist_ok=True)
    clone_args = ["clone", repo_url, target]
    if branch:
        clone_args = ["clone", "--branch", branch, repo_url, target]

    # Clone into parent — git clone creates the dir
    run_git(clone_args, cwd=os.path.dirname(target) or ".")

    current_branch = run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=target)
    commit = run_git(["rev-parse", "--short", "HEAD"], cwd=target)
    return (
        f"Cloned repo into '{target}'. "
        f"Branch '{current_branch}' at commit {commit}."
    )


GIT_TOOLS = [git_diff, stage_files, create_branch, create_pr]
CHECKOUT_TOOLS = [clone_or_pull]

