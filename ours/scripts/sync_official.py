"""Populate or verify the official EasyEDA repositories at their locked commits outside the skill discovery tree."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.dont_write_bytecode = True
from verify_pcb_plus import parse_lock

ROOT = Path(__file__).resolve().parents[2]
LEXICAL_ROOT = Path(os.path.abspath(__file__)).parents[2]


def official_dir(explicit=None, root=ROOT):
    value = explicit or os.environ.get("PCB_PLUS_OFFICIAL_DIR")
    if value:
        return Path(value).expanduser().absolute()
    parent = root.parent
    if any(parent.is_relative_to(p) for p in protected_skill_roots()):
        parent = Path.home() / ".cache"
    return parent / ".pcb-plus-official"


def protected_skill_roots():
    return [
        LEXICAL_ROOT,
        Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser().resolve() / "skills",
        ROOT,
        *(Path.home() / p for p in (".agents/skills", ".codex/skills", ".gemini/config", ".claude/skills")),
    ]


def paths_overlap(a: Path, b: Path) -> bool:
    return a == b or a.is_relative_to(b) or b.is_relative_to(a)


def git(repo, *args):
    result = subprocess.run(["git", "--no-optional-locks", "-C", str(repo), *args],
                            capture_output=True, text=True, errors="replace")
    if result.returncode:
        raise ValueError(result.stderr.strip() or "git command failed")
    return result.stdout.strip()


def checkout(repo, revision, check_only):
    if repo.resolve() != repo:
        raise ValueError("redirected checkout path")
    if not (repo / ".git").exists():
        if check_only:
            raise ValueError("missing repository")
        if repo.exists() and any(repo.iterdir()):
            raise ValueError("destination is not an empty directory")
        repo.mkdir(parents=True, exist_ok=True)
        git(repo, "init")
    if Path(git(repo, "rev-parse", "--show-toplevel")).resolve() != repo:
        raise ValueError("unexpected repository root")
    if git(repo, "status", "--porcelain"):
        raise ValueError("dirty checkout")
    # An interrupted first fetch can leave an initialized repository without HEAD.
    head = git(repo, "rev-parse", "--revs-only", "HEAD")
    if head != revision and not check_only:
        url = f"https://github.com/easyeda/{repo.name}.git"
        if "origin" not in git(repo, "remote").splitlines():
            git(repo, "remote", "add", "origin", url)
        if git(repo, "config", "--get", "remote.origin.url") != url:
            raise ValueError("unexpected origin URL")
        git(repo, "fetch", "--depth", "1", "origin", revision)
        if git(repo, "rev-parse", "FETCH_HEAD") != revision:
            raise ValueError("unexpected fetched revision")
        git(repo, "checkout", "--detach", "FETCH_HEAD")
        return checkout(repo, revision, True)
    if head != revision:
        raise ValueError(f"expected {revision}, found {head or 'unborn HEAD'}")
    return head


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify locally without fetching")
    parser.add_argument("--official-dir", help="external vendor cache directory (default: ../.pcb-plus-official)")
    args = parser.parse_args()
    rows = {}
    try:
        cache = official_dir(args.official_dir).resolve()
        for guarded in protected_skill_roots():
            if paths_overlap(cache, guarded.resolve(strict=False)) or paths_overlap(cache, guarded):
                raise ValueError(f"official cache overlaps skill discovery directory: {guarded}")
        if not args.check:
            cache.mkdir(parents=True, exist_ok=True)
        locks = parse_lock((ROOT / "ours/official.lock").read_bytes())
        for name, revision in locks.items():
            try:
                if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name):
                    raise ValueError("invalid repository name")
                head = checkout(cache / name, revision, args.check)
                rows[name] = {"ok": True, "head": head}
            except (ValueError, OSError) as exc:
                rows[name] = {"ok": False, "error": str(exc)}
        report = {"ok": all(r["ok"] for r in rows.values()), "official_dir": str(cache), "repositories": rows}
    except (ValueError, OSError) as exc:
        report = {"ok": False, "error": str(exc)}
    print(json.dumps(report))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
