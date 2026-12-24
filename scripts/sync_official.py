"""Populate or verify the required official EasyEDA sub-skills outside the skill discovery tree."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.dont_write_bytecode = True
from verify_pcb_plus import OFFICIAL_SUBSKILL_ENTRIES, inspect_official_subskill

ROOT = Path(__file__).resolve().parents[1]
LEXICAL_ROOT = Path(os.path.abspath(__file__)).parents[1]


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


def ensure_repo(cache: Path, name: str, entry_rel: str, check_only: bool):
    repo = cache / name
    if check_only:
        info = inspect_official_subskill(name, cache)
        return {"ok": True, "entry": entry_rel, "path": info["path"]}
    url = f"https://github.com/easyeda/{name}.git"
    if not repo.exists():
        result = subprocess.run(
            ["git", "--no-optional-locks", "clone", "--depth", "1", url, str(repo)],
            capture_output=True, text=True, errors="replace",
        )
        if result.returncode:
            raise ValueError(result.stderr.strip() or "git clone failed")
    elif (repo / ".git").exists() and not git(repo, "status", "--porcelain"):
        if "origin" in git(repo, "remote").splitlines():
            subprocess.run(
                ["git", "--no-optional-locks", "-C", str(repo), "pull", "--ff-only"],
                capture_output=True, text=True, errors="replace",
            )
    info = inspect_official_subskill(name, cache)
    return {"ok": True, "entry": entry_rel, "path": info["path"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify required official skills exist locally")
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
        for name, entry_rel in OFFICIAL_SUBSKILL_ENTRIES.items():
            try:
                if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name):
                    raise ValueError("invalid repository name")
                rows[name] = ensure_repo(cache, name, entry_rel, args.check)
            except (ValueError, OSError) as exc:
                rows[name] = {"ok": False, "error": str(exc)}
        report = {"ok": all(r["ok"] for r in rows.values()), "official_dir": str(cache), "repositories": rows}
    except (ValueError, OSError) as exc:
        report = {"ok": False, "error": str(exc)}
    print(json.dumps(report))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
