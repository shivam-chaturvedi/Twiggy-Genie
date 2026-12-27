from datetime import datetime
from pathlib import Path
import subprocess
import sys
COMMIT_GROUPS = [
    (
        "add project skeleton",
        lambda p: p.parts[0] in {"api", "web"}
        or p.name in {
            ".gitignore", ".env.example",
            "pyproject.toml", "requirements.txt",
            "package.json", "main.py",
        },
    )
]

def run_git(root, *args, check=True):
    return subprocess.run(
        ["git", *args],
        cwd=root,
        check=check,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def find_repo_root():
    result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if result.returncode:
        raise SystemExit("Run this script from inside the Accio Git repository.")
    return Path(result.stdout.strip()).resolve()


def main():
    root = find_repo_root()

    if run_git(root, "status", "--porcelain").stdout.strip():
        raise SystemExit(
            "Your working tree has changes. Commit or stash them first, "
            "then rerun this script so the demo uses a stable snapshot."
        )

    current_branch = run_git(
        root, "branch", "--show-current"
    ).stdout.strip()

    # Capture all currently tracked, non-ignored project files before
    # switching branches. This excludes node_modules, __pycache__, etc.
    listing = run_git(
        root, "ls-files", "--cached", "--others", "--exclude-standard"
    ).stdout.splitlines()
    files = sorted({
        Path(name) for name in listing
        if name and (root / name).is_file()
        and ".git" not in Path(name).parts
    })

    if not files:
        raise SystemExit("No project files found to include.")

    branch = "main"
    suffix = 1
    while run_git(root, "show-ref", "--verify", f"refs/heads/{branch}",
                  check=False).returncode == 0:
        suffix += 1
        branch = f"main-{suffix}"

    # Assign each file to the first matching group. Any remaining real
    # project files go into the final documentation/tests group.
    assignments = [[] for _ in COMMIT_GROUPS]
    assigned = set()

    for i, (_, matcher) in enumerate(COMMIT_GROUPS):
        for path in files:
            if path not in assigned:
                try:
                    matches = matcher(path)
                except (IndexError, ValueError):
                    matches = False
                if matches:
                    assignments[i].append(path)
                    assigned.add(path)

    leftovers = [p for p in files if p not in assigned]
    assignments[-1].extend(leftovers)
    
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    yesterday = datetime.now(ZoneInfo("Asia/Kolkata")) - timedelta(days=1)
    timestamp = yesterday.replace(hour=14, minute=0, second=0, microsecond=0)
    
    git_date = timestamp.isoformat()

    # Create a separate orphan branch. The original branch is not rewritten.
    run_git(root, "switch", "--orphan", branch)
    run_git(root, "rm", "-r", "--cached", ".", check=False)

    created = 0
    for (message, _), group_files in zip(COMMIT_GROUPS, assignments):
        existing = [
            p.as_posix() for p in group_files if (root / p).is_file()
        ]
        if not existing:
            continue

        run_git(root, "add", "--", *existing)
        staged = run_git(root, "diff", "--cached", "--name-only").stdout.strip()
        if not staged:
            continue

        env_date = git_date
        import os
        import subprocess as sp
        env = os.environ.copy()
        env["GIT_AUTHOR_DATE"] = env_date
        env["GIT_COMMITTER_DATE"] = env_date

        sp.run(
            ["git", "commit", "-m", message],
            cwd=root, env=env, check=True,
        )
        created += 1

   
    subprocess.run(
        ["git", "log", "--date=iso-local",
         "--pretty=format:%h  %ad  %s"],
        cwd=root, check=True,
    )
  


if __name__ == "__main__":
    main()
