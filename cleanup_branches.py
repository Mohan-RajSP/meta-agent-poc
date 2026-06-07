"""
Cleanup Branches — deletes all local and remote feature branches for a repo.

Usage:
    python cleanup_branches.py <repo_name>
    python cleanup_branches.py langchain
    python cleanup_branches.py ztna-ui-setup-mfe

Keeps only the default branch (auto-detected). Deletes everything else
from both local and origin.
"""

import os
import subprocess
import sys


def run_git(args: list[str], cwd: str) -> str:
    """Run a git command and return stdout. Raises RuntimeError on failure."""
    result = subprocess.run(
        ["git"] + args,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if result.returncode != 0:
        error = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"git {' '.join(args)} failed: {error}")
    return result.stdout.strip()


def get_default_branch(directory: str) -> str:
    """Detect default branch from remote HEAD."""
    try:
        ref = run_git(["symbolic-ref", "refs/remotes/origin/HEAD"], cwd=directory)
        return ref.split("/")[-1]
    except RuntimeError:
        return "main"


def cleanup_branches(repo_name: str) -> None:
    """Delete all non-default branches (local + remote) for the given repo."""
    workspace = os.environ.get("GIT_WORKSPACE_DIR", os.getcwd())
    repo_dir = os.path.join(workspace, repo_name)

    if not os.path.isdir(os.path.join(repo_dir, ".git")):
        print(f"❌ Not a git repo: {repo_dir}")
        sys.exit(1)

    default = get_default_branch(repo_dir)
    print(f"📂 Repo: {repo_dir}")
    print(f"🔒 Default branch: {default}")

    # Ensure we're on the default branch
    try:
        run_git(["checkout", default], cwd=repo_dir)
    except RuntimeError as e:
        print(f"❌ Cannot switch to '{default}': {e}")
        sys.exit(1)

    # Fetch and prune stale remote refs
    run_git(["fetch", "--all", "--prune"], cwd=repo_dir)

    # ── Delete local branches ─────────────────────────────────────────
    local_raw = run_git(["branch", "--format=%(refname:short)"], cwd=repo_dir)
    local_branches = [b.strip() for b in local_raw.splitlines() if b.strip() and b.strip() != default]

    if local_branches:
        print(f"\n🗑️  Deleting {len(local_branches)} local branch(es):")
        for branch in local_branches:
            try:
                run_git(["branch", "-D", branch], cwd=repo_dir)
                print(f"   ✅ {branch}")
            except RuntimeError as e:
                print(f"   ❌ {branch}: {e}")
    else:
        print("\n✅ No local branches to delete.")

    # ── Delete remote branches ────────────────────────────────────────
    remote_raw = run_git(["branch", "-r", "--format=%(refname:short)"], cwd=repo_dir)
    remote_branches = []
    for ref in remote_raw.splitlines():
        ref = ref.strip()
        if not ref or ref == f"origin/{default}" or ref == "origin/HEAD":
            continue
        # Extract branch name after "origin/"
        if ref.startswith("origin/"):
            remote_branches.append(ref[len("origin/"):])

    if remote_branches:
        print(f"\n🗑️  Deleting {len(remote_branches)} remote branch(es):")
        for branch in remote_branches:
            try:
                run_git(["push", "origin", "--delete", branch], cwd=repo_dir)
                print(f"   ✅ origin/{branch}")
            except RuntimeError as e:
                print(f"   ❌ origin/{branch}: {e}")
    else:
        print("✅ No remote branches to delete.")

    # ── Verify ────────────────────────────────────────────────────────
    run_git(["fetch", "--prune"], cwd=repo_dir)
    remaining = run_git(["branch", "-a"], cwd=repo_dir)
    print(f"\n📋 Remaining branches:\n{remaining}")
    print("\n✅ Cleanup complete.")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    cleanup_branches(sys.argv[1])

