"""Version working copies for checks and IDE source views using the standard library."""
import hashlib
import json
import os
import subprocess
from pathlib import Path

SKIP = {'.git', '__pycache__', 'target', 'node_modules', '.venv', '.pytest_cache', '.ruff_cache'}


def revision(root: Path) -> str:

    head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=root, capture_output=True, timeout=10).stdout
    listing = subprocess.run(['git', 'ls-files', '-co', '--exclude-standard', '-z'], cwd=root,
                             capture_output=True, timeout=10)
    paths = [root / os.fsdecode(p) for p in listing.stdout.split(b'\0') if p] if listing.returncode == 0 else root.rglob('*')
    marks = []
    for path in paths:
        if any(p in SKIP for p in path.relative_to(root).parts) or not path.is_file():
            continue
        stat = path.stat()
        marks.append((str(path.relative_to(root)), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
    return hashlib.sha256(head + json.dumps(sorted(set(marks))).encode()).hexdigest()


def worktree_roots(configured):
    """Expand explicit checkout roots only, never a repository enclosing a workspace."""
    out = {p.resolve() for p in configured if p.is_dir()}
    for root in list(out):
        marker = root / ".git"
        if marker.is_symlink() or not marker.exists():
            continue
        try:
            listing = subprocess.run(
                ["git", "worktree", "list", "--porcelain", "-z"], cwd=root,
                capture_output=True, timeout=10, check=True,
            )
            linked = {
                Path(os.fsdecode(field.removeprefix(b"worktree "))).resolve()
                for field in listing.stdout.split(b"\0") if field.startswith(b"worktree ")
            }
        except (OSError, subprocess.SubprocessError, RuntimeError):
            continue
        if root in linked:
            out.update(p for p in linked if p.is_dir())
    return sorted(out)
