"""Offline PCB Plus evidence checks. All distances are mm except native copper primitives (mil)."""
import argparse
import csv
import io
import json
import math
import os
import stat
from math import dist, isfinite, radians, tan
from heapq import heappop, heappush
import re
import subprocess
import sys
import unicodedata
from collections import Counter, defaultdict
from typing import NamedTuple
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from urllib.parse import urlsplit


def require(condition, message):
    if not condition:
        raise ValueError(message)


def finite(value):
    require(type(value) in (int, float) and math.isfinite(value), "invalid finite number")
    return value


def decode_json(raw):
    return json.loads(raw, parse_float=lambda s: finite(float(s)), parse_constant=lambda _: finite(float("nan")))


def read_json(path):
    return decode_json(Path(path).read_bytes())


def safe_output(path, suffix):
    target = Path(path).absolute()
    require(target.suffix.lower() == suffix and not target.exists() and not target.is_symlink(),
            "output must be a new " + suffix + " file")
    for parent in target.resolve().parents:
        require(parent.suffix.lower() not in PROJECT_TYPES, "output inside project directory")
        try:
            parent.stat()
        except FileNotFoundError:
            continue
        with os.scandir(parent) as entries:
            require(not any(Path(e.name).suffix.lower() in PROJECT_TYPES for e in entries),
                    "output inside project directory")
    return target


PROJECT_TYPES = {".eprj2", ".eprj3", ".epro", ".epro2"}
STEPS = {
    "3": ("器件与工程库冻结", "可以开始：库冻结", "请确认库冻结清单"),
    "4": ("原理图绘制 + ERC 自检", "可以开始：原理图绘制", "转入第 5 步审查"),
    "5": ("原理图审查与签核", "可以开始：原理图审查", "请确认原理图"),
    "6": ("板框与机械锁定", "可以开始：板框机械", "请确认板框机械"),
    "7": ("分区摆件与整板布局评审", "可以开始：摆件", "请确认这一区摆件 / 请确认布局"),
    "8": ("规则驱动布线 + 铺铜 + DRC", "可以开始：布线", "请确认 PCB"),
    "9": ("投板资料导出与 DFM 终审", "可以开始：投板资料", "请确认制造文件"),
}


SKILL_ROOT = Path(__file__).resolve().parents[1]
OFFICIAL_SUBSKILL_ENTRIES = {
    "easyeda-api-skill": "SKILL.md",
    "easyeda-cli-skill": "SKILL.md",
    "easyeda-client-cli": "cli-for-ai.md",
    "easyeda-enhanced-schematic-skill": "SKILL.md",
    "easyeda-eprj3-skill": "SKILL.md",
    "easyeda-format-skill": "skill_zh-cn/SKILL.md",
    "easyeda-schematic-review-skill": "SKILL.md",
    "eext-run-api-gateway": "README.md",
    "extension-dev-skill": "SKILL.md",
    "spice-model-skill": "SKILL.md",
}


def resolve_official_cache(explicit=None, root=SKILL_ROOT):
    value = explicit or os.environ.get("PCB_PLUS_OFFICIAL_DIR")
    if value:
        return Path(value).expanduser().resolve()
    parent = root.parent
    protected = [
        root,
        Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser().resolve() / "skills",
        *((Path.home() / p).resolve(strict=False) for p in (".agents/skills", ".codex/skills", ".gemini/config", ".claude/skills")),
    ]
    if any(parent.resolve(strict=False).is_relative_to(p) for p in protected):
        parent = Path.home() / ".cache"
    return (parent / ".pcb-plus-official").resolve()


def parse_skill_frontmatter(raw):
    text = raw.decode("utf-8-sig")
    meta = {}
    if text.startswith("---"):
        parts = text.split("\n---", 1)
        if len(parts) == 2:
            for line in parts[0].splitlines()[1:]:
                m = re.match(r"^\s*(name|version)\s*:\s*['\"]?([^'\"#\r\n]+?)['\"]?\s*$", line)
                if m and m[1] not in meta:
                    meta[m[1]] = m[2].strip()
    return meta, text


def inspect_official_subskill(repo_name, official_cache):
    require(repo_name in OFFICIAL_SUBSKILL_ENTRIES, f"unknown_official_subskill: {repo_name}")
    entry_rel = OFFICIAL_SUBSKILL_ENTRIES[repo_name]
    repo_dir = Path(official_cache) / repo_name
    require(repo_dir.exists() and not repo_dir.is_symlink() and repo_dir.is_dir(),
            f"missing_official_subskill_dir: {repo_dir}")
    repo_dir = repo_dir.resolve()
    skill_file = repo_dir / entry_rel
    require(skill_file.exists() and not skill_file.is_symlink() and skill_file.is_file()
            and skill_file.resolve() == skill_file,
            f"missing_official_subskill: {skill_file}")
    raw = skill_file.read_bytes()
    require(bool(raw.strip()), f"empty_official_subskill: {skill_file}")
    meta, _ = parse_skill_frontmatter(raw)
    return {
        "skill": repo_name,
        "entry": entry_rel,
        "path": str(skill_file),
        "version": meta.get("version", ""),
        "name": meta.get("name", repo_name),
    }


STAGE_OFFICIAL_SUBSKILLS = {
    "3": ("easyeda-api-skill", "easyeda-cli-skill", "easyeda-client-cli",
          "easyeda-eprj3-skill", "easyeda-format-skill", "eext-run-api-gateway", "extension-dev-skill"),
    "4": ("easyeda-enhanced-schematic-skill", "easyeda-api-skill", "easyeda-cli-skill",
          "easyeda-client-cli", "easyeda-eprj3-skill", "easyeda-format-skill",
          "eext-run-api-gateway", "spice-model-skill"),
    "5": ("easyeda-schematic-review-skill", "easyeda-eprj3-skill", "spice-model-skill"),
    "6": ("easyeda-api-skill", "easyeda-cli-skill", "easyeda-client-cli",
          "easyeda-eprj3-skill", "eext-run-api-gateway", "extension-dev-skill"),
    "7": ("easyeda-api-skill", "easyeda-cli-skill", "easyeda-client-cli",
          "easyeda-eprj3-skill", "eext-run-api-gateway", "extension-dev-skill"),
    "8": ("easyeda-api-skill", "easyeda-cli-skill", "easyeda-client-cli",
          "easyeda-eprj3-skill", "eext-run-api-gateway", "extension-dev-skill"),
    "9": ("easyeda-api-skill", "easyeda-cli-skill", "easyeda-client-cli",
          "easyeda-eprj3-skill", "eext-run-api-gateway", "extension-dev-skill"),
}


def check_official(a):
    cache = resolve_official_cache(getattr(a, "official_dir", None))
    stage = getattr(a, "stage", None)
    names = STAGE_OFFICIAL_SUBSKILLS[stage] if stage else tuple(OFFICIAL_SUBSKILL_ENTRIES)
    skills = {}
    missing = []
    for name in names:
        try:
            skills[name] = inspect_official_subskill(name, cache)
        except (ValueError, OSError) as exc:
            missing.append({"skill": name, "error": str(exc)})
    return {
        "ok": not missing,
        "official_dir": str(cache),
        **({"stage": stage} if stage else {}),
        "skills": skills,
        "missing": missing,
    }


def unwrap_subskill_record(raw, repo_name="easyeda-enhanced-schematic-skill"):
    if not isinstance(raw, dict):
        return None
    if isinstance(raw.get("subskills"), dict) and repo_name in raw["subskills"]:
        return raw["subskills"][repo_name]
    if repo_name in raw and isinstance(raw[repo_name], dict):
        return raw[repo_name]
    if any(k in raw for k in ("path", "version", "sha256", "execution")):
        return raw
    return None


def validate_stage4_subskill_record(raw, spec):
    record = unwrap_subskill_record(raw, spec["skill"])
    if record is None:
        return spec
    require(isinstance(record, dict), "stage_4_subskill_record_invalid")
    rec_path = record.get("path")
    if rec_path is not None:
        require(isinstance(rec_path, str) and rec_path.strip(), "stage_4_subskill_path_missing")
        require(Path(rec_path).expanduser().resolve() == Path(spec["path"]).resolve(),
                f"stage_4_subskill_path_mismatch: expected {spec['path']}")
    execution = record.get("execution")
    if execution is not None:
        require(isinstance(execution, dict) and bool(execution), "stage_4_subskill_execution_missing")
        require(execution.get("fanout_offset_units") == 10, "stage_4_subskill_offset_must_be_10")
        require(clean_line(execution.get("channel")), "stage_4_subskill_channel_required")
        require(execution.get("power_symbol") in ("NetFlag:Power", "netflag:Power", "Power")
                and execution.get("ground_symbol") in ("NetFlag:Ground", "netflag:Ground", "Ground")
                and execution.get("signal_symbol") in (
                    "NetLabel:same-page;NetPort:cross-page",
                    "same-page:NetLabel;cross-page:NetPort"),
                "stage_4_subskill_symbol_policy_invalid")
        if "script_path" in execution and execution["script_path"] is not None:
            script_path = Path(str(execution["script_path"])).expanduser().resolve(strict=True)
            require(script_path.is_file(), "stage_4_subskill_script_missing")
    return dict(spec, **({"execution": execution} if execution is not None else {}))


def clean_line(value):
    return (isinstance(value,str) and value and value == value.strip()
            and len(value.splitlines()) == 1
            and all(unicodedata.category(ch) not in {"Cc","Cf","Zl","Zp"} for ch in value))


def is_eprj3_dir(path):
    if not path.is_dir():
        return False
    if path.suffix.lower() == ".eprj3":
        return True
    eprj3_files = [f for f in path.iterdir() if f.is_file() and f.suffix.lower() == ".eprj3"]
    return len(eprj3_files) == 1


def project_format_of(project):
    if project.suffix.lower() in PROJECT_TYPES:
        return project.suffix.lstrip(".").lower()
    if is_eprj3_dir(project):
        return "eprj3"
    return ""


def project_hash(project):
    target_dir = None
    if project.is_dir() and is_eprj3_dir(project):
        target_dir = project
    elif (project.is_file() and project.suffix.lower() == ".eprj3"
          and any((project.parent / sub).is_dir() for sub in ("sch", "pcb", "panel"))):
        target_dir = project.parent
    elif project.is_file():
        return sha256(project.read_bytes()).hexdigest()
    require(target_dir is not None, "missing or unsupported project")
    files = []
    pending = [target_dir]
    while pending:
        for path in pending.pop().iterdir():
            info = path.lstat()
            require(not path.is_symlink() and not (getattr(info,"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT),
                    "linked project member")
            if stat.S_ISDIR(info.st_mode):
                pending.append(path)
            else:
                require(stat.S_ISREG(info.st_mode),"unsupported project member")
                files.append(path.relative_to(target_dir).as_posix())
    require(files,"empty project directory")
    digest = sha256()
    for name in sorted(files):
        for data in (name.encode("utf8"), (target_dir/name).read_bytes()):
            digest.update(len(data).to_bytes(8,"big"))
            digest.update(data)
    return digest.hexdigest()


UUID_VALUE = re.compile(r"[0-9a-fA-F]{16}|[0-9a-fA-F]{32}|[0-9a-fA-F]{64}|[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
SHA256_VALUE = re.compile(r"[0-9a-f]{64}")
REUSE_SOURCES = {"vendor_demo", "oshwhub", "github", "local_refs", "local_cbb"}
EXTERNAL_REUSE_SOURCES = {"vendor_demo", "oshwhub", "github"}
LOCAL_REUSE_SOURCES = {"local_refs", "local_cbb"}
REUSE_LEVELS = {"level_1", "level_2", "level_3", "none_found"}


def project_url(url, source=None):
    require(clean_line(url) and not re.search(r"[\s\\]", url), "invalid candidate URL")
    parsed = urlsplit(url)
    host = (parsed.hostname or "").removeprefix("www.")
    path = parsed.path.rstrip("/")
    require(parsed.scheme == "https" and parsed.netloc.lower() in (host, "www." + host)
            and "." in host and path and not set(path.split("/")) & {".", ".."},
            f"invalid candidate URL: {url}")
    if source == "oshwhub" or host == "oshwhub.com":
        require(host == "oshwhub.com" and re.fullmatch(r"/(?!search/)[^/]+/[^/]+", path),
                f"invalid oshwhub project URL: {url}")
    elif source == "github":
        require(host == "github.com" and re.fullmatch(r"/[^/]+/[^/]+", path), f"invalid GitHub project URL: {url}")
    return "https://" + host + path


def check_capture(row, plan_path, captures, links):
    query = row["query"]
    capture = row.get("capture")
    require(clean_line(capture), f"search_capture_required: {query}")
    path = (Path(plan_path).resolve().parent / capture).resolve()
    require(path.is_file() and path.suffix.lower() in (".txt", ".md"), f"invalid search capture: {query}")
    info = path.stat()
    identity = (info.st_dev, info.st_ino)
    require(identity not in captures, f"duplicate_search_capture: {query}")
    captures.add(identity)
    raw = path.read_text(encoding="utf-8-sig")
    pattern = r"""https?://(?:www\.)?oshwhub\.com/(?!search/)[\w.%-]+/[\w.%-]+"""
    recorded = {project_url(re.sub("^http:", "https:", url, flags=re.I).rstrip("."))
                for url in re.findall(pattern, raw, re.I)}
    require(recorded == links, f"search_result_links_mismatch: {query}")
    excerpt = row.get("excerpt")
    lines = raw.splitlines()
    require(clean_line(excerpt) and len(excerpt) >= 4 and excerpt.casefold() not in query.casefold()
            and any(query == line.strip() for line in lines)
            and any(excerpt in line and query not in line for line in lines),
            f"search_capture_mismatch: {query}")


def critical_refs(refs):
    return {r for r in refs if re.match(r"^(?:U|IC|Q)\d", r, re.I)}


def check_keywords(item, terms, bom):
    name = item["block"]
    models, families, functions = (terms[k] for k in ("model", "family", "function"))
    require(models and families and functions, f"oshwhub_keyword_coverage_required: {name}")
    refs = item["refs"]
    extra = item.get("key_refs", [])
    require(isinstance(extra, list) and all(clean_line(r) and r in refs for r in extra),
            f"invalid key_refs: {name}")
    if bom:
        required = set(extra) | critical_refs(refs)
        require(all(isinstance(bom[r], dict) and clean_line(bom[r].get("mpn")) for r in refs),
                f"missing BOM mpn: {name}")
        mpns = {bom[r]["mpn"].casefold() for r in refs}
        require(models <= mpns and all(bom[r]["mpn"].casefold() in models for r in required),
                f"bom_component_model_search_required: {name}")
    else:
        mpns = models
    require(all(f not in mpns and any(f in m for m in models) for f in families),
            f"invalid_family_search: {name}")
    require(all(not any(m in q for m in mpns | families) for q in functions),
            f"function_contains_model: {name}")


def check_project_search(item, bom, plan_path, captures, local=None):
    name, level = item["block"], item["level"]
    downgrade = level in ("level_3", "none_found")
    routes, hits = set(), set()
    terms = {"model": set(), "family": set(), "function": set()}
    for row in item["searches"]:
        source = row["source"]
        if source != "oshwhub":
            if source in EXTERNAL_REUSE_SOURCES:
                urls = row.get("results", [])
                require(isinstance(urls, list), f"invalid external search results: {name}")
                hits.update(project_url(u, source) for u in urls)
            continue
        route, kind, query = row.get("route"), row.get("kind"), row["query"]
        require(route in ("internal", "site"), f"oshwhub_route_required: {name}")
        tokens = query.casefold().split()
        if route == "site":
            require(tokens.count("site:oshwhub.com") == 1, f"oshwhub_site_filter_required: {name}")
            tokens.remove("site:oshwhub.com")
        require(tokens and not any("site:" in t for t in tokens), f"invalid oshwhub query: {query}")
        keyword = " ".join(tokens).strip('“”"＂').strip()
        require(len(keyword) >= 2 and kind in terms and (kind == "function" or len(keyword.split()) == 1),
                f"oshwhub_keyword_required: {name}")
        terms[kind].add(keyword)
        routes.add(route)
        links = row.get("results")
        require(isinstance(links, list), f"oshwhub_results_required: {query}")
        normalized = {project_url(url, source) for url in links}
        hits.update(normalized)
        if downgrade or "capture" in row:
            check_capture(row, plan_path, captures, normalized)
    require(routes == {"internal", "site"}, f"oshwhub_dual_search_required: {name}")
    check_keywords(item, terms, bom)
    candidates = item.get("candidates")
    require(isinstance(candidates, list), f"candidate_review_required: {name}")
    reviewed, high = {}, set()
    for c in candidates:
        require(isinstance(c, dict) and clean_line(c.get("url"))
                and clean_line(c.get("analysis")) and len(c["analysis"]) >= 6
                and c.get("match") in ("high", "partial", "rejected", "pending"),
                f"invalid candidate review: {name}")
        url = project_url(c["url"])
        require(url not in reviewed, f"duplicate candidate: {url}")
        reviewed[url] = c["match"]
        if c["match"] == "high":
            high.add(url)
        require(not downgrade or c["match"] not in ("high", "pending"),
                f"review_or_reuse_project_first: {c['url']}")
    require(set(reviewed) == hits, f"candidate_coverage_mismatch: {name}")
    if not downgrade:
        if local is None:
            selected = project_url(item["selected_source"])
        else:
            eligible = high or {u for u, match in reviewed.items() if match == "partial"}
            if "source_url" in local:
                selected = project_url(local["source_url"])
            else:
                require(len(eligible) == 1, f"local_source_url_required: {name}")
                selected = next(iter(eligible))
        require(not high or selected in high, f"select_high_match_project: {name}")
        require(reviewed.get(selected) in ("high", "partial"), f"unverified_selected_project: {name}")
    return len(hits)


def check_local_project(selected, plan_path, project_dir):
    path = (Path(plan_path).resolve().parent / selected).resolve()
    require(project_dir is None or not path.is_relative_to(project_dir), "local reference inside target project")
    if path.is_dir():
        indexes = list(path.glob("*.eprj3"))
        require(len(indexes) == 1, "local reference requires one eprj3 index")
        path = indexes[0].resolve()
    require(path.is_file() and path.stat().st_size and
            path.suffix.lower() in {".epro", ".epro2", ".eprj2", ".eprj3", ".kicad_pro", ".prjpcb"},
            "invalid local reference project")
    require(project_dir is None or not path.is_relative_to(project_dir), "local reference inside target project")
    suffix = path.suffix.lower()
    error = "invalid local reference project content"

    def companion(doc):
        resolved = doc.resolve()
        return (resolved.is_relative_to(path.parent) and
                (project_dir is None or not resolved.is_relative_to(project_dir)) and
                resolved.is_file() and resolved.stat().st_size > 0)

    def design(stream, kind):
        # Library DOCHEADs may precede the actual page or board.
        found = False
        for line in stream:
            head, sep, body = line.partition(b"||")
            if not sep:
                continue
            tag = json.loads(head).get("type")
            if tag == "DOCHEAD":
                found = json.loads(body.rstrip(b"|\r\n ")).get("docType") == kind
            elif found and tag in {"COMPONENT", "WIRE", "PAD", "LINE", "VIA", "POLY"}:
                return True
        return False

    if suffix == ".eprj3":
        index = json.loads(path.read_bytes())
        require(isinstance(index, dict) and index.get("format") == "folder"
                and isinstance(index.get("profile"), dict) and index.get("name"), error)
        for pattern, kind in (("sch/**/*.esch2", "SCH_PAGE"), ("pcb/**/*.epcb2", "PCB")):
            for doc in path.parent.glob(pattern):
                if companion(doc):
                    with doc.open("rb") as stream:
                        if design(stream, kind):
                            return
        raise ValueError(error)
    elif suffix in (".epro", ".epro2"):
        with ZipFile(path) as archive:
            for entry in archive.infolist():
                ext = Path(entry.filename).suffix.lower()
                if ext in (".esch2", ".epcb2"):
                    with archive.open(entry) as stream:
                        if design(stream, "SCH_PAGE" if ext == ".esch2" else "PCB"):
                            return
                if suffix == ".epro" and ext in (".esch", ".epcb"):
                    with archive.open(entry) as stream:
                        if any(line.startswith((b'["COMPONENT"', b'["WIRE"', b'["PAD"', b'["LINE"')) for line in stream):
                            return
        raise ValueError(error)
    elif suffix == ".eprj2":
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            tables = {row[0].lower() for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            require("documents" in tables and db.execute("SELECT 1 FROM documents LIMIT 1").fetchone(), error)
    elif suffix == ".kicad_pro":
        index = json.loads(path.read_bytes())
        require(isinstance(index, dict) and "meta" in index, error)
        for ext in (".kicad_sch", ".kicad_pcb"):
            doc = path.with_suffix(ext)
            if companion(doc):
                with doc.open("rb") as stream:
                    if stream.read(256).lstrip().startswith(b"(" + ext[1:].encode()):
                        return
        raise ValueError(error)
    elif suffix == ".prjpcb":
        paths = re.findall(r"(?im)^DocumentPath=([^\r\n]+\.(?:SchDoc|PcbDoc))\s*$",
                           path.read_text(encoding="utf-8-sig", errors="replace"))
        require(any(companion(path.parent / doc) for doc in paths), error)


def validate_reuse_plan(raw, *, plan_path, bom=None, project_dir=None):
    """Verify pre-work vendor demo and open-source project search & adoption plan."""
    if isinstance(raw, dict) and isinstance(raw.get("reuse"), dict):
        raw = raw["reuse"]
    require(isinstance(raw, dict),
            "reuse_search_required: record vendor_demo / oshwhub / github search plan per references/reuse.md")
    blocks = raw.get("blocks")
    require(isinstance(blocks, list) and bool(blocks), "reuse_blocks_required")
    seen_blocks = set()
    covered_refs = set()
    captures = set()
    summary = []
    for item in blocks:
        require(isinstance(item, dict), "invalid reuse block record")
        name = item.get("block")
        require(clean_line(name) and name.casefold() not in seen_blocks, f"invalid or duplicate reuse block: {name}")
        seen_blocks.add(name.casefold())
        level = item.get("level")
        require(level in REUSE_LEVELS, f"invalid reuse level for {name}: {level}")
        reason = item.get("reason")
        require(clean_line(reason) and len(reason.strip()) >= 4, f"reuse reason required for {name}")
        searches = item.get("searches")
        require(isinstance(searches, list) and bool(searches), f"reuse searches required for {name}")
        sources_checked = set()
        for s in searches:
            require(isinstance(s, dict), f"invalid search entry in {name}")
            src = s.get("source")
            query = s.get("query")
            require(src in REUSE_SOURCES, f"invalid reuse search source in {name}: {src}")
            require(clean_line(query) and len(query.strip()) >= 2, f"nonempty search query required in {name}")
            require(s.get("status", "ok") == "ok", f"search_not_completed: {query}")
            sources_checked.add(src)
        local = None
        if level in ("level_1", "level_2"):
            matches = [s for s in searches if s["source"] in LOCAL_REUSE_SOURCES
                       and s["query"] == item.get("selected_source")]
            require(len(matches) <= 1, f"duplicate local reference: {name}")
            local = matches[0] if matches else None
        direct_local = local is not None and not sources_checked & EXTERNAL_REUSE_SOURCES
        if not direct_local:
            require(len(sources_checked & EXTERNAL_REUSE_SOURCES) >= 2,
                    f"external_reuse_search_insufficient: {name} must search at least 2 of vendor_demo/oshwhub/github")
        selected = item.get("selected_source")
        if level != "none_found":
            require(clean_line(selected), f"selected_source required for {name} ({level})")
        refs = item.get("refs")
        require(isinstance(refs, list) and refs and all(clean_line(r) for r in refs),
                f"invalid refs list in reuse block {name}")
        if bom is not None:
            unknown = sorted(set(refs) - set(bom))
            require(not unknown, f"reuse block {name} references unknown BOM designators: {unknown}")
        covered_refs.update(refs)
        if local is not None:
            check_local_project(selected, plan_path, project_dir)
        if direct_local:
            require(not item.get("candidates") and not local.get("source_url"), "orphaned local candidate history")
        count = 0 if direct_local else check_project_search(item, bom, plan_path, captures, local)
        summary.append({
            "candidate_count": count,
            "block": name,
            "level": level,
            "sources_checked": sorted(sources_checked),
            "selected_source": selected or "",
        })
    if bom:
        missing = sorted(critical_refs(bom) - covered_refs)
        require(not missing, f"uncovered critical BOM designators: {missing}")
    return {"ok": True, "block_count": len(summary), "blocks": summary}


def check_reuse(a):
    plan_bytes = Path(a.plan).read_bytes()
    plan_data = decode_json(plan_bytes)
    bom_data = read_json(a.bom) if getattr(a, "bom", None) else None
    if bom_data is not None:
        require(isinstance(bom_data, dict) and bool(bom_data), "nonempty BOM keyed by designator required")
    result = validate_reuse_plan(plan_data, bom=bom_data, plan_path=a.plan)
    return dict(result, plan_sha256=sha256(plan_bytes).hexdigest())


def verify_library_evidence(project_arg, bom_arg, evidence_arg, phase, reuse_plan_arg=None):
    """Verify stage 3 first-article copy/placement persistence and full BOM library freeze."""
    require(phase in ("trial", "freeze"), "invalid library phase")
    raw_project = Path(project_arg)
    require(raw_project.is_absolute(), "absolute project path required")
    project = raw_project.resolve(strict=True)
    actual_fmt = project_format_of(project)
    require(bool(actual_fmt), "unsupported project format")
    project_dir = project if project.is_dir() else project.parent

    bom_path = Path(bom_arg).resolve(strict=True)
    evidence_path = Path(evidence_arg).resolve(strict=True)
    require(bom_path.is_file() and not bom_path.is_relative_to(project_dir), "BOM inside project or not a file")
    require(evidence_path.is_file() and not evidence_path.is_relative_to(project_dir),
            "library evidence inside project or not a file")
    require(not bom_path.samefile(evidence_path), "BOM and library evidence must be distinct files")

    bom = read_json(bom_path)
    trial = read_json(evidence_path)
    require(isinstance(bom, dict) and bool(bom), "nonempty BOM keyed by designator required")
    require(isinstance(trial, dict), "invalid library evidence")

    for designator, spec in bom.items():
        require(clean_line(designator) and isinstance(spec, dict), f"invalid BOM entry: {designator}")
        require(clean_line(spec.get("mpn")), f"missing BOM mpn: {designator}")
        require(clean_line(spec.get("source_device_id")), f"missing BOM source_device_id: {designator}")
        for key in ("pins", "pads"):
            items = spec.get(key)
            require(isinstance(items, list) and items and all(clean_line(n) for n in items)
                    and len(set(items)) == len(items),
                    f"invalid BOM {key}: {designator}")
        mapping = spec.get("pin_to_pads")
        require(isinstance(mapping, dict) and set(mapping) == set(spec["pins"]),
                f"invalid BOM pin_to_pads: {designator}")
        pad_set = set(spec["pads"])
        for pin_no, mapped_pads in mapping.items():
            require(isinstance(mapped_pads, list) and mapped_pads
                    and all(clean_line(p) and p in pad_set for p in mapped_pads)
                    and len(set(mapped_pads)) == len(mapped_pads),
                    f"invalid BOM pin_to_pads[{pin_no}]: {designator}")

    def same_project(value):
        if not (clean_line(value) and Path(value).is_absolute()):
            return False
        cand = Path(value)
        try:
            resolved = cand.resolve(strict=True)
        except OSError:
            return False
        if resolved == project:
            return True
        # Allow pairing <dir>/<name>.eprj3 index file with its <dir> container when format is eprj3.
        if actual_fmt == "eprj3":
            if project.is_dir() and resolved.is_file() and resolved.suffix.lower() == ".eprj3" and resolved.parent == project:
                return True
            if project.is_file() and resolved.is_dir() and project.parent == resolved:
                return True
        return False

    def valid_exception_record(exc_obj):
        if not isinstance(exc_obj, dict) or not clean_line(exc_obj.get("reason")):
            return False
        if exc_obj.get("user_requested") is True:
            return True
        return clean_line(exc_obj.get("failed_command")) and clean_line(exc_obj.get("error_output"))

    created = trial.get("created")
    require(isinstance(created, dict), "missing created record")
    fmt = created.get("format")
    require(clean_line(fmt) and not fmt.startswith(".")
            and fmt.casefold() == actual_fmt.casefold(),
            "project format mismatch")
    require(clean_line(created.get("method")) and same_project(created.get("path"))
            and clean_line(created.get("project_id")),
            "creation path, method or project_id mismatch")
    project_mode = created.get("project_mode")
    require(project_mode in ("from_scratch", "existing"),
            "created.project_mode must be 'from_scratch' or 'existing'")
    if project_mode == "from_scratch":
        if fmt.casefold() != "eprj3":
            require(valid_exception_record(created.get("format_exception")),
                    "from_scratch_requires_eprj3: use .eprj3 or record valid format_exception")
        else:
            method_text = created["method"]
            uses_official_eprj3 = ("build.js" in method_text or "init.js" in method_text)
            if uses_official_eprj3:
                cmd_text = created.get("command")
                require(clean_line(cmd_text) and ("build.js" in cmd_text or "init.js" in cmd_text),
                        "official easyeda-eprj3-skill creation requires created.command")
                if "build.js" in method_text:
                    require(clean_line(created.get("design_path")),
                            "official build.js creation requires created.design_path")
                    design_fp = Path(created["design_path"]).resolve(strict=True)
                    require(design_fp.is_file() and not design_fp.is_relative_to(project_dir),
                            "build.js design_path must exist outside project directory")
                    require(clean_line(created.get("build_report")),
                            "official build.js creation requires created.build_report")
                    report_fp = Path(created["build_report"]).resolve(strict=True)
                    require(report_fp.is_file() and not report_fp.is_relative_to(project_dir),
                            "build.js build_report must exist outside project directory")
            else:
                require(valid_exception_record(created.get("official_entry_exception")),
                        "from_scratch_requires_official_eprj3_build: use easyeda-eprj3-skill build.js/init.js or record official_entry_exception")

    active, reopened = trial.get("active"), trial.get("reopened")
    require(isinstance(active, dict) and isinstance(reopened, dict), "missing active or reopened snapshot")
    require(active.get("source") not in ("open_return", "create_return", "cached"),
            "active project must come from live editor query")
    for label, snapshot in (("active", active), ("reopened", reopened)):
        require(same_project(snapshot.get("path")) and snapshot["path"] == created["path"]
                and clean_line(snapshot.get("format")) and snapshot["format"].casefold() == fmt.casefold()
                and clean_line(snapshot.get("project_id")) and snapshot["project_id"] == created["project_id"],
                f"{label} project mismatch")
    require(clean_line(active.get("session")) and clean_line(reopened.get("session"))
            and active["session"] != reopened["session"]
            and trial.get("saved") is True and trial.get("closed") is True,
            "saved, closed and reopened readback in a new session required")
    require(isinstance(reopened.get("project_sha256"), str)
            and SHA256_VALUE.fullmatch(reopened["project_sha256"]) is not None,
            "invalid reopened project_sha256")

    def check_selector(selector):
        require(isinstance(selector, dict), "missing library selector")
        kind, value = selector.get("kind"), selector.get("value")
        require(clean_line(value) and kind in ("id", "uuid", "path", "sentinel"), "invalid library selector")
        if kind == "sentinel":
            require(value == "project", "invalid project sentinel")
            return
        require(value.casefold() != "project", f"project sentinel cannot be used as {kind}")
        if kind == "path":
            lib_path = Path(value)
            require(lib_path.is_absolute() and lib_path.name.casefold() != "project"
                    and bool(lib_path.suffix) and lib_path.exists(),
                    "invalid library path or project sentinel misused as path")
        elif kind == "uuid":
            require(UUID_VALUE.fullmatch(value) is not None, "invalid library UUID")
        else:
            require(not any(sep in value for sep in ("/", "\\")) and not Path(value).is_absolute()
                    and not re.match(r"^[A-Za-z]:", value),
                    "filesystem path cannot be used as library id")

    def check_interface(op):
        require(isinstance(op, dict) and clean_line(op.get("api")), "missing library API")
        check_selector(op.get("library"))
        if "source_library" in op and op["source_library"] is not None:
            check_selector(op["source_library"])

    def check_copy_retry(op):
        timeouts = op.get("timeouts", 0)
        attempts = op.get("attempts", 1)
        require(type(timeouts) is int and timeouts >= 0 and type(attempts) is int and attempts >= 1,
                "invalid copy retry counters")
        if op.get("inventory_before_retry") is False or (
            (timeouts > 0 or attempts > 1) and op.get("inventory_before_retry") is not True
        ):
            raise ValueError("copy timeout or retry requires persisted inventory diff before retry")

    def check_place_retry(op):
        attempts = op.get("attempts", 1)
        require(type(attempts) is int and attempts >= 1, "invalid place attempts")
        if op.get("reread_before_retry") is False or (attempts > 1 and op.get("reread_before_retry") is not True):
            raise ValueError("temporary invisibility requires instance reread before retry")

    def op_sig(op):
        return (op["api"], op["library"]["kind"], op["library"]["value"])

    copy_op, place_op = trial.get("copy"), trial.get("place")
    for op in (copy_op, place_op):
        check_interface(op)
    check_copy_retry(copy_op)
    check_place_retry(place_op)
    require(clean_line(copy_op.get("device_id")) and copy_op["device_id"] == place_op.get("device_id"),
            "placement must use the copied device")
    require(clean_line(copy_op.get("symbol_id")) and clean_line(copy_op.get("footprint_id"))
            and clean_line(place_op.get("instance_id")),
            "missing copied symbol/footprint or placed instance_id")

    def check_part(ref, row):
        require(isinstance(row, dict), "invalid part record: " + ref)
        part = bom[ref]
        require(clean_line(row.get("mpn")) and part["mpn"] == row["mpn"], "BOM part mismatch: " + ref)
        for key in ("device_id", "symbol_id", "footprint_id"):
            require(clean_line(row.get(key)), "missing " + key + ": " + ref)
        for key in ("pins", "pads"):
            expected, observed = part[key], row.get(key)
            require(isinstance(observed, list) and observed and all(clean_line(n) for n in observed)
                    and len(set(observed)) == len(observed) and set(expected) == set(observed),
                    key + " mismatch: " + ref)
        expected_map = part["pin_to_pads"]
        observed_map = row.get("pin_to_pads")
        require(isinstance(observed_map, dict) and set(observed_map) == set(expected_map),
                "pin to pad mapping mismatch: " + ref)
        for pin_no, exp_pads in expected_map.items():
            obs_pads = observed_map[pin_no]
            require(isinstance(obs_pads, list) and obs_pads and all(clean_line(p) for p in obs_pads)
                    and len(set(obs_pads)) == len(obs_pads) and set(obs_pads) == set(exp_pads),
                    "pin to pad mapping mismatch: " + ref)

    ref = trial.get("ref")
    require(clean_line(ref) and ref in bom, "trial designator absent from BOM")
    require(clean_line(copy_op.get("source_device_id")) and copy_op["source_device_id"] == bom[ref]["source_device_id"],
            "copy source mismatch")
    def check_canvas_instances(instances, label, *, unique_refs=False):
        require(isinstance(instances, list), f"{label} instances list required")
        seen_instance_ids, seen_refs = set(), set()
        for item in instances:
            require(isinstance(item, dict) and clean_line(item.get("ref")) and not item["ref"].endswith("?")
                    and clean_line(item.get("instance_id")),
                    f"invalid {label} instance record")
            require(item["ref"] in bom, f"non-BOM trial instance on canvas: {item['ref']}")
            require(item["instance_id"] not in seen_instance_ids, f"duplicate {label} instance_id")
            seen_instance_ids.add(item["instance_id"])
            if unique_refs:
                require(item["ref"] not in seen_refs, f"duplicate {label} designator: {item['ref']}")
                seen_refs.add(item["ref"])

    def verify_trial_instance(t_ref, t_copy, t_place, t_reopened):
        if "readback_library" in t_reopened and t_reopened["readback_library"] is not None:
            check_selector(t_reopened["readback_library"])
            require(t_reopened["readback_library"] == t_copy["library"],
                    "readback_library must match write copy.library")
        instances = t_reopened.get("instances")
        check_canvas_instances(instances, "reopened")
        matches = [item for item in instances if item["ref"] == t_ref]
        require(len(matches) == 1, "expected one reopened target instance")
        inst = matches[0]
        check_part(t_ref, inst)
        require(inst["device_id"] == t_copy["device_id"] and inst["instance_id"] == t_place["instance_id"],
                "reopened instance mismatch")
        for key in ("symbol_id", "footprint_id"):
            require(inst[key] == t_copy[key], "reopened " + key + " mismatch")
        return inst

    trial_instances = {ref: verify_trial_instance(ref, copy_op, place_op, reopened)}
    verified_copy = {op_sig(copy_op)}
    verified_place = {op_sig(place_op)}

    extra_trials = trial.get("additional_trials", [])
    require(isinstance(extra_trials, list), "additional_trials must be a list")
    for et in extra_trials:
        require(isinstance(et, dict) and et.get("saved") is True and et.get("closed") is True,
                "additional trial requires saved and closed reload")
        et_ref = et.get("ref")
        require(clean_line(et_ref) and et_ref in bom, "additional trial designator absent from BOM")
        et_copy, et_place, et_reopen = et.get("copy"), et.get("place"), et.get("reopened")
        for op in (et_copy, et_place):
            check_interface(op)
        check_copy_retry(et_copy)
        check_place_retry(et_place)
        require(clean_line(et_copy.get("source_device_id"))
                and et_copy["source_device_id"] == bom[et_ref]["source_device_id"],
                "additional trial copy source mismatch")
        require(clean_line(et_copy.get("device_id")) and et_copy["device_id"] == et_place.get("device_id")
                and clean_line(et_copy.get("symbol_id")) and clean_line(et_copy.get("footprint_id"))
                and clean_line(et_place.get("instance_id")),
                "invalid additional trial device or instance ids")
        require(isinstance(et_reopen, dict) and same_project(et_reopen.get("path"))
                and et_reopen["path"] == created["path"]
                and clean_line(et_reopen.get("format")) and et_reopen["format"].casefold() == fmt.casefold()
                and clean_line(et_reopen.get("project_id")) and et_reopen["project_id"] == created["project_id"]
                and clean_line(et_reopen.get("session"))
                and et_reopen["session"] not in (active["session"], et.get("active_session", "")),
                "additional trial reopen mismatch")
        trial_instances[et_ref] = verify_trial_instance(et_ref, et_copy, et_place, et_reopen)
        verified_copy.add(op_sig(et_copy))
        verified_place.add(op_sig(et_place))

    reuse_ext = None
    if reuse_plan_arg:
        reuse_path = Path(reuse_plan_arg).resolve(strict=True)
        require(reuse_path.is_file() and not reuse_path.is_relative_to(project_dir),
                "reuse plan inside project or not a file")
        require("reuse" not in trial, "conflicting embedded and external reuse plans")
        plan_bytes = reuse_path.read_bytes()
        reuse_ext = decode_json(plan_bytes)
        require(isinstance(reuse_ext, dict), "invalid external reuse plan")
        plan_digest = sha256(plan_bytes).hexdigest()
        if "reuse_plan_sha256" in trial:
            require(trial["reuse_plan_sha256"] == plan_digest, "reviewed reuse plan changed")
    else:
        require("reuse_plan_sha256" not in trial, "reviewed external reuse plan required")
    if phase == "freeze":
        batch = trial.get("batch")
        require(isinstance(batch, dict), "missing batch freeze evidence")
        require(same_project(batch.get("path")) and batch["path"] == created["path"]
                and clean_line(batch.get("format")) and batch["format"].casefold() == fmt.casefold()
                and clean_line(batch.get("project_id")) and batch["project_id"] == created["project_id"],
                "batch project mismatch")
        batch_copy, batch_place = batch.get("copy"), batch.get("place")
        check_interface(batch_copy)
        check_interface(batch_place)
        check_copy_retry(batch_copy)
        check_place_retry(batch_place)
        require(op_sig(batch_copy) in verified_copy and op_sig(batch_place) in verified_place,
                "batch interface changed")
        if "readback_library" in batch and batch["readback_library"] is not None:
            check_selector(batch["readback_library"])
            if len(verified_copy) == 1:
                require(batch["readback_library"] == batch_copy["library"],
                        "batch readback_library must match copy.library")
        if "instances" in batch and batch["instances"] is not None:
            check_canvas_instances(batch["instances"], "batch", unique_refs=True)
        rows = batch.get("parts")
        require(isinstance(rows, dict) and set(rows) == set(bom), "incomplete BOM freeze")
        for designator, row in rows.items():
            check_part(designator, row)
            require(clean_line(row.get("source_device_id"))
                    and row["source_device_id"] == bom[designator]["source_device_id"],
                    "frozen source mismatch: " + designator)
            if "project_id" in row:
                require(row["project_id"] == created["project_id"], "frozen part project mismatch: " + designator)
            if "format" in row:
                require(clean_line(row["format"]) and row["format"].casefold() == fmt.casefold(),
                        "frozen part format mismatch: " + designator)
            eff_copy = batch_copy
            if "copy" in row and row["copy"] is not None:
                check_interface(row["copy"])
                check_copy_retry(row["copy"])
                require(op_sig(row["copy"]) in verified_copy, "frozen part interface changed: " + designator)
                eff_copy = row["copy"]
            if "place" in row and row["place"] is not None:
                check_interface(row["place"])
                check_place_retry(row["place"])
                require(op_sig(row["place"]) in verified_place, "frozen part interface changed: " + designator)
            if len(verified_copy) > 1 or ("readback_library" in row and row["readback_library"] is not None):
                check_selector(row.get("readback_library"))
                require(row["readback_library"] == eff_copy["library"],
                        "frozen part readback_library must match its write library: " + designator)
        for t_ref, t_inst in trial_instances.items():
            require(all(rows[t_ref][k] == t_inst[k] for k in ("device_id", "symbol_id", "footprint_id")),
                    "frozen first article changed: " + t_ref)
        require(isinstance(batch.get("project_sha256"), str)
                and SHA256_VALUE.fullmatch(batch["project_sha256"]) is not None,
                "invalid batch project_sha256")
    reuse_raw = reuse_ext if reuse_ext is not None else trial.get("reuse")
    reuse_summary = None
    if phase == "freeze" or reuse_raw is not None:
        reuse_summary = validate_reuse_plan(
            reuse_raw, bom=bom, project_dir=project_dir,
            plan_path=reuse_path if reuse_ext is not None else evidence_path)
        if reuse_ext is not None:
            reuse_summary["plan_sha256"] = plan_digest
    latest = trial["batch"] if phase == "freeze" else reopened
    live_sha = project_hash(project)
    require(latest["project_sha256"] == live_sha, "saved project digest mismatch")
    return {"ok": True, "phase": phase, "project": str(project), "format": fmt,
            "project_sha256": live_sha, "ref": ref,
            "frozen_refs": sorted(bom) if phase == "freeze" else [],
            **(dict(reuse=reuse_summary) if reuse_summary is not None else {})}


def library_trial(a):
    return verify_library_evidence(a.project, a.bom, a.evidence, a.phase, getattr(a, "reuse_plan", None))


def gerber_graphics(data):
    """Count dark strokes, flashes and completed non-degenerate regions in artwork."""
    counts=Counter()
    dark=True
    block=False
    position=(0,0)
    mode=2
    interpolation=1
    region=None
    for match in re.finditer(rb"%[^%]*%|[^%*]+\*",data):
        command=match.group().strip().upper()
        if command.startswith(b"%"):
            if command.startswith(b"%SR") and not re.fullmatch(rb"%SR(?:X1Y1(?:I[+-]?(?:0+(?:\.0*)?|\.0+))?(?:J[+-]?(?:0+(?:\.0*)?|\.0+))?)?\*%",command):
                raise ValueError("unsupported_step_repeat")
            if command in (b"%LPD*%",b"%LPC*%"):
                dark=command==b"%LPD*%"
            if command.startswith(b"%AB"):
                block=command!=b"%AB*%"
            continue
        cmd=command[:-1].strip()
        if block or re.match(rb"G0?4\b|G0?4(?=[^0-9])",cmd):
            continue
        if cmd==b"M02":
            break
        if cmd==b"G36":
            region=[]
            continue
        if cmd==b"G37":
            if dark and region and any(region):
                counts["region"]+=1
            region=None
            continue
        drawing=re.fullmatch(rb"(?:G0?([123]))?((?:[XYIJ][+-]?\d+)*)?(?:D0?([123]))?",cmd)
        if not drawing:
            continue
        if drawing[1]:
            interpolation=int(drawing[1])
        fields={k:int(v) for k,v in re.findall(rb"([XYIJ])([+-]?\d+)",drawing[2] or b"")}
        if drawing[3]:
            mode=int(drawing[3])
        end=(fields.get(b"X",position[0]),fields.get(b"Y",position[1]))
        arc=interpolation in (2,3) and bool(fields.get(b"I") or fields.get(b"J"))
        if region is None:
            if dark and mode==3 and (fields or drawing[3]):
                counts["flash"]+=1
            elif dark and mode==1 and (fields or drawing[3]):
                counts["stroke"]+=1
        elif mode==2:
            origin=end
            first=None
        elif mode==1 and (end!=position or arc):
            if not region:
                origin=position
                first=None
            if first is None:
                first=end
            area=(first[0]-origin[0])*(end[1]-origin[1])-(first[1]-origin[1])*(end[0]-origin[0])
            region.append(arc or area!=0)
        position=end
    return counts

class ProfileEdge(NamedTuple):
    start: tuple
    end: tuple
    center: complex | None
    sweep: float
    area: float

    def on_arc(self, point, tolerance):
        radial = point - self.center
        initial = complex(*self.start) - self.center
        if abs(abs(radial) - abs(initial)) > tolerance:
            return False
        if abs(self.sweep) == math.tau:
            return True
        if any(abs(point - complex(*p)) <= tolerance for p in (self.start, self.end)):
            return True
        turn = radial * initial.conjugate()
        angle = math.copysign(1, self.sweep) * math.atan2(turn.imag, turn.real)
        return angle % math.tau <= abs(self.sweep)


def profile_edges_conflict(first, second):
    """Only a point that is an endpoint of both strokes may be shared."""
    common = set((first.start, first.end)).intersection((second.start, second.end))
    if first.center is None and second.center is None:
        if not intersects(first.start, first.end, second.start, second.end):
            return False
        if len(common) != 1:
            return True
        joint, = common
        a = first.start if first.end == joint else first.end
        b = second.start if second.end == joint else second.end
        ax, ay = a[0] - joint[0], a[1] - joint[1]
        bx, by = b[0] - joint[0], b[1] - joint[1]
        return ax * by == ay * bx and ax * bx + ay * by > 0

    if second.center is None:
        first, second = second, first
    # Tolerance only absorbs floating-point roundoff, in Gerber integer coordinate units.
    radius = abs(complex(*second.start) - second.center)
    size = max(abs(second.center), radius, *(abs(complex(*p)) for p in (first.start, first.end)))
    tol = max(1e-8, 32 * math.ulp(size))
    def forbidden(point):
        return all(abs(point - complex(*p)) > tol for p in common)

    start = complex(*first.start)
    if first.center is None:
        delta = complex(*first.end) - start
        direction = delta / abs(delta)
        local = (second.center - start) * direction.conjugate()
        if abs(local.imag) > radius + tol:
            return False
        half = math.sqrt(max(0, (radius - abs(local.imag)) * (radius + abs(local.imag))))
        for t in (local.real - half, local.real + half):
            point = start + t * direction
            if -tol <= t <= abs(delta) + tol and second.on_arc(point, tol) and forbidden(point):
                return True
        return False

    other_radius = abs(start - first.center)
    offset = second.center - first.center
    gap = abs(offset)
    if gap <= tol:
        if abs(other_radius - radius) > tol:
            return False
        # Coincident supporting circles: an interior endpoint or a shared arc
        # midpoint distinguishes overlap from two complementary arcs.
        for arc, other in ((first, second), (second, first)):
            half = arc.sweep / 2
            midpoint = arc.center + (complex(*arc.start) - arc.center) * complex(math.cos(half), math.sin(half))
            if other.on_arc(midpoint, tol):
                return True
            if any(forbidden(complex(*p)) and other.on_arc(complex(*p), tol) for p in (arc.start, arc.end)):
                return True
        return False
    if gap > other_radius + radius + tol or gap < abs(other_radius - radius) - tol:
        return False
    along = ((other_radius - radius) * (other_radius + radius) + gap**2) / (2 * gap)
    height = math.sqrt(max(0, (other_radius - along) * (other_radius + along)))
    direction = offset / gap
    base = first.center + along * direction
    for point in (base + 1j * height * direction, base - 1j * height * direction):
        if forbidden(point) and first.on_arc(point, tol) and second.on_arc(point, tol):
            return True
    return False


def profile_crosses_itself(segments):
    boxes = []
    for edge in segments:
        if edge.center is None:
            xs, ys = zip(edge.start, edge.end)
            box = (min(xs), max(xs), min(ys), max(ys))
        else:
            radius = abs(complex(*edge.start) - edge.center)
            cx, cy = edge.center.real, edge.center.imag
            box = (cx - radius, cx + radius, cy - radius, cy + radius)
        boxes.append((box, edge))
    active = []
    for box, edge in sorted(boxes, key=lambda item: item[0][0]):
        active = [(b, e) for b, e in active if b[1] >= box[0]]
        for prior, other in active:
            if prior[3] >= box[2] and prior[2] <= box[3] and profile_edges_conflict(edge, other):
                return True
        active.append((box, edge))
    return False


def closed_gerber_outline(data):
    """Check absolute EasyEDA Gerber profile strokes, including circular interpolation."""
    adjacency = defaultdict(list)
    segments = []
    position = (0, 0)
    mode, interpolation = 2, 1
    apertures = set()
    selected = None
    coordinate_format = units = ended = False
    data = data.upper().strip()
    offset = 0
    for match in re.finditer(rb"\s*(?:G0?4[^*]*\*|%[^%]*%|[^%*]+\*)", data):
        if match.start() != offset:
            return False
        offset = match.end()
        cmd = match.group().strip()
        if re.match(rb"G0?4(?=\D)", cmd):
            continue
        if ended:
            return False
        if cmd.startswith(b"%"):
            fmt = re.fullmatch(rb"%FSLAX(\d\d)Y(\d\d)\*%", cmd)
            aperture = re.fullmatch(rb"%ADD(\d+)C,(?:\d+(?:\.\d*)?|\.\d+)\*%", cmd)
            if fmt:
                coordinate_format = fmt[1] == fmt[2]
            elif cmd in (b"%MOMM*%", b"%MOIN*%"):
                units = True
            elif aperture:
                apertures.add(int(aperture[1]))
            elif not (cmd.startswith((b"%TF.", b"%TA.", b"%TO.", b"%TD")) or cmd == b"%LPD*%"):
                return False
            continue
        cmd = cmd[:-1]
        if cmd == b"M02":
            ended = True
            continue
        if cmd in (b"G75", b"G90"):
            continue
        aperture = re.fullmatch(rb"(?:G54)?D(\d+)", cmd)
        if aperture and int(aperture[1]) >= 10:
            selected = int(aperture[1])
            continue
        draw = re.fullmatch(rb"(?:G0?([123]))?(X[+-]?\d+)?(Y[+-]?\d+)?(I[+-]?\d+)?(J[+-]?\d+)?(?:D0?([12]))?", cmd)
        if not draw or not cmd:
            return False
        if draw[1]:
            interpolation = int(draw[1])
        if draw[6]:
            mode = int(draw[6])
        if not any(draw.group(2, 3, 4, 5)):
            continue
        x, y = position
        end = (int(draw[2][1:]) if draw[2] else x, int(draw[3][1:]) if draw[3] else y)
        if mode == 1:
            if not (coordinate_format and units and selected in apertures):
                return False
            area = x * end[1] - y * end[0]
            center, sweep = None, 0.0
            if interpolation in (2, 3):
                i, j = (int(v[1:]) if v else 0 for v in draw.group(4, 5))
                ex, ey = end[0] - x - i, end[1] - y - j
                radius = math.hypot(i, j)
                if not radius or abs(math.hypot(ex, ey) - radius) > 2:
                    return False
                center = complex(x + i, y + j)
                # Integer-grid rounding can leave slightly different start/end radii.
                # Project to the perpendicular bisector so the arc meets both vertices.
                chord = complex(end[0] - x, end[1] - y)
                if chord:
                    shift = ((ex**2 + ey**2) - (i**2 + j**2)) / (2 * abs(chord))
                    if abs(shift) > 2:
                        return False
                    center += shift * (chord / abs(chord))
                initial = complex(x, y) - center
                radius = abs(initial)
                turn = (complex(*end) - center) * initial.conjugate()
                direction = 1 if interpolation == 3 else -1
                angle = math.atan2(turn.imag, turn.real)
                sweep = direction * ((direction * angle) % math.tau or math.tau)
                area += radius**2 * (sweep - math.sin(sweep))
            elif end == position:
                continue
            index = len(segments)
            segments.append(ProfileEdge(position, end, center, sweep, area))
            adjacency[position].append(index)
            adjacency[end].append(index)
        position = end
    if offset != len(data) or not ended or not segments or any(len(indices) != 2 for indices in adjacency.values()):
        return False
    if profile_crosses_itself(segments):
        return False
    # Separate draws may arrive in either order or direction. Every loop must enclose area.
    unused = set(range(len(segments)))
    while unused:
        index = next(iter(unused))
        start = position = segments[index].start
        area = 0
        while index in unused:
            unused.remove(index)
            edge = segments[index]
            forward = position == edge.start
            area += edge.area if forward else -edge.area
            position = edge.end if forward else edge.start
            left, right = adjacency[position]
            index = right if left == index else left
        if position != start or not area:
            return False
    return True


def drill_program_status(data):
    """Return 'cut', 'empty' or 'invalid' for an absolute EasyEDA NC drill/rout program."""
    records = [line.partition(b";")[0].strip().upper() for line in data.splitlines()]
    records = [line for line in records if line]
    if not records or records[0] != b"M48" or records[-1] != b"M30":
        return "invalid"
    number = rb"[+-]?(?:\d+(?:\.\d*)?|\.\d+)"
    coordinates = rb"(?:X(" + number + rb"))?(?:Y(" + number + rb"))?"
    tools = set()
    header = True
    units = cut = down = False
    tool = None
    motion = 5
    position = (0., 0.)
    for cmd in records[1:-1]:
        if header:
            declaration = re.fullmatch(rb"T(\d+)C(" + number + rb")", cmd)
            if declaration and int(declaration[1]) > 0 and 0 < float(declaration[2]) < math.inf:
                tools.add(int(declaration[1]))
            elif re.fullmatch(rb"(?:METRIC|INCH)(?:,[\w.]+)*", cmd):
                units = True
            elif cmd in (b"%", b"M95"):
                header = False
            else:
                return "invalid"
            continue
        if cmd == b"G90":
            continue
        selection = re.fullmatch(rb"T(\d+)", cmd)
        if selection:
            tool = int(selection[1])
            if down or (tool and tool not in tools):
                return "invalid"
            continue
        if cmd in (b"M15", b"M16"):
            if motion == 5 or (cmd == b"M15") == down or tool not in tools:
                return "invalid"
            down = cmd == b"M15"
            continue
        slot = re.fullmatch(coordinates + rb"G85" + coordinates, cmd)
        if slot:
            if tool not in tools or down or not (slot[3] or slot[4]):
                return "invalid"
            start = tuple(float(v) if v else old for v, old in zip(slot.group(1, 2), position))
            position = tuple(float(v) if v else old for v, old in zip(slot.group(3, 4), start))
            if position == start:
                return "invalid"
            cut = True
            continue
        move = re.fullmatch(rb"(?:G0?([01235]))?" + coordinates + rb"(?:A(" + number + rb"))?", cmd)
        if not move:
            return "invalid"
        if move[1]:
            motion = int(move[1])
        if motion in (0, 5) and down:
            return "invalid"
        if not (move[2] or move[3]):
            if move[4] or not move[1]:
                return "invalid"
            continue
        if tool not in tools:
            return "invalid"
        end = tuple(float(v) if v else old for v, old in zip(move.group(2, 3), position))
        if motion in (2, 3):
            if not move[4] or float(move[4]) <= 0 or dist(position, end) > 2 * float(move[4]) + 1e-9:
                return "invalid"
        elif move[4]:
            return "invalid"
        cut |= motion == 5 or (down and end != position)
        position = end
    if header or not units or down:
        return "invalid"
    return "cut" if cut else "empty"


def paste_openings(data):
    """Replay polarity for independent simple shapes. Ambiguous composites need DFM review."""
    from decimal import Decimal

    def supported(condition):
        require(condition, "paste_geometry_indeterminate")

    # Coordinates and aperture sizes use the same file unit. Decimal preserves edge contact.
    scale = None
    apertures = {}
    selected = None
    position = (0, 0)
    live = {}
    region = None
    mode = 2
    linear = dark = True
    fmt = rb"%FSLAX([0-9])([0-9])Y\1\2\*%"
    size = rb"(\d+(?:\.\d*)?|\.\d+)"
    tokens = re.compile(rb"\s*(%[^%]*%|[^%*]+\*)")
    data = data.rstrip()
    offset = 0
    unit = None
    while offset < len(data):
        token = tokens.match(data, offset)
        supported(token)
        offset = token.end()
        cmd = token[1].strip().upper()
        if cmd == b"M02*":
            supported(not data[offset:].strip())
            break
        if re.match(rb"G0?4(?=[^0-9]|$)", cmd) or cmd in (b"G75*", b"G74*", b"G90*"):
            continue
        if cmd in (b"%MOMM*%", b"%MOIN*%"):
            supported(unit is None)
            unit = cmd
            continue
        if re.fullmatch(rb"%T[FAO]\.[^*%]+\*%|%TD[^*%]*\*%", cmd) or cmd in (
                b"%IPPOS*%", b"%SR*%", b"%SRX1Y1*%"):
            continue
        match = re.fullmatch(fmt, cmd)
        if match:
            supported(scale is None)
            scale = 10 ** int(match[2])
            continue
        match = re.fullmatch(rb"%ADD(\d+)([CRO])," + size + rb"(?:X" + size + rb")?\*%", cmd)
        if match:
            kind = match[2]
            supported((kind == b"C") == (match[4] is None) and match[1] not in apertures)
            w, h = Decimal(match[3].decode()), Decimal((match[4] or match[3]).decode())
            supported(min(w,h) > 0)
            apertures[match[1]] = (kind,w,h)
            continue
        if cmd in (b"%LPD*%", b"%LPC*%"):
            supported(region is None)
            dark = cmd == b"%LPD*%"
            continue
        select = re.fullmatch(rb"(?:G54)?D(\d+)\*", cmd)
        if select and int(select[1]) >= 10:
            selected = select[1]
            continue
        if cmd == b"G36*":
            supported(region is None)
            region = []
            continue
        if cmd == b"G37*":
            supported(region and len(region) >= 3)
            if region[-1] == region[0]:
                region.pop()
            supported(len(set(region)) == len(region) and len(region) >= 3)
            segments = list(zip(region, region[1:] + region[:1]))
            supported(any((b[0]-a[0])*(c[1]-a[1]) != (b[1]-a[1])*(c[0]-a[0])
                          for a,b in segments for c in [region[0]]))
            for i,(a,b) in enumerate(segments):
                for j in range(i+2,len(segments)):
                    if i or j != len(segments)-1:
                        supported(not intersects(a,b,*segments[j]))
            # A polygon has no distinguished start vertex or traversal direction.
            i = region.index(min(region))
            points = region[i:] + region[:i]
            key = ("region", min(tuple(points), tuple(points[:1]+points[:0:-1])))
            xs,ys = zip(*points)
            box = min(xs),min(ys),max(xs),max(ys)
            region = None
        else:
            draw = re.fullmatch(rb"(?:G0?([123]))?(?:X([+-]?\d+))?(?:Y([+-]?\d+))?(?:D0?([123]))?\*",cmd)
            supported(draw)
            if draw[1]:
                linear = draw[1] == b"1"
            if not any(draw.group(2,3,4)):
                continue
            if draw[4]:
                mode = int(draw[4])
            position = tuple(int(v) if v else prev for v,prev in zip(draw.group(2,3),position))
            if region is not None:
                supported((mode == 2 and not region) or (mode == 1 and region and linear))
                region.append(position)
                continue
            if mode == 2:
                continue
            supported(mode == 3 and scale and selected in apertures)
            kind,w,h = apertures[selected]
            x,y = position
            key = (kind,w,h,x,y)
            box = (x-w*scale/2,y-h*scale/2,x+w*scale/2,y+h*scale/2)
        if key in live:
            if not dark:
                del live[key]
            continue
        for left,bottom,right,top in live.values():
            supported(box[2]<left or right<box[0] or box[3]<bottom or top<box[1])
        if dark:
            live[key] = box
    else:
        supported(False)  # Missing end of file command.
    supported(region is None)
    return len(live)


def verify_artwork(archive,spec,parts):
    from pathlib import Path
    files={}
    for info in archive.infolist():
        if not info.is_dir():
            files.setdefault(Path(info.filename).suffix.lower(),[]).append(info)
    allowed=spec.get("allow_empty_copper",[])
    if allowed and not spec.get("allow_empty_copper_reason","").strip():
        raise ValueError("allow_empty_copper_reason required")
    layers={1:".gtl",2:".gbl",**{i:f".g{i-14}" for i in range(15,45)}}
    for layer in spec["stackup"]:
        if not files.get(layers.get(layer)):
            raise ValueError(f"missing_gerber_copper_layer {layer}")
    for layer in spec["stackup"]:
        if any(not gerber_graphics(archive.read(f)) for f in files[layers[layer]]) and layer not in allowed:
            raise ValueError(f"empty_copper_layer {layer}")
    expected=Counter()
    for part in parts:
        config=spec["components"].get(part["ref"],{})
        if config.get("dnp") or config.get("bom_exclude"):
            continue
        exemptions = config.get("no_paste_pads", {})
        require(isinstance(exemptions,dict), "invalid no_paste_pads")
        if exemptions:
            require(config.get("no_paste_reason","").strip(), "no_paste_reason required")
        for side,count in exemptions.items():
            require(side in part["smd_pads"] and type(count) is int and 0<=count<=part["smd_pads"][side],
                    "invalid no_paste_pads count")
        expected.update(part["smd_pads"])
        expected.subtract(exemptions)
    issues, warnings = [], []
    require(spec.get("require_outline_and_drill", True) is True, "outline and drill checks cannot be disabled")
    outlines = files.get(".gko", []) + files.get(".gm1", [])
    if not outlines:
        issues.append(["missing_outline_layer"])
    for entry in outlines:
        if not closed_gerber_outline(archive.read(entry)):
            issues.append(["invalid_outline_layer", entry.filename])
    drills = files.get(".drl", [])
    no_drill = spec.get("allow_no_drill") is True
    if no_drill:
        reason = spec.get("no_drill_reason")
        require(clean_line(reason) and reason.strip(), "no_drill_reason required")
        warnings.append(["no_drill_manual_review_required", reason])
        for ref, component in spec["components"].items():
            count = component.get("through_hole_pads", 0)
            if type(count) is not int or count != 0:
                issues.append(["no_drill_conflicts_with_through_hole_pads", ref])
    if not drills and not no_drill:
        issues.append(["missing_drill_file"])
    for entry in drills:
        status = drill_program_status(archive.read(entry))
        if no_drill and status not in ("empty", "invalid"):
            issues.append(["no_drill_conflicts_with_drill_program", entry.filename])
        if status == "invalid" or (status == "empty" and not no_drill):
            issues.append(["invalid_drill_file", entry.filename])
    for side,ext in [("top",".gtp"),("bottom",".gbp")]:
        layers_on_side = files.get(ext, [])
        try:
            require(len(layers_on_side) <= 1, "paste_geometry_indeterminate")
            openings = paste_openings(archive.read(layers_on_side[0])) if layers_on_side else 0
        except ValueError as exc:
            issues.append(["paste_geometry_indeterminate", side, str(exc)])
            continue
        counts = {"expected":expected[side], "observed":openings}
        if openings<expected[side]:
            issues.append(["missing_paste_aperture",side,counts])
        elif openings>expected[side]:
            warnings.append(["paste_aperture_excess",side,counts])
    return issues,warnings


def placement_export(raw, excluded, columns):
    if not excluded:
        return raw
    delimiter="\t" if "\t" in raw.splitlines()[0] else ","
    reader=csv.DictReader(io.StringIO(raw),delimiter=delimiter)
    ref=(columns or {}).get("ref","Designator")
    if ref not in reader.fieldnames and not (columns or {}).get("ref") and "位号" in reader.fieldnames:
        ref = "位号"
    if ref not in reader.fieldnames:
        raise ValueError("unsupported pick-and-place designator column")
    out=io.StringIO()
    writer=csv.DictWriter(out,fieldnames=reader.fieldnames,delimiter=delimiter)
    writer.writeheader()
    for row in reader:
        refs = re.findall(r"[^,;\s]+",row[ref])
        kept = [r for r in refs if r not in excluded]
        if refs and not kept:
            continue
        if kept != refs:
            row[ref] = ",".join(kept)
        writer.writerow(row)
    return out.getvalue()

def verify(parts,bom,cpl,columns=None):
    cols={"ref":"Designator","side":"Layer","angle":"Rotation","x":"Mid X","y":"Mid Y","dnp":"DNP","mpn":"MPN","lcsc":"LCSC",**(columns or {})}
    issues=[]
    def decode(contents,kind):
        if isinstance(contents,bytes):
            contents=decode_csv(contents)
        text=contents.lstrip("\ufeff")
        rows=csv.DictReader(io.StringIO(text),delimiter="\t" if "\t" in text.split("\n",1)[0] else ",")
        aliases={"ref":["位号"],"side":["层","层别","面别"],"angle":["角度","旋转"],"x":["中心X","中心 X"],"y":["中心Y","中心 Y"],
                 "mpn":["Manufacturer Part","制造商料号","制造商编号"],"lcsc":["Supplier Part","供应商料号","供应商编号"],"dnp":["不装配"]}
        rename={alias:cols[key] for key,names in aliases.items() for alias in names if cols[key] not in rows.fieldnames}
        rows.fieldnames=[rename.get(k.strip(),k.strip()) for k in (rows.fieldnames or [])]
        required=["ref"]+(["side","angle","x","y"] if kind=="cpl" else [])
        if any(cols[k] not in (rows.fieldnames or []) for k in required):
            raise ValueError("unsupported "+kind+" columns")
        values={}
        for row in rows:
            refs = re.findall(r"[^,;\s]+", row[cols["ref"]])
            if not refs:
                issues.append([kind,"","duplicate_or_empty"])
            for ref in refs:
                if ref in values:
                    issues.append([kind,ref,"duplicate_or_empty"])
                values[ref]=row
        return values
    b,c=decode(bom,"bom"),decode(cpl,"cpl")
    assembled={r for r,v in parts.items() if not v.get("dnp") and not v.get("bom_exclude")}
    for ref in sorted(parts.keys()|b.keys()|c.keys()):
        if parts.get(ref,{}).get("bom_exclude") and ref in b:
            issues.append(["bom",ref,"excluded_component"])
        dnp=b.get(ref,{}).get(cols["dnp"],"").lower().strip()
        if ref in b and dnp not in ("","0","no","false","1","yes","true","dnp"):
            issues.append(["bom",ref,"unknown_dnp"])
        populated=ref in b and dnp not in ("1","yes","true","dnp")
        if populated!=(ref in assembled) or (ref in b and ref not in parts):
            issues.append(["bom",ref,"assembly_or_dnp"])
        if (ref in c)!=(ref in assembled):
            issues.append(["cpl",ref,"assembly_or_dnp"])
        if ref in assembled:
            no_lcsc=parts[ref].get("no_lcsc_reason")
            if no_lcsc is not None:
                require(isinstance(no_lcsc,str) and no_lcsc.strip(),"no_lcsc_reason required")
            for field in ("mpn","lcsc"):
                expected=parts[ref].get(field)
                actual=(b.get(ref,{}).get(cols[field]) or "").strip()
                if field=="lcsc" and no_lcsc and not (expected or "").strip():
                    if actual:
                        issues.append(["bom",ref,field])
                    continue
                if not expected or not expected.strip() or expected.strip()!=actual:
                    issues.append(["bom",ref,field])
        if ref not in assembled or ref not in c:
            continue
        part,row=parts[ref],c[ref]
        side=row[cols["side"]].strip().lower()
        if part["side"].lower()!={"t":"top","b":"bottom","顶层":"top","底层":"bottom"}.get(side,side):
            issues.append(["cpl",ref,"side"])
        for axis in ("x","y"):
            pos=float(row[cols[axis]].strip().lower().removesuffix("mm"))
            if not isfinite(pos) or abs(pos-part[axis+"_mm"])>0.010000000001:
                issues.append(["cpl",ref,axis])
        if part.get("polarized") or part.get("asymmetric"):
            angle=float(row[cols["angle"]])
            if not isfinite(angle) or "pin1_rotation" not in part or abs((angle-part["pin1_rotation"]+180)%360-180)>0.1:
                issues.append(["cpl",ref,"pin1_rotation"])
    visual=[{"ref":r,"view":p["side"],"x_mm":p["x_mm"],"y_mm":p["y_mm"],"question":"Confirm pin 1 and polarity against assembly drawing"} for r,p in parts.items()
            if not p.get("dnp") and not p.get("bom_exclude") and (p.get("polarized") or p.get("asymmetric"))]
    return {"passed":not issues,"issues":issues,"visual_review":visual}

def convert(value, source, target):
    return finite(value) * (0.0254 if source == "pcb" else 1 / 0.0254)


def norm_pcb_net(name):
    return name.strip().upper() if isinstance(name, str) else ""


def same_pcb_net(a, b):
    na, nb = norm_pcb_net(a), norm_pcb_net(b)
    return bool(na and na == nb)


def ring(source):
    if (len(source)>=5 and source[0]=="R"
            and all(isinstance(v,(int,float)) and not isinstance(v,bool) for v in source[1:5])
            and source[3]>0 and source[4]>0
            and not (source[5] if len(source)>5 else 0)
            and (len(source)<7 or source[6] in (0,1,False,True,None))
            and not any(source[7:])):
        x,y,w,h=source[1:5]
        return [(x,y),(x+w,y),(x+w,y-h),(x,y-h)]
    points,curves=polygon_path(source)
    if curves:
        raise ValueError("curved polygon requires boundary checks")
    return points


def polygon_path(source):
    """Return chord vertices and conservative boxes enclosing each arc and chord."""
    if len(source)<6 or not all(type(v) in (int,float) for v in source[:2]):
        raise ValueError("unsupported polygon path")
    pts=[tuple(source[:2])]
    boxes=[]
    i=2
    while i<len(source):
        cmd=source[i]
        if cmd in ("L","ARC"):
            i+=1
        elif type(cmd) in (int,float) and i>2:
            cmd="L"
        else:
            raise ValueError("unsupported polygon command")
        count=3 if cmd=="ARC" else 2
        args=source[i:i+count]
        if len(args)!=count or not all(type(v) in (float,int) for v in args):
            raise ValueError("incomplete polygon command")
        i+=count
        u,v=args[-2:]
        if cmd=="ARC":
            angle=args[0]
            if not 0<abs(angle)<=180:
                raise ValueError("unsupported arc sweep")
            x,y=pts[-1]
            m=dist((x,y),(u,v))*tan(radians(abs(angle))/4)/2
            left,right=min(x,u)-m,max(x,u)+m
            bottom,top=min(y,v)-m,max(y,v)+m
            boxes.append([(left,bottom),(right,bottom),(right,top),(left,top)])
        pts.append((u,v))
    if pts[0]==pts[-1]:
        pts.pop()
    if len(pts)<3:
        raise ValueError("degenerate polygon")
    return pts,boxes


def edges(points):
    return zip(points,points[1:]+points[:1])


def clear_of_circle(a,b,center,radius):
    dx,dy=b[0]-a[0],b[1]-a[1]
    t=max(0,min(1,((center[0]-a[0])*dx+(center[1]-a[1])*dy)/(dx*dx+dy*dy)))
    return dist((a[0]+t*dx,a[1]+t*dy),center)>radius


def interior(point,loops):
    x,y=point
    return sum((a[1]>y)!=(b[1]>y) and x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0]
               for loop in loops for a,b in edges(loop))%2==1


def intersects(a,b,c,d):
    def turn(p,q,r):
        return (q[0]-p[0])*(r[1]-p[1])-(q[1]-p[1])*(r[0]-p[0])
    return (all(max(min(a[i],b[i]),min(c[i],d[i]))<=min(max(a[i],b[i]),max(c[i],d[i])) for i in (0,1))
            and turn(a,b,c)*turn(a,b,d)<=0 and turn(c,d,a)*turn(c,d,b)<=0)


def reference_ok(path, fills, req, plane_layer):
    continuous=False
    for fill in fills:
        if fill["layer"]!=plane_layer or not same_pcb_net(fill.get("net"),req["plane_net"]) or not fill["filled"]:
            continue
        try:
            scale=fill.get("unit_mil",1)
            if scale not in (1,10):
                continue
            loops=[]
            holes=[]
            boxes=[]
            for index,s in enumerate(fill["loops"]):
                coords = s[:2]+s[3:] if len(s)==5 and s[2]=="L" else s
                if (index>0 and len(coords)==4 and all(type(v) in (int,float) for v in coords)
                        and coords[:2]!=coords[2:]):
                    continue
                if (index>0 and len(s)==10 and s[2]==s[6]=="ARC" and s[3]==s[7]
                        and abs(s[3])==180 and s[:2]==s[-2:]):
                    center=tuple(scale*(s[i]+s[i+4])/2 for i in (0,1))
                    holes.append((center,scale*dist(s[:2],s[4:6])/2))
                else:
                    if s and s[0]=="R":
                        points=ring(s)
                    else:
                        points,curves=polygon_path(s)
                        boxes.extend([[(x*scale,y*scale) for x,y in box] for box in curves])
                    loops.append([(x*scale,y*scale) for x,y in points])
        except ValueError:
            continue
        if any(interior(p,[box]) for p in path for box in boxes) or any(
                intersects(a,b,c,d) for a,b in zip(path,path[1:]) for box in boxes for c,d in edges(box)):
            continue
        if any(not clear_of_circle(a,b,c,r) for c,r in holes for a,b in zip(path,path[1:])):
            continue
        if all(interior(p,loops) for p in path) and not any(intersects(a,b,c,d) for a,b in zip(path,path[1:])
                for loop in loops for c,d in edges(loop)):
            continuous=True
            break
    return continuous


def via_position(via):
    if "x_mm" in via:
        return tuple(convert(via[k],"mm","pcb") for k in ("x_mm","y_mm"))
    return xy([via["x"],via["y"]])


def inspect(requests,lines,fills,vias=()):
    results=[]
    for req in requests:
        waive = req.get("allow_split_reference", False)
        if waive is not False:
            require(waive is True, "allow_split_reference must be boolean")
            require(isinstance(req.get("split_reason"), str) and req["split_reason"].strip(),
                    "split_reason required")
        result={"id":req["id"],"passed":False}
        graph=defaultdict(list)
        def grid(point):
            return tuple(round(v,4) for v in point)
        start,end=[grid(convert(v,"mm","pcb") for v in req[k]) for k in ("start_mm","end_mm")]
        segments = defaultdict(list)
        points = defaultdict(set)
        layers = {line["layer"] for line in lines if same_pcb_net(line.get("net"), req["net"])}
        start = (*start, req["layer"])
        end = (*end, req.get("end_layer", req["layer"]))
        other_layer = bool(layers - {req["layer"]})
        for line in lines:
            if same_pcb_net(line.get("net"), req["net"]):
                layer = line["layer"]
                a,b = map(grid,(line["start"],line["end"]))
                segments[layer].append((a,b))
                points[layer].update((a,b))
        # Keep trace geometry fixed. Snap SDK readback anchors to this net's endpoints only.
        endpoints = {layer: set(nodes) for layer,nodes in points.items()}
        def anchor(pos,layer):
            nodes = endpoints.get(layer,())
            nearest = min(nodes,key=lambda p:(dist(p,pos),p),default=None)
            if nearest is not None and dist(nearest,pos)<=0.15+1e-10:
                pos = nearest
            points[layer].add(pos)
            return (*pos,layer)
        start = anchor(start[:2],start[2])
        end = anchor(end[:2],end[2])
        for via in vias:
            if not same_pcb_net(via.get("net"), req["net"]):
                continue
            pos = grid(via_position(via))
            connected = sorted(layers.intersection(via.get("layers", layers)))
            nodes = [anchor(pos,layer) for layer in connected]
            for p,q in zip(nodes,nodes[1:]):
                graph[p].append(q)
                graph[q].append(p)
        for layer, pairs in segments.items():
            for a,b in pairs:
                length = dist(a,b)
                if not length:
                    continue
                cuts = sorted((*p,layer) for p in points[layer] if
                              all(min(a[i],b[i])<=p[i]<=max(a[i],b[i]) for i in (0,1))
                              and abs(turn(a,b,p))<=1e-6*length)
                for p,q in zip(cuts,cuts[1:]):
                    graph[p].append(q)
                    graph[q].append(p)
        endpoints_supported=start in graph and end in graph and start!=end
        queue=[(0,start)]
        parent={start:None}
        costs={start:0}
        while queue:
            length,p=heappop(queue)
            if length>costs[p]:
                continue
            if p==end:
                break
            for q in graph[p]:
                n=length+(dist(p[:2],q[:2]) if p[2]==q[2] else 0)
                if n<costs.get(q,float("inf")):
                    parent[q],costs[q]=p,n
                    heappush(queue,(n,q))
        if end not in parent and "end_layer" not in req:
            candidates = [p for p in costs if p[:2] == end[:2]]
            if len(candidates) == 1:
                end = candidates[0]
        if end not in parent or start==end:
            result["reason"]="open_trace_path" if endpoints_supported and not other_layer else "unsupported_multilayer_or_endpoint"
        else:
            path=[]
            p=end
            while p is not None:
                path.append(p)
                p=parent[p]
            length=convert(costs[end],"pcb","mm")
            result["length_mm"]=length
            continuous = True
            for p,q in zip(path,path[1:]):
                if p[2] == q[2]:
                    plane = req.get("plane_layers", {}).get(str(p[2]), req.get("plane_layer"))
                    if plane is None or plane == p[2] or not reference_ok([p[:2],q[:2]], fills, req, plane):
                        continuous = False
                        break
            if waive and not continuous:
                result.update(split_reference_waived=True, split_reason=req["split_reason"].strip())
            result.update(reference_continuous=continuous, passed=(continuous or waive) and length<=req["max_mm"])
            if "allowed_layers" in req:
                used = {p[2] for p,q in zip(path,path[1:]) if p[2]==q[2]}
                forbidden = sorted(used.difference(req["allowed_layers"]))
                if forbidden:
                    result.update(passed=False,disallowed_layers=forbidden)
        results.append(result)
    return results



VERSION = "p2a.1"
TOPICS = {
    "pins": r"pin\s*(?:configuration|out|description|functions?)",
    "application": r"(?:typical application|reference circuit)",
    "package": r"(?:package (?:outline|information|dimensions)|mechanical|card\s*dimensions|physical\s*dimensions|pad\s*(?:assignment|dimensions))",
    "layout": r"layout (?:guidelines|example|recommendations)",
}


def topic(title):
    title = re.sub(r"^\s*(?:\d+[.\d]*\s+)?", "", title)
    if re.search(r"\.{2,}|\s\d+\s*$", title):
        return None
    return next((k for k, pattern in TOPICS.items() if re.match(pattern, title, re.I)), None)


def outline(reader, nodes):
    for item in nodes:
        if isinstance(item, list):
            yield from outline(reader, item)
        elif section := topic(item.title):
            page = reader.get_destination_page_number(item)
            if page is not None and page >= 0:
                yield section, page + 1


def parse(reader):
    texts = [page.extract_text() or "" for page in reader.pages]
    hits = list(outline(reader, reader.outline))
    captions = {}
    for page, text in enumerate(texts, 1):
        lines = text.splitlines()
        if any(re.fullmatch(r"(?:table of )?contents", s.strip(), re.I) for s in lines):
            continue
        for line in lines:
            if section := topic(line):
                hits.append((section, page))
            cap = re.match(r"^\s*(Figure|Table)\s+([\d.-]+)\b", line, re.I)
            if cap:
                captions.setdefault((cap[1].lower(), cap[2].rstrip(".")), set()).add(page)
    selected = []
    for section in TOPICS:
        pages = [p for k, p in hits if k == section]
        if pages and pages[0] not in selected:
            selected.append(pages[0])
    for _, page in hits:
        if page not in selected and len(selected) < 6:
            selected.append(page)
    initial = sorted(selected)
    reasons = {}
    for page in selected:  # Follow transitive references once per page.
        targets = set()
        for number in re.findall(r"\b(?:see|on|refer to)\s+page\s+(\d+)", texts[page-1], re.I):
            labels = reader.page_labels
            matches = [i for i,label in enumerate(labels,1) if label == number]
            targets.update(matches)
        for kind, number in re.findall(r"\b(figure|table)\s+(\d+(?:[.-]\d+)*)", texts[page-1], re.I):
            targets.update(captions.get((kind.lower(), number), ()))
        for dest in sorted(targets - {page}):
            reasons.setdefault(dest, set()).add(page)
            if dest not in selected:
                selected.append(dest)
    pins, rules = [], []
    for section, page in sorted(set(hits)):
        if page not in selected:
            continue
        for line in texts[page-1].splitlines():
            source = {"page": page, "quote": line.strip()}
            if section == "pins":
                pin = re.fullmatch(r"\s*(\d+)\s+([A-Z][A-Z0-9_/+-]*)\s*", line)
                if pin:
                    pins.append(dict(source, id="pin-"+pin[1], pin=pin[1], name=pin[2]))
            if section == "layout" and re.search(r"\b(place|keep|must|should|shall)\b", line, re.I):
                rule = dict(source, id="rule-"+sha256((str(page)+line).encode()).hexdigest()[:12],
                            authority="manufacturer_required" if re.search(r"\b(must|shall)\b",line,re.I) else "manufacturer_recommended")
                bound = re.search(r"\b(?:at most|no more than)\s+(\d+(?:\.\d+)?)\s*mm\b", line,re.I)
                if bound:
                    rule["max_mm"] = float(bound[1])
                rules.append(rule)
    manifest = {"initial": initial, "pages": sorted(selected), "topics": sorted(set(hits)),
                "references": {p: sorted(v) for p,v in reasons.items()},
                "status": "sliced" if selected else "insufficient_evidence"}
    return manifest, pins, rules


def requested_pages(value,total):
    pages=set()
    if value is not None:
        for token in value.split(","):
            match=re.fullmatch(r"([0-9]+)(?:-([0-9]+))?",token.strip())
            if not match:
                raise ValueError("invalid --pages range")
            start=int(match[1])
            end=int(match[2] or match[1])
            if not 1<=start<=end<=total:
                raise ValueError(f"--pages must be within 1-{total} in ascending ranges")
            pages.update(range(start,end+1))
    return pages


def write_slice(reader,pages,path):
    from pypdf import PdfWriter
    writer=PdfWriter()
    for page in pages:
        writer.add_page(reader.pages[page-1])
    writer.write(path)




def slice_pdf(a):
    from pypdf import PdfReader
    pdf = Path(a.pdf)
    reader = PdfReader(pdf)
    extra = requested_pages(a.pages, len(reader.pages))
    manifest, pins, rules = parse(reader)
    pages = sorted(set(manifest["pages"]) | extra)
    require(pages and all(v.strip() for v in (a.vendor, a.mpn, a.package)), "missing pages or PDF identity")
    dest = Path(a.out_dir)
    targets = [safe_output(dest / name, Path(name).suffix) for name in
               ("slices.pdf", "slices_manifest.json", "pin_truth.json", "layout_rules.json")]
    dest.mkdir(exist_ok=True, parents=True)
    manifest.update(pages=pages, status="sliced", vendor=a.vendor, full_mpn=a.mpn,
                    package=a.package, pdf_sha256=sha256(pdf.read_bytes()).hexdigest())
    with TemporaryDirectory(dir=dest) as tmp:
        staged = Path(tmp)
        write_slice(reader, pages, staged / targets[0].name)
        for target, data in zip(targets[1:], (manifest, {"candidates": pins, "verified": []},
                                              {"candidates": rules, "verified": []})):
            (staged / target.name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
        for target in targets:
            with target.open("xb") as output:
                output.write((staged / target.name).read_bytes())
    return {"ok": True, "pages": pages}


def near(a,b):
    if len(a)>len(b):
        return near(b,a)
    if len(a)==len(b):
        return sum(x!=y for x,y in zip(a,b))==1
    return len(b)==len(a)+1 and any(a==b[:i]+b[i+1:] for i in range(len(b)))


def resistance_ohms(text, *, allow_bare_zero=False):
    text = text.strip()
    if allow_bare_zero and re.fullmatch(r"0+(?:\.0+)?", text):
        return 0.0
    # Remove only documented trailing tolerance/power tokens, preserving spaced units.
    main = re.sub(r"(?:\s+(?:[±+]?\d+(?:\.\d+)?%|\d+(?:/\d+|\.\d+)?W))+$", "", text, flags=re.I)
    if re.fullmatch(r"(?:R|RES[_-]?)?(?:01005|0201|0402|0603|0805|1206|1210|1812|2010|2512)", main, re.I):
        return None
    rkm = re.fullmatch(r"(\d*)([RKMΩ])(\d+)", main, re.I)
    if rkm:
        number = (rkm[1] or "0") + "." + rkm[3]
        factor = {"R":1, "Ω":1, "K":1e3, "M":1e6}[rkm[2].upper()]
    else:
        explicit = re.fullmatch(r"(\d+(?:\.\d+)?|\.\d+)\s*(mΩ|mR|milliohms?|R|Ω|欧(?:姆)?|ohms?|k|kΩ|kR|kohms?|千欧|M|MΩ|MR|Mohms?|兆欧|G|GΩ)", main, re.I)
        if not explicit:
            return None
        number, unit = explicit.groups()
        if unit in ("mΩ","mR","mr","mω") or unit.lower().startswith("milli"):
            factor = 0.001
        elif unit.upper().startswith(("K","千")):
            factor = 1e3
        elif unit.upper().startswith(("M","兆")):
            factor = 1e6
        elif unit.upper().startswith("G"):
            factor = 1e9
        else:
            factor = 1
    ohms = float(number) * factor
    if not math.isfinite(ohms) or (ohms == 0 and re.search(r"[1-9]",number)):
        return None
    return ohms


def capacitance_farads(text):
    text = text.strip()
    main = re.sub(r"(?:\s+(?:[±+]?\d+(?:\.\d+)?%|\d+(?:\.\d+)?\s*V|X[578][R-U]|C0G|NP0|Y5V|01005|0201|0402|0603|0805|1206|1210))+$",
                  "", text, flags=re.I)
    rkm = re.fullmatch(r"(\d*)([pnuµμm])(\d+)\s*F?", main, re.I)
    if rkm:
        number = (rkm[1] or "0") + "." + rkm[3]
        unit = rkm[2]
    else:
        explicit = re.fullmatch(r"(\d+(?:\.\d+)?|\.\d+)\s*(pF|nF|uF|µF|μF|mF|F)", main, re.I)
        if not explicit:
            return None
        number, unit = explicit.groups()
        unit = unit[0] if len(unit) > 1 else "F"
    factor = {"p":1e-12, "n":1e-9, "u":1e-6, "µ":1e-6, "μ":1e-6, "m":1e-3, "f":1.0}[unit.lower()]
    farads = float(number) * factor
    if not math.isfinite(farads) or farads <= 0:
        return None
    return farads


def parse_netlist_graph(data):
    require(isinstance(data,dict) and ("components" in data or isinstance(data.get("parts"),dict)),
            "JSON component netlist required")
    parts = dict(data.get("parts", {}))
    nets = defaultdict(set)
    owners = {}
    def attach(net,ref,pin):
        require(isinstance(net,str) and net.strip() and ref and pin, "invalid pin")
        key = (ref,str(pin))
        require(key not in owners, "duplicate or conflicting pin")
        owners[key] = net
        nets[net].add(key)
    if "components" in data:
        for item in data["components"].values():
            ref = item["props"]["Designator"]
            require(ref not in parts, "duplicate designator")
            parts[ref] = item
            for pin in item["pinInfoMap"].values():
                if pin["net"]:
                    attach(pin["net"],ref,pin["number"])
    else:
        for name,pins in data["nets"].items():
            require(isinstance(pins,list) and pins, "net has no pins")
            for pin in pins:
                if isinstance(pin,str):
                    ref,number = re.split(r"[.:]",pin,maxsplit=1)
                else:
                    ref,number = pin["ref"],pin["pin"]
                attach(name,ref,number)
    require(nets, "empty netlist")
    return parts, nets, owners


def passive_pair_counts(parts, owners):
    by_ref = defaultdict(list)
    for (ref, _), name in owners.items():
        by_ref[ref].append(name)
    grouped = defaultdict(Counter)
    for ref, names in by_ref.items():
        if len(names) != 2 or names[0] == names[1]:
            continue
        if re.fullmatch(r"C\d+", ref, re.I):
            kind, parser, unit = "C", capacitance_farads, "F"
        elif re.fullmatch(r"R\d+", ref, re.I):
            kind, parser, unit = "R", lambda s: resistance_ohms(s, allow_bare_zero=True), "Ω"
        else:
            continue
        part = parts.get(ref, {})
        parsed_val = None
        raw_fallback = None
        for props in (part.get("props", {}), part):
            if not isinstance(props, dict):
                continue
            for key in ("Value", "value", "LCSC Part Name", "Manufacturer Part", "DeviceName"):
                val = props.get(key)
                if isinstance(val, (str, int, float)) and not isinstance(val, bool):
                    text = str(val).strip()
                    if text and not text.startswith("={"):
                        if raw_fallback is None and key in ("Value", "value"):
                            raw_fallback = text
                        cand = parser(text) if kind == "C" else resistance_ohms(text, allow_bare_zero=key in ("Value", "value"))
                        if cand is not None:
                            parsed_val = f"{cand:.4g}{unit}"
                            break
            if parsed_val is not None:
                break
        token = parsed_val or (f"raw:{raw_fallback}" if raw_fallback else "unspecified")
        grouped[frozenset(names)][(kind, token)] += 1
    return grouped


def parse_net_pairs(spec, error_msg):
    pairs = set()
    for pair in (spec or "").split(","):
        if pair.strip():
            names = [v.strip() for v in pair.split(":")]
            require(len(names)==2 and all(names) and names[0]!=names[1], error_msg)
            pairs.add(frozenset(names))
    return pairs


def read_netlist(path):
    path = Path(path).resolve()
    raw = path.read_bytes()
    data = decode_json(raw)
    if isinstance(data, dict) and ("rea_handoff_version" in data or
            {"net_groups", "quarantined_continuity_pairs"} <= data.keys()):
        require(data.get("rea_handoff_version") == 1 and path.name == "reconstructed-netlist.json"
                and path.parent.name == "derived", "current reverse case export required")
        receipt = read_json(path.with_name("netlist-handoff.json"))
        dossier = path.parent.parent / "hardware-dossier.json"
        require(receipt.get("netlist_sha256") == sha256(raw).hexdigest()
                and receipt.get("dossier_sha256") == sha256(dossier.read_bytes()).hexdigest(),
                "stale reverse netlist handoff")
    return parse_netlist_graph(data)


def netlist(a):
    parts, nets, owners = read_netlist(a.netlist)
    issues = []
    prefixes = tuple(p.strip() for p in (a.allow_single_pin_prefix or "").split(",") if p.strip())
    for name,pins in nets.items():
        if len(pins)==1 and not name.startswith(prefixes):
            issues.append(["single_pin_net",name])
        if name.upper() in {"FB","COMP","SW"} and len({r for r,p in pins if re.match(r"^(U|IC)\d",r,re.I)})>1:
            issues.append(["private_net_collision",name])
    for x,y in combinations(sorted(nets),2):
        if min(len(nets[x]),len(nets[y]))==1 and near(x,y):
            issues.append(["near_miss_net_typo",x,y])
    bridges = defaultdict(set)
    by_ref = defaultdict(list)
    for (ref,pin),name in owners.items():
        by_ref[ref].append(name)
    allowed = parse_net_pairs(a.allow_bridged_pair, "invalid bridge pair")
    for ref,names in by_ref.items():
        if len(names)!=2 or names[0]==names[1]:
            continue
        if re.fullmatch(r"R\d+",ref,re.I):
            part = parts.get(ref,{})
            values = []
            for props in (part.get("props",{}),part):
                for key in ("Value","value","LCSC Part Name","Manufacturer Part","DeviceName"):
                    value = props.get(key)
                    if isinstance(value,(str,int,float)) and not isinstance(value,bool):
                        text = str(value).strip()
                        if text and not text.startswith("={"):
                            values.append(resistance_ohms(text, allow_bare_zero=key in ("Value","value")))
            if not values:
                issues.append(["missing_resistor_value",ref])
                continue
            if all(value is None for value in values):
                issues.append(["unknown_resistor_value",ref])
                continue
            if 0.0 not in values:
                continue
        elif not re.fullmatch(r"(L|FB|B)\d+",ref,re.I):
            continue
        x,y = names
        bridges[x].add(y)
        bridges[y].add(x)
    groups = []
    remaining = set(bridges)
    while remaining:
        queue = [min(remaining)]
        group = set(queue)
        while queue:
            for name in bridges[queue.pop()] - group:
                group.add(name)
                queue.append(name)
        remaining -= group
        groups.append(sorted(group))
        if any(frozenset((x,y)) not in allowed for x in group for y in bridges[x]):
            issues.append(["unapproved_bridged_domain",sorted(group)])
    if getattr(a, "reference_netlist", None):
        ref_parts, ref_nets, ref_owners = read_netlist(a.reference_netlist)
        waived_diffs = parse_net_pairs(getattr(a, "allow_reference_diff", None), "invalid reference diff pair")
        ref_grouped = passive_pair_counts(ref_parts, ref_owners)
        cur_grouped = passive_pair_counts(parts, owners)
        mapping = read_json(a.reference_net_map) if getattr(a,"reference_net_map",None) else {}
        require(isinstance(mapping,dict) and all(k in ref_nets and v in nets for k,v in mapping.items()),"invalid reference net map")
        names = {k:mapping.get(k,k) for k in ref_nets}
        require(len(set(names.values()))==len(names),"ambiguous reference net map")
        ref_grouped = {frozenset(names[k] for k in pair):counts for pair,counts in ref_grouped.items()}
        common_nets = set(names.values()) & set(nets)
        unmatched = sorted(sorted(pair) for pair in ref_grouped if not pair <= common_nets)
        for pair in unmatched:
            if frozenset(pair) not in waived_diffs:
                issues.append(["unmatched_reference_pair",pair])
        fmt = lambda cnt: [f"{k}:{v}x{n}" for (k, v), n in sorted(cnt.items())]
        for pair in sorted(set(ref_grouped) | set(cur_grouped), key=lambda s: sorted(s)):
            if not (pair <= common_nets) or pair in waived_diffs:
                continue
            ref_cnt = ref_grouped.get(pair, Counter())
            cur_cnt = cur_grouped.get(pair, Counter())
            if ref_cnt != cur_cnt:
                issues.append(["reference_passive_mismatch", sorted(pair), fmt(ref_cnt), fmt(cur_cnt)])
    return {"ok": not issues, "issues": issues, "bridged_domains": groups, "unmatched_reference_pairs":unmatched if getattr(a,"reference_netlist",None) else []}


SCH_FANOUT_VECTORS = {0: (1, 0), 90: (0, 1), 180: (-1, 0), 270: (0, -1)}
SCH_GROUND_RE = re.compile(r"^(?:[ADPS]?GND\d*|GND_[A-Z0-9_]+|[AD]?VSS\d*|EARTH|CHASSIS)$", re.I)
SCH_POWER_RE = re.compile(
    r"^(?!.*_(?:DET|SENSE|EN|PG|GOOD|FLT|FAULT|OK|MON|FB|SW|COMP|CTRL|SEL)$)"
    r"[+-]?(?:\d+(?:[._]\d+)?V\d*|V(?:CC|DD|BUS|IN|OUT|SYS|BAT|CORE|IO|REF|PP)[A-Z0-9_.]*|[ADPS]V(?:CC|DD)[A-Z0-9_.]*)$",
    re.I,
)


def classify_schematic_net(name, power_set, ground_set, signal_set):
    upper = name.strip().upper()
    if name in ground_set or upper in ground_set or SCH_GROUND_RE.fullmatch(name.strip()):
        return "ground"
    if name in signal_set or upper in signal_set:
        return "signal"
    if name in power_set or upper in power_set or SCH_POWER_RE.fullmatch(name.strip()):
        return "power"
    return "signal"


def sch_pt(x, y):
    return (round(float(finite(x)), 3), round(float(finite(y)), 3))


def sch_norm_angle(value):
    deg = finite(value)
    rounded = round(deg)
    require(abs(deg - rounded) <= 1e-6 and rounded % 90 == 0, "schematic angle must be a multiple of 90")
    return rounded % 360


def sch_point_on_orth_seg(pt, a, b, tol=1e-3):
    px, py = pt
    ax, ay = a
    bx, by = b
    if abs(ax - bx) <= tol:
        lo, hi = (ay, by) if ay <= by else (by, ay)
        return abs(px - ax) <= tol and lo + tol < py < hi - tol
    if abs(ay - by) <= tol:
        lo, hi = (ax, bx) if ax <= bx else (bx, ax)
        return abs(py - ay) <= tol and lo + tol < px < hi - tol
    return False


def sch_rects_overlap(a, b, tol=1e-3):
    return (a[0] < b[2] - tol and b[0] < a[2] - tol
            and a[1] < b[3] - tol and b[1] < a[3] - tol)


def sch_seg_hits_rect(a, b, rect, tol=1e-3):
    x1, y1 = min(a[0], b[0]), min(a[1], b[1])
    x2, y2 = max(a[0], b[0]), max(a[1], b[1])
    return (x2 > rect[0] + tol and x1 < rect[2] - tol
            and y2 > rect[1] + tol and y1 < rect[3] - tol)


def sch_box_tuple(raw):
    require(isinstance(raw, dict), "invalid bbox")
    x1 = finite(raw["min_x"])
    y1 = finite(raw["min_y"])
    x2 = finite(raw["max_x"])
    y2 = finite(raw["max_y"])
    require(x2 >= x1 and y2 >= y1, "invalid bbox bounds")
    return (x1, y1, x2, y2)


def sch_symbol_label_box(sym):
    text = sym["net"]
    w = max(len(text) * 4.2, 6.0)
    h = 5.5
    sx, sy = sym["x"], sym["y"]
    rot = sym["rotation"]
    if sym["kind"] == "netflag":
        is_gnd = sym["sub_type"] in ("Ground", "AnalogGround", "ProtectGround")
        offset = 19.0 if is_gnd else 10.0
        stem_dir = ((270 if is_gnd else 90) + rot) % 360
    elif sym["kind"] == "netlabel":
        offset = 2.0
        stem_dir = sym.get("outward_rot", rot)
    else:
        offset = 22.0
        stem_dir = rot
    if stem_dir == 0:
        return (sx + offset, sy - h / 2, sx + offset + w, sy + h / 2)
    if stem_dir == 180:
        return (sx - offset - w, sy - h / 2, sx - offset, sy + h / 2)
    if stem_dir == 90:
        return (sx - w / 2, sy + offset, sx + w / 2, sy + offset + h)
    return (sx - w / 2, sy - offset - h, sx + w / 2, sy - offset)


def sch_text_box(item):
    if item.get("bbox") is not None:
        return sch_box_tuple(item["bbox"])
    text = str(item.get("text", "")).strip()
    size = float(finite(item.get("font_size", 10)))
    scale = min(max(size, 4.0), 24.0) * 0.55
    w = max(len(text) * scale, 4.0)
    h = max(scale * 1.05, 4.0)
    rot = sch_norm_angle(item.get("rotation", 0))
    if rot in (90, 270):
        w, h = h, w
    x = float(finite(item["x"]))
    y = float(finite(item["y"]))
    return (x - w / 2, y - h / 2, x + w / 2, y + h / 2)


def parse_expected_pin_nets(data):
    require(isinstance(data, dict) and data, "invalid expected netlist")
    if "components" in data or ("parts" in data and "nets" in data):
        parts, _, owners = parse_netlist_graph(data)
        expected = {}
        for ref, item in parts.items():
            if isinstance(item, dict) and isinstance(item.get("pinInfoMap"), dict):
                for p in item["pinInfoMap"].values():
                    expected[(ref, str(p["number"]))] = str(p.get("net") or "").strip()
        for key, net in owners.items():
            expected[key] = net
        return set(parts), expected
    refs = set()
    expected = {}
    for ref, spec in data.items():
        require(isinstance(ref, str) and ref.strip() and isinstance(spec, dict)
                and isinstance(spec.get("nets"), dict), "invalid expected netlist entry")
        refs.add(ref)
        for pin_num, net_name in spec["nets"].items():
            val = str(net_name or "").strip()
            expected[(ref, str(pin_num))] = "" if val.upper() in ("NC", "DNC") else val
    require(expected, "empty expected netlist")
    return refs, expected


def schematic(a):
    data = read_json(a.schematic)
    require(isinstance(data, dict), "invalid schematic evidence")
    official_cache = resolve_official_cache(getattr(a, "official_dir", None))
    subskill_spec = inspect_official_subskill("easyeda-enhanced-schematic-skill", official_cache)

    issues = []
    warnings = []
    verified_subskill = subskill_spec
    try:
        ext_sub = (unwrap_subskill_record(read_json(a.subskill_evidence), "easyeda-enhanced-schematic-skill")
                   if getattr(a, "subskill_evidence", None) else None)
        inline_raw = data.get("subskill") if "subskill" in data else data.get("subskills")
        inline_sub = unwrap_subskill_record(inline_raw, "easyeda-enhanced-schematic-skill")
        v_in = validate_stage4_subskill_record(inline_sub, subskill_spec) if inline_sub is not None else None
        v_ext = validate_stage4_subskill_record(ext_sub, subskill_spec) if ext_sub is not None else None
        if v_in and v_ext:
            require(v_in == v_ext, "stage_4_subskill_evidence_conflict")
        if v_ext or v_in:
            verified_subskill = v_ext or v_in
    except (KeyError, ValueError, TypeError, OSError) as exc:
        issues.append(["subskill_gate_failed", "easyeda-enhanced-schematic-skill", str(exc)])

    NON_ELECTRICAL_ERC_WARN_RULES = {"ATTRMATCHCODE"}
    if "erc" in data and data["erc"] is not None:
        erc = data["erc"]
        if erc is False:
            issues.append(["native_erc_failed", "false"])
        elif isinstance(erc, list) and len(erc) > 0:
            blocking_erc = []
            for item in erc:
                if (isinstance(item, dict)
                        and str(item.get("type") or "").strip().lower() in ("warn", "warning")
                        and str(item.get("rule") or "").strip().upper() in NON_ELECTRICAL_ERC_WARN_RULES):
                    rule_code = str(item.get("rule")).strip().upper()
                    prim_cnt = len(item.get("primitives") or []) if isinstance(item.get("primitives"), list) else 1
                    warnings.append(["native_erc_warning", rule_code, prim_cnt or 1])
                else:
                    blocking_erc.append(item)
            if blocking_erc:
                issues.append(["native_erc_failed", len(blocking_erc)])

    power_set = {str(s).strip() for s in data.get("power_nets", []) if str(s).strip()}
    ground_set = {str(s).strip() for s in data.get("ground_nets", []) if str(s).strip()}
    signal_set = {str(s).strip() for s in data.get("signal_nets", []) if str(s).strip()}

    waivers = {}
    raw_waivers = data.get("fanout_waivers") or {}
    require(isinstance(raw_waivers, dict), "fanout_waivers must be an object")
    for pin_id, wspec in raw_waivers.items():
        require(isinstance(pin_id, str) and "." in pin_id and isinstance(wspec, dict), "invalid fanout_waivers entry")
        wlen = float(finite(wspec.get("length_units")))
        reason = wspec.get("reason")
        require(wlen > 0 and clean_line(reason), f"invalid fanout waiver for {pin_id}")
        waivers[pin_id] = {"length_units": wlen, "reason": reason}

    raw_comps = data.get("components")
    require(isinstance(raw_comps, list) and raw_comps, "missing schematic components")
    comp_map = {}
    comp_bodies = {}
    pin_by_id = {}
    pins_at_vertex = defaultdict(list)
    nc_pins_at_vertex = defaultdict(list)
    for comp in raw_comps:
        require(isinstance(comp, dict) and isinstance(comp.get("ref"), str) and comp["ref"].strip(),
                "invalid schematic component")
        ref = comp["ref"].strip()
        require(ref not in comp_map, f"duplicate schematic designator: {ref}")
        cx, cy = float(finite(comp["x"])), float(finite(comp["y"]))
        crot = sch_norm_angle(comp.get("rotation", 0))
        raw_pins = comp.get("pins")
        require(isinstance(raw_pins, list) and raw_pins, f"component_without_pins: {ref}")
        parsed_pins = []
        seen_pnums = set()
        for p in raw_pins:
            require(isinstance(p, dict) and str(p.get("number", "")).strip(), f"invalid pin on {ref}")
            num = str(p["number"]).strip()
            require(num not in seen_pnums, f"duplicate pin {ref}.{num}")
            seen_pnums.add(num)
            pt = sch_pt(p["x"], p["y"])
            rot = sch_norm_angle(p.get("rotation", 0))
            nc = bool(p.get("no_connect", False))
            pin_id = f"{ref}.{num}"
            rec = {"pin_id": pin_id, "ref": ref, "number": num, "name": str(p.get("name") or ""),
                   "x": pt[0], "y": pt[1], "pt": pt, "rotation": rot, "no_connect": nc}
            parsed_pins.append(rec)
            pin_by_id[pin_id] = rec
            if nc:
                nc_pins_at_vertex[pt].append(rec)
            else:
                pins_at_vertex[pt].append(rec)
        page = str(comp.get("page") or "P1").strip() or "P1"
        for rec in parsed_pins:
            rec["page"] = page
        comp_map[ref] = {"ref": ref, "primitive_id": str(comp.get("primitive_id") or ""),
                         "x": cx, "y": cy, "rotation": crot, "page": page, "pins": parsed_pins}
        if comp.get("body_bbox") is not None:
            comp_bodies[ref] = sch_box_tuple(comp["body_bbox"])
        elif comp.get("bbox") is not None:
            bx1, by1, bx2, by2 = sch_box_tuple(comp["bbox"])
            if bx2 - bx1 > 12.0 and by2 - by1 > 12.0:
                comp_bodies[ref] = (bx1 + 6.0, by1 + 6.0, bx2 - 6.0, by2 - 6.0)
        elif len(parsed_pins) >= 4:
            pxs = [p["x"] for p in parsed_pins]
            pys = [p["y"] for p in parsed_pins]
            if max(pxs) - min(pxs) > 12.0 and max(pys) - min(pys) > 12.0:
                comp_bodies[ref] = (min(pxs) + 4.0, min(pys) + 4.0, max(pxs) - 4.0, max(pys) - 4.0)

    for ref_a, ref_b in combinations(sorted(comp_bodies), 2):
        if sch_rects_overlap(comp_bodies[ref_a], comp_bodies[ref_b]):
            issues.append(["component_overlap", ref_a, ref_b])
    if data.get("sheet_bbox") is not None:
        sx1, sy1, sx2, sy2 = sch_box_tuple(data["sheet_bbox"])
        for ref, (bx1, by1, bx2, by2) in sorted(comp_bodies.items()):
            if bx1 < sx1 - 1e-3 or by1 < sy1 - 1e-3 or bx2 > sx2 + 1e-3 or by2 > sy2 + 1e-3:
                issues.append(["component_outside_sheet_frame", ref])

    raw_syms = data.get("net_symbols") or []
    require(isinstance(raw_syms, list), "net_symbols must be a list")
    symbols = []
    syms_at_vertex = defaultdict(list)
    for idx, s in enumerate(raw_syms):
        require(isinstance(s, dict), "invalid net_symbol")
        sid = str(s.get("id") or f"sym_{idx}")
        kind = str(s.get("kind") or "").strip()
        require(kind in ("netflag", "netlabel", "netport", "offPageConnector"), f"invalid net_symbol kind: {kind}")
        sub_type = str(s.get("sub_type") or ("BI" if kind != "netflag" else "Power")).strip()
        snet = str(s.get("net") or "").strip()
        require(bool(snet), f"net_symbol missing net: {sid}")
        pt = sch_pt(s["x"], s["y"])
        srot = sch_norm_angle(s.get("rotation", 0))
        rec = {"id": sid, "label_id": f"{sid}:{snet}", "kind": kind, "sub_type": sub_type,
               "net": snet, "x": pt[0], "y": pt[1], "pt": pt, "rotation": srot,
               "page": str(s.get("page") or "P1").strip() or "P1",
               "bbox": sch_box_tuple(s["bbox"]) if s.get("bbox") is not None else None}
        symbols.append(rec)
        syms_at_vertex[pt].append(rec)

    raw_wires = data.get("wires") or []
    require(isinstance(raw_wires, list), "wires must be a list")
    raw_segments = []
    wire_vertices = set()
    for w_idx, w in enumerate(raw_wires):
        require(isinstance(w, dict), "invalid wire entry")
        wid = str(w.get("id") or f"wire_{w_idx}")
        wnet = str(w.get("net") or "").strip()
        raw_line = w.get("line")
        require(isinstance(raw_line, list) and raw_line, f"missing polyline on {wid}")
        polylines = raw_line if isinstance(raw_line[0], list) else [raw_line]
        for poly in polylines:
            require(isinstance(poly, list) and len(poly) >= 4 and len(poly) % 2 == 0,
                    f"invalid polyline coordinates on {wid}")
            pts = [sch_pt(poly[k], poly[k + 1]) for k in range(0, len(poly), 2)]
            for u, v in zip(pts, pts[1:]):
                wire_vertices.add(u)
                wire_vertices.add(v)
                if dist(u, v) <= 1e-3:
                    issues.append(["degenerate_wire", wid, list(u)])
                    continue
                if abs(u[0] - v[0]) > 1e-3 and abs(u[1] - v[1]) > 1e-3:
                    issues.append(["non_orthogonal_wire", wid, [u[0], u[1], v[0], v[1]]])
                    continue
                raw_segments.append((u, v, wid, wnet))

    for pin in pin_by_id.values():
        if pin["no_connect"]:
            if pin["pt"] in wire_vertices or pin["pt"] in syms_at_vertex or any(
                    sch_point_on_orth_seg(pin["pt"], u, v) for u, v, _, _ in raw_segments):
                issues.append(["nc_pin_wired", pin["pin_id"]])
            continue
        if pin["pt"] not in wire_vertices:
            if any(sch_point_on_orth_seg(pin["pt"], u, v) for u, v, _, _ in raw_segments):
                issues.append(["pin_on_wire_midsegment", pin["pin_id"]])
            elif pin["pt"] in syms_at_vertex:
                issues.append(["symbol_directly_on_pin", pin["pin_id"]])
            else:
                issues.append(["unconnected_pin", pin["pin_id"]])

    split_candidates = set(wire_vertices) | set(syms_at_vertex)
    adj = defaultdict(set)
    vertex_wire_nets = defaultdict(set)
    seen_undirected = set()
    for u, v, wid, wnet in raw_segments:
        internal = [pt for pt in split_candidates if pt != u and pt != v and sch_point_on_orth_seg(pt, u, v)]
        internal.sort(key=lambda p: (abs(p[0] - u[0]) + abs(p[1] - u[1])))
        chain = [u, *internal, v]
        for a_pt, b_pt in zip(chain, chain[1:]):
            if dist(a_pt, b_pt) <= 1e-3:
                continue
            edge_key = (a_pt, b_pt) if a_pt <= b_pt else (b_pt, a_pt)
            if wnet:
                vertex_wire_nets[a_pt].add(wnet)
                vertex_wire_nets[b_pt].add(wnet)
            if edge_key not in seen_undirected:
                seen_undirected.add(edge_key)
                adj[a_pt].add(b_pt)
                adj[b_pt].add(a_pt)

    for sym in symbols:
        if sym["pt"] not in adj:
            issues.append(["floating_net_symbol", sym["label_id"], {"net": sym["net"], "at": [sym["x"], sym["y"]]}])

    visited_vertices = set()
    clusters = []
    for start_v in sorted(adj):
        if start_v in visited_vertices:
            continue
        comp_vs = set()
        queue = [start_v]
        visited_vertices.add(start_v)
        while queue:
            cur = queue.pop()
            comp_vs.add(cur)
            for nxt in adj[cur]:
                if nxt not in visited_vertices:
                    visited_vertices.add(nxt)
                    queue.append(nxt)
        edges_in_cluster = []
        for u in sorted(comp_vs):
            for v in sorted(adj[u]):
                if u < v:
                    edges_in_cluster.append((u, v))
        c_pins = [p for v in sorted(comp_vs) for p in pins_at_vertex.get(v, ())]
        c_syms = [s for v in sorted(comp_vs) for s in syms_at_vertex.get(v, ())]
        declared_nets = sorted({n for v in comp_vs for n in vertex_wire_nets.get(v, ())}
                               | {s["net"] for s in c_syms if s["net"]})
        clusters.append({
            "vertices": comp_vs,
            "edges": edges_in_cluster,
            "pins": c_pins,
            "symbols": c_syms,
            "declared_nets": declared_nets,
        })

    def valid_symbol_for_net(sym, net_role):
        if net_role == "ground":
            return sym["kind"] == "netflag" and sym["sub_type"] in ("Ground", "AnalogGround", "ProtectGround")
        if net_role == "power":
            return sym["kind"] == "netflag" and sym["sub_type"] == "Power"
        if net_role == "signal-same-page":
            return sym["kind"] == "netlabel"
        if net_role == "signal-cross-page":
            return sym["kind"] in ("netport", "offPageConnector")
        return False

    def expected_symbol_label(net_role):
        if net_role == "ground":
            return "NetFlag:Ground"
        if net_role == "power":
            return "NetFlag:Power"
        if net_role == "signal-same-page":
            return "NetLabel"
        if net_role == "signal-cross-page":
            return "NetPort"
        return "NetLabel"

    def valid_symbol_rotation(sym, outward_rot):
        srot = sym["rotation"]
        if sym["kind"] == "netlabel":
            return srot == 0 or (srot % 180) == (outward_rot % 180)
        if sym["kind"] in ("netport", "offPageConnector"):
            return srot == outward_rot
        if srot == outward_rot:
            return True
        if sym["sub_type"] == "Power":
            return (outward_rot == 90 and srot == 0) or srot == (outward_rot - 90) % 360
        return (outward_rot == 270 and srot == 0) or srot == (outward_rot + 90) % 360

    canvas_pin_nets = {}
    clusters_by_net = defaultdict(list)
    standard_fanout_count = 0
    local_entity_clusters = 0
    local_entity_pins = 0

    for c_idx, cluster in enumerate(clusters):
        c_pins = cluster["pins"]
        c_syms = cluster["symbols"]
        d_nets = cluster["declared_nets"]
        if len(d_nets) > 1:
            issues.append(["shorted_nets_on_wire", d_nets])
        c_net = d_nets[0] if d_nets else f"__unnamed_cluster_{c_idx}"
        cluster["net"] = c_net
        if d_nets:
            clusters_by_net[c_net].append(cluster)

        pin_refs_in_cluster = {p["ref"] for p in c_pins}
        for u, v in cluster["edges"]:
            for ref, body in comp_bodies.items():
                if ref in pin_refs_in_cluster and (u in {p["pt"] for p in comp_map[ref]["pins"]}
                                                   or v in {p["pt"] for p in comp_map[ref]["pins"]}):
                    # Still catch a wire that tunnels straight through its own component body.
                    mid = ((u[0] + v[0]) / 2, (u[1] + v[1]) / 2)
                    if not (body[0] + 1e-3 < mid[0] < body[2] - 1e-3 and body[1] + 1e-3 < mid[1] < body[3] - 1e-3):
                        continue
                if sch_seg_hits_rect(u, v, body):
                    issues.append(["wire_crosses_component", ref, [list(u), list(v)]])

        deg1 = [v for v in sorted(cluster["vertices"]) if len(adj[v]) == 1]
        pin_pts = {p["pt"] for p in c_pins}
        sym_pts = {s["pt"] for s in c_syms}
        for v in deg1:
            if v not in pin_pts and v not in sym_pts:
                if len(c_pins) == 1 and len(c_syms) == 0:
                    issues.append(["fanout_missing_symbol", c_pins[0]["pin_id"],
                                   {"net": d_nets[0] if d_nets else "", "endpoint": list(v)}])
                else:
                    issues.append(["dangling_wire_endpoint", d_nets[0] if d_nets else "unnamed", {"endpoint": list(v)}])

        for sym in c_syms:
            role = classify_schematic_net(sym["net"], power_set, ground_set, signal_set)
            if role == "signal":
                continue
            if not valid_symbol_for_net(sym, role):
                issues.append(["wrong_net_symbol_type", sym["label_id"],
                               {"net": sym["net"], "expected": expected_symbol_label(role),
                                "observed": f"{sym['kind']}:{sym['sub_type']}"}])

        for p in c_pins:
            canvas_pin_nets[(p["ref"], p["number"])] = c_net

        if len(c_pins) == 0:
            issues.append(["orphan_wire", d_nets[0] if d_nets else "unnamed"])
            continue

        if len(c_pins) == 1:
            standard_fanout_count += 1
            pin = c_pins[0]
            pin_id = pin["pin_id"]
            waiver = waivers.get(pin_id)
            expected_len = waiver["length_units"] if waiver else 10.0
            if waiver:
                warnings.append(["fanout_length_waived", pin_id, waiver])
            total_len = sum(dist(u, v) for u, v in cluster["edges"])
            other_ends = [v for v in deg1 if v != pin["pt"]]
            ux, uy = SCH_FANOUT_VECTORS[pin["rotation"]]
            straight_ok = False
            tip = None
            if len(other_ends) == 1 and all(len(adj[v]) <= 2 for v in cluster["vertices"]):
                tip = other_ends[0]
                dx, dy = tip[0] - pin["x"], tip[1] - pin["y"]
                span = math.hypot(dx, dy)
                if span > 1e-3 and abs(span - total_len) <= 1e-2:
                    if abs(dx / span - ux) <= 1e-3 and abs(dy / span - uy) <= 1e-3:
                        straight_ok = True
            if not straight_ok:
                issues.append(["fanout_wrong_direction", pin_id,
                               {"expected_rotation": pin["rotation"], "pin": [pin["x"], pin["y"]],
                                "endpoints": [list(v) for v in other_ends]}])
            if abs(total_len - expected_len) > 1e-2:
                issues.append(["fanout_length_deviation", pin_id,
                               {"observed_units": round(total_len, 3), "expected_units": expected_len,
                                "net": d_nets[0] if d_nets else ""}])
            if len(c_syms) > 1:
                issues.append(["fanout_multiple_symbols", pin_id])
            elif len(c_syms) == 1:
                sym = c_syms[0]
                sym["outward_rot"] = pin["rotation"]
                if tip is None or dist(sym["pt"], tip) > 1e-3:
                    issues.append(["fanout_symbol_not_at_tip", pin_id, {"symbol": sym["label_id"]}])
                elif not valid_symbol_rotation(sym, pin["rotation"]):
                    issues.append(["symbol_wrong_rotation", pin_id,
                                   {"symbol": sym["label_id"], "expected_pin_rotation": pin["rotation"],
                                    "observed": sym["rotation"]}])
        else:
            local_entity_clusters += 1
            local_entity_pins += len(c_pins)
            if d_nets:
                role = classify_schematic_net(c_net, power_set, ground_set, signal_set)
                if role in ("power", "ground") and not c_syms:
                    issues.append(["missing_power_or_ground_flag", c_net,
                                   {"pins": sorted(p["pin_id"] for p in c_pins)}])
            for sym in c_syms:
                if len(adj[sym["pt"]]) == 1:
                    nbr = next(iter(adj[sym["pt"]]))
                    dx, dy = sym["x"] - nbr[0], sym["y"] - nbr[1]
                    span = math.hypot(dx, dy)
                    if span > 1e-3:
                        branch_rot = next((r for r, (vx, vy) in SCH_FANOUT_VECTORS.items()
                                           if abs(dx / span - vx) <= 1e-3 and abs(dy / span - vy) <= 1e-3), None)
                        if branch_rot is not None:
                            sym["outward_rot"] = branch_rot
                            if not valid_symbol_rotation(sym, branch_rot):
                                issues.append(["symbol_wrong_rotation", sym["label_id"],
                                               {"expected_branch_rotation": branch_rot, "observed": sym["rotation"]}])

    for net_name, net_clusters in sorted(clusters_by_net.items()):
        role = classify_schematic_net(net_name, power_set, ground_set, signal_set)
        pages = set()
        for cl in net_clusters:
            for pin in cl["pins"]:
                pages.add(pin.get("page") or "P1")
            for sym in cl["symbols"]:
                pages.add(sym.get("page") or "P1")
        cross_page = len(pages) > 1
        if len(net_clusters) >= 2:
            for cl in net_clusters:
                if not cl["symbols"]:
                    issues.append(["missing_cross_cluster_symbol", net_name,
                                   {"pins": sorted(p["pin_id"] for p in cl["pins"]),
                                    "pages": sorted(pages)}])
        if role != "signal":
            continue
        scope = "signal-cross-page" if cross_page else "signal-same-page"
        code = "cross_page_signal_used_netlabel" if cross_page else "same_page_signal_used_netport"
        for cl in net_clusters:
            for sym in cl["symbols"]:
                if not valid_symbol_for_net(sym, scope):
                    issues.append([code, sym["label_id"],
                                   {"net": net_name, "pages": sorted(pages),
                                    "expected": expected_symbol_label(scope),
                                    "observed": f"{sym['kind']}:{sym['sub_type']}"}])

    # Text collision checks (explicit texts + synthesized NetFlag/NetPort labels when absent).
    raw_texts = data.get("texts") or []
    require(isinstance(raw_texts, list), "texts must be a list")
    text_entries = []
    explicit_symbol_owners = set()
    for t_idx, item in enumerate(raw_texts):
        require(isinstance(item, dict), "invalid text entry")
        txt = str(item.get("text") or "").strip()
        if not txt:
            continue
        tid = str(item.get("id") or f"text_{t_idx}")
        kind = str(item.get("kind") or "free_text")
        owner_id = str(item.get("owner_id") or "")
        owner_ref = str(item.get("owner_ref") or "")
        if kind == "symbol_label" and owner_id:
            explicit_symbol_owners.add(owner_id)
        text_entries.append({
            "id": tid,
            "kind": kind,
            "owner_id": owner_id,
            "owner_ref": owner_ref,
            "text": txt,
            "box": sch_text_box(item),
        })
    for sym in symbols:
        if sym["id"] not in explicit_symbol_owners:
            text_entries.append({
                "id": f"label:{sym['id']}",
                "kind": "symbol_label",
                "owner_id": sym["id"],
                "owner_ref": "",
                "text": sym["net"],
                "box": sch_symbol_label_box(sym),
            })

    for left, right in combinations(text_entries, 2):
        if left["owner_id"] and left["owner_id"] == right["owner_id"] and left["text"] == right["text"]:
            continue
        if sch_rects_overlap(left["box"], right["box"]):
            issues.append(["text_overlap", left["id"], right["id"],
                           {"left": left["text"], "right": right["text"]}])

    for entry in text_entries:
        for ref, body in comp_bodies.items():
            if entry["owner_ref"] == ref:
                continue
            if sch_rects_overlap(entry["box"], body):
                issues.append(["text_overlaps_component", entry["id"], ref, {"text": entry["text"]}])

    # Reloaded netlist & optional expected netlist consistency checks.
    ext_netlist = read_json(a.netlist) if getattr(a, "netlist", None) else None
    inline_netlist = data.get("netlist")
    if isinstance(inline_netlist, str):
        inline_netlist = decode_json(inline_netlist)
    if inline_netlist is None and ext_netlist is None:
        issues.append(["missing_reloaded_netlist"])
    else:
        if inline_netlist is not None and ext_netlist is not None:
            p1, _, o1 = parse_netlist_graph(inline_netlist)
            p2, _, o2 = parse_netlist_graph(ext_netlist)
            if set(p1) != set(p2) or o1 != o2:
                issues.append(["conflicting_netlist_inputs"])
        active_netlist = ext_netlist if ext_netlist is not None else inline_netlist
        nl_parts, nl_nets, nl_owners = parse_netlist_graph(active_netlist)
        canvas_refs = set(comp_map)
        nl_refs = set(nl_parts)
        for missing_ref in sorted(canvas_refs - nl_refs):
            issues.append(["netlist_missing_component", missing_ref])
        for extra_ref in sorted(nl_refs - canvas_refs):
            issues.append(["netlist_extra_component", extra_ref])

        auto_net_groups = defaultdict(set)
        for _, pin in sorted(pin_by_id.items()):
            ref, num = pin["ref"], pin["number"]
            nl_net = nl_owners.get((ref, num), "")
            if pin["no_connect"]:
                if nl_net:
                    issues.append(["netlist_pin_mismatch", pin["pin_id"], {"canvas": "", "netlist": nl_net}])
                continue
            c_net = canvas_pin_nets.get((ref, num), "")
            if c_net.startswith("__unnamed_cluster_"):
                if not nl_net:
                    issues.append(["netlist_pin_mismatch", pin["pin_id"], {"canvas": c_net, "netlist": ""}])
                else:
                    auto_net_groups[c_net].add(nl_net)
            elif c_net != nl_net:
                issues.append(["netlist_pin_mismatch", pin["pin_id"], {"canvas": c_net, "netlist": nl_net}])
        for c_token, mapped in sorted(auto_net_groups.items()):
            if len(mapped) != 1:
                issues.append(["netlist_unnamed_cluster_mismatch", c_token, sorted(mapped)])
            else:
                nl_name = next(iter(mapped))
                canvas_group = {k for k, v in canvas_pin_nets.items() if v == c_token}
                if nl_nets[nl_name] != canvas_group:
                    issues.append(["netlist_unnamed_cluster_leak", nl_name])

        prefixes = tuple(p.strip() for p in (getattr(a, "allow_single_pin_prefix", None) or "").split(",") if p.strip())
        for name, pins in sorted(nl_nets.items()):
            if len(pins) == 1 and not name.startswith(prefixes):
                issues.append(["single_pin_net", name])
        for x, y in combinations(sorted(nl_nets), 2):
            if min(len(nl_nets[x]), len(nl_nets[y])) == 1 and near(x, y):
                issues.append(["near_miss_net_typo", x, y])

    expected_src = (read_json(a.expected_netlist) if getattr(a, "expected_netlist", None)
                    else data.get("expected_netlist"))
    if expected_src is not None:
        exp_refs, exp_pins = parse_expected_pin_nets(expected_src)
        for missing_ref in sorted(exp_refs - set(comp_map)):
            issues.append(["expected_component_missing", missing_ref])
        for (ref, num), exp_net in sorted(exp_pins.items()):
            pin = pin_by_id.get(f"{ref}.{num}")
            if pin is None:
                issues.append(["expected_pin_missing", f"{ref}.{num}"])
                continue
            obs_net = "" if pin["no_connect"] else canvas_pin_nets.get((ref, num), "")
            if obs_net.startswith("__unnamed_cluster_") and (inline_netlist is not None or ext_netlist is not None):
                obs_net = nl_owners.get((ref, num), "")
            if obs_net != exp_net:
                issues.append(["expected_netlist_mismatch", f"{ref}.{num}",
                               {"expected": exp_net, "observed": obs_net}])

    return {
        "ok": not issues,
        "issues": issues,
        "warnings": warnings,
        "verified_subskill": verified_subskill,
        "summary": {
            "components": len(comp_map),
            "pins": len(pin_by_id),
            "net_symbols": len(symbols),
            "wire_clusters": len(clusters),
            "standard_fanout_pins": standard_fanout_count,
            "local_entity_clusters": local_entity_clusters,
            "local_entity_pins": local_entity_pins,
        },
    }


def components(board):
    parts = board["components"]
    if isinstance(parts,list):
        indexed = {p["ref"]:p for p in parts}
        require(len(indexed)==len(parts),"duplicate component")
        parts = indexed
    require(isinstance(parts,dict) and parts, "missing components")
    return parts


def turn(p,q,r):
    return (q[0]-p[0])*(r[1]-p[1])-(q[1]-p[1])*(r[0]-p[0])


def xy(pair):
    require(len(pair)==2, "two coordinates required")
    return tuple(finite(v) for v in pair)


def angles(path):
    ranking = []
    for candidate in read_json(path)["candidates"]:
        angle = candidate["angle"]
        lines = [(xy(p),xy(q)) for p,q in candidate["segments"]]
        require(lines and angle in (0,90,180,270), "invalid orientation candidate")
        crossings = sum(intersects(p,q,r,s) for (p,q),(r,s) in combinations(lines,2)
                        if not {p,q}.intersection({r,s}))
        ranking.append({"angle":angle,"crossings":crossings,
                        "manhattan_mm":sum(abs(p[0]-q[0])+abs(p[1]-q[1]) for p,q in lines)})
    require(ranking and len({r["angle"] for r in ranking})==len(ranking), "duplicate or missing orientation")
    return sorted(ranking,key=lambda r:(r["crossings"],r["manhattan_mm"],r["angle"]))


def pad_geometry(pad):
    """Return a world-space polygon, segment or point plus its rounding radius (mm)."""
    cx,cy = xy([pad["x_mm"],pad["y_mm"]])
    shape = pad.get("shape","rect").lower()
    if shape in ("circle","round","ngon"):
        diameter = finite(pad.get("diameter_mm",pad.get("width_mm")))
        require(diameter>0,"invalid pad diameter")
        if shape!="ngon":
            return [(cx,cy)],diameter/2
        n = pad["sides"]
        require(type(n) is int and 3<=n<=4096,"invalid pad sides")
        local = [(diameter/2*math.cos(math.tau*i/n),diameter/2*math.sin(math.tau*i/n)) for i in range(n)]
        radius = 0
    elif shape=="polygon":
        points = [xy(p) for p in pad["points_mm"]]
        require(len(set(points))>=3,"invalid polygon pad")
        return points,0
    else:
        w,h = finite(pad["width_mm"])/2,finite(pad["height_mm"])/2
        require(min(w,h)>0,"invalid pad size")
        if shape=="ellipse":
            # Circumscribed polygon bounds the curved copper between samples.
            n = 64
            scale = 1/math.cos(math.pi/n)
            local = [(scale*w*math.cos(math.tau*i/n),scale*h*math.sin(math.tau*i/n)) for i in range(n)]
            radius = 0
        else:
            require(shape in ("oval","rect","rectangle"),"unsupported pad shape")
            radius = min(w,h) if shape=="oval" else finite(pad.get("round_mm",0))
            require(0<=radius<=min(w,h),"invalid pad rounding")
            u,v = w-radius,h-radius
            local = list(dict.fromkeys([(-u,-v),(u,-v),(u,v),(-u,v)]))
    theta = math.radians(finite(pad.get("rotation",0)))
    c,s = math.cos(theta),math.sin(theta)
    return [(cx+x*c-y*s,cy+x*s+y*c) for x,y in local],radius


def shapes_touch(left,right,radius=0):
    if any(max(p[i] for p in left)+radius < min(q[i] for q in right) or
           max(q[i] for q in right)+radius < min(p[i] for p in left) for i in (0,1)):
        return False
    if interior(left[0],[right]) or interior(right[0],[left]):
        return True
    for a,b in edges(left):
        for c,d in edges(right):
            if intersects(a,b,c,d):
                return True
            if a!=b and any(not clear_of_circle(a,b,p,radius) for p in (c,d)):
                return True
            if c!=d and any(not clear_of_circle(c,d,p,radius) for p in (a,b)):
                return True
            if dist(a,c)<=radius:
                return True
    return False


def pad_overlap(pad,x_mm,y_mm,radius):
    core,r = pad_geometry(pad)
    return shapes_touch(core,[(x_mm,y_mm)],r+radius)


def contour_mm(points, scale):
    loop = [(x * scale, y * scale) for x, y in map(xy, points)]
    require(len(set(loop)) >= 3, "invalid board contour")
    return loop


def cutout_geometry(board):
    mil_key = "cutouts_mil" if "cutouts_mil" in board else "cutouts"
    holes = [contour_mm(loop, scale) for key, scale in ((mil_key, .0254), ("cutouts_mm", 1))
             for loop in board.get(key, [])]
    clearance = finite(board.get("clearance_mm", 0))
    require(clearance >= 0, "negative clearance")
    return holes, clearance


def vias_in_cutouts(vias, holes, clearance):
    if not holes:
        return
    for index, via in enumerate(vias):
        diameter = finite(via["diameter_mm"])
        require(diameter > 0, "invalid via diameter")
        if "x_mm" in via:
            center = xy((via["x_mm"], via["y_mm"]))
        else:
            center = tuple(v * .0254 for v in via_position(via))
        if any(shapes_touch([center], hole, diameter / 2 + clearance) for hole in holes):
            yield index


def board_geometry_issues(board,pads,holes):
    outline = contour_mm(board["outline"],.0254) if "outline" in board else []
    issues = []
    geometries = []
    for pad in pads:
        core,r = pad_geometry(pad)
        label = [pad.get("ref"),pad.get("number")]
        if outline and not shapes_touch(core,outline,r+.0127):
            issues.append(["pad_outside_outline",*label])
        if any(shapes_touch(core,hole,r) for hole in holes):
            issues.append(["pad_in_cutout",*label])
        xs,ys = zip(*core)
        geometries.append((min(xs)-r,max(xs)+r,min(ys)-r,max(ys)+r,pad,core,r))
    active = []
    for item in sorted(geometries,key=lambda geom:geom[0]):
        xmin,_,ymin,ymax,pad,core,r = item
        active = [prev for prev in active if prev[1]>=xmin]
        for _,_,lo,hi,other,points,rad in active:
            if hi<ymin or lo>ymax:
                continue
            layers = (pad.get("layer"),other.get("layer"))
            if layers[0]!=layers[1] and 12 not in layers and None not in layers:
                continue
            if pad.get("ref")==other.get("ref") and same_pcb_net(pad.get("net"),other.get("net")):
                continue
            if shapes_touch(core,points,r+rad):
                issues.append(["pad_overlap",pad.get("ref"),pad.get("number"),other.get("ref"),other.get("number")])
        active.append(item)
    if outline:
        def escapes(points,radius):
            return not interior(points[0],[outline]) or any(
                shapes_touch(points,[a,b],radius) for a,b in edges(outline) if a!=b)
        for i,via in enumerate(board.get("vias",[])):
            pos = tuple(v*.0254 for v in via_position(via))
            if escapes([pos],finite(via["diameter_mm"])/2):
                issues.append(["via_outside_outline",i])
        for i,line in enumerate(board.get("lines",[])):
            pts = [tuple(v*.0254 for v in xy(line[k])) for k in ("start","end")]
            if escapes(pts,finite(line["width_mil"])*.0127):
                issues.append(["line_outside_outline",i])
    return issues


def valid_fill_geometry(fill):
    if fill.get("filled") is not True or fill.get("unit_mil", 1) not in (1, 10):
        return False
    loops = fill.get("loops")
    if not isinstance(loops, list) or not loops:
        return False
    outer = loops[0]
    if not isinstance(outer, list) or not outer:
        return False
    try:
        if outer[0] == "R":
            pts = ring(outer)
            curves = []
        else:
            if len(outer) < 6 or not all(type(v) in (int, float) for v in (*outer[:2], *outer[-2:])):
                return False
            if math.hypot(outer[0] - outer[-2], outer[1] - outer[-1]) > 1e-6:
                return False
            pts, curves = polygon_path(outer)
            if len(pts) < 3 and not curves:
                return False
    except ValueError:
        return False
    if outer[0] != "R" and len(pts) == 2:
        return any(abs(sum(a[0]*b[1] - b[0]*a[1] for a, b in edges(box))) > 1e-9 for box in curves)
    return abs(sum(a[0]*b[1] - b[0]*a[1] for a, b in edges(pts))) > 1e-9
def layer_ids(value, name):
    require(isinstance(value,list) and value and all(type(v) is int and v>0 for v in value)
            and len(set(value))==len(value), "invalid "+name)
    return value


def stackup_issues(board, constraints):
    require(isinstance(constraints,dict),"invalid constraints")
    if not {"expected_copper_layers","expected_stackup"}.intersection(constraints):
        return []
    actual = layer_ids(board.get("copper_layers"),"copper_layers")
    issues = []
    if "expected_copper_layers" in constraints:
        count = constraints["expected_copper_layers"]
        require(type(count) is int and count>0,"invalid expected_copper_layers")
        if len(actual)!=count:
            issues.append(["stackup_mismatch",count,len(actual)])
    if "expected_stackup" in constraints:
        expected = layer_ids(constraints["expected_stackup"],"expected_stackup")
        if actual!=expected:
            issues.append(["stackup_mismatch",expected,actual])
    return issues


def side_issues(parts,constraints):
    issues = []
    if "allowed_sides" in constraints:
        sides = constraints["allowed_sides"]
        require(isinstance(sides,list) and sides and all(s in ("top","bottom") for s in sides),"invalid allowed_sides")
        for ref,part in parts.items():
            require(isinstance(part,dict),"invalid component")
            if part.get("bom_exclude") is not True and part.get("dnp") is not True and part.get("side") not in sides:
                issues.append(["disallowed_component_side",ref,part.get("side")])
    return issues


def placement(a):
    board = read_json(a.current)
    parts = components(board)
    constraints = board.get("constraints",{})
    issues = stackup_issues(board,constraints)
    issues.extend(side_issues(parts,constraints))
    if a.locked_baseline:
        locked = components(read_json(a.locked_baseline))
        for ref in sorted(locked.keys() | parts.keys()):
            if ref in locked and ref in parts:
                old,new = locked[ref],parts[ref]
                sides = [p.get("side",p.get("layer")) for p in (old,new)]
                require(all(v is not None for v in sides), "missing side/layer")
                if (sides[0]==sides[1] and old["footprint"]==new["footprint"] and
                    all(old.get(k)==new.get(k) for k in ("layer","side") if k in old and k in new) and
                    all(abs(finite(old[k])-finite(new[k]))<=0.006000000001 for k in ("x_mm","y_mm")) and
                    abs((finite(old["rotation"])-finite(new["rotation"])+180)%360-180)<=0.100000000001):
                    continue
            issues.append(["component_pose_locked_violation",ref])
    pads = list(board.get("pads",[]))
    for ref,part in parts.items():
        pads.extend(dict({"ref":ref},**p) for p in part.get("pads",[]))
        if "three_point_check" in part:
            check = part["three_point_check"]
            pts = check["points"]
            require(len(pts)==3 and len({p["name"] for p in pts if p["name"]})==3, "three named points required")
            area = turn(*(xy([p["x_mm"],p["y_mm"]]) for p in pts))
            expected = check["expected_sign"]
            require(expected in (-1,1), "invalid expected_sign")
            if area*expected<=1e-9:
                issues.append(["three_point_orientation",ref])
    require(isinstance(board["vias"],list),"vias must be a list")
    holes, clearance = cutout_geometry(board)
    issues.extend(board_geometry_issues(board,pads,holes))
    issues.extend(["via_in_cutout", i] for i in vias_in_cutouts(board["vias"], holes, clearance))
    require(not board["vias"] or pads, "missing_pads_for_via_check")
    for via in board["vias"]:
        radius = finite(via["diameter_mm"])/2
        require(radius>0,"invalid via diameter")
        for pad in pads:
            overlap = pad_overlap(pad,finite(via["x_mm"]),finite(via["y_mm"]),radius)
            if overlap:
                if not same_pcb_net(via.get("net"), pad.get("net")):
                    issues.append(["netless_via_in_pad",via,pad.get("number")])
                elif pad.get("smd") is not False and pad.get("epad") is not True:
                    issues.append(["via_in_smd_pad",via,pad.get("number")])
    return {"ok":not issues,"issues":issues,"ranking":angles(a.ratsnest_eval) if a.ratsnest_eval else []}


WIDTH_QUANT_TOL_MIL = 0.05
VIA_QUANT_TOL_MM = 0.003


def copper(a):
    board = read_json(a.board)
    pre_autoroute = bool(getattr(a, "pre_autoroute", False))
    vias = board.get("vias", [])
    requests = board.get("requests", [])
    pours = board.get("pours", [])
    fills = board.get("fills", [])
    require(isinstance(pours, list) and isinstance(fills, list), "pours and fills must be lists")
    constraints = board.get("constraints",{})
    constraint_issues = stackup_issues(board,constraints)
    allowed = constraints.get("allowed_copper_layers")
    if "allowed_copper_layers" in constraints:
        layer_ids(allowed,"allowed_copper_layers")
    net_limits = defaultdict(list)
    for req in requests:
        if "allowed_layers" in req:
            net_limits[norm_pcb_net(req["net"])].append(layer_ids(req["allowed_layers"],"allowed_layers"))
    for key in ("min_width_mil","min_via_diameter_mm","min_via_hole_mm"):
        if key in constraints:
            require(finite(constraints[key])>0,"invalid "+key)
    require(pre_autoroute or requests or constraints or pours or board.get("check_angles") or board.get("outline") or board.get("cutouts") or board.get("cutouts_mm") or board.get("cutouts_mil"),
            "no copper paths specified")
    if not pre_autoroute and not board.get("lines") and not vias and not pours and not fills:
        constraint_issues.append(["empty_copper_evidence"])
    if pre_autoroute:
        seen_pours = set()
        for item in (*pours, *fills):
            tag = (item.get("layer"), norm_pcb_net(item.get("net")))
            if tag not in seen_pours:
                seen_pours.add(tag)
                constraint_issues.append(["pour_before_autoroute", item.get("layer"), item.get("net")])
        paths = []
    else:
        pour_ids = set()
        pour_groups = Counter((p.get("layer"), norm_pcb_net(p.get("net"))) for p in pours)
        for p in pours:
            pid = p.get("id")
            require(isinstance(pid, str) and pid.strip() and pid not in pour_ids, "invalid or duplicate pour id")
            pour_ids.add(pid)
        for f in fills:
            if "pour_id" in f and f["pour_id"] is not None:
                require(isinstance(f["pour_id"], str) and f["pour_id"].strip(), "invalid fill pour_id")
                require(not pour_ids or f["pour_id"] in pour_ids, "unknown fill pour_id")
        for p in pours:
            pid = p["id"]
            grp = (p.get("layer"), norm_pcb_net(p.get("net")))
            if not any(
                f.get("layer") == p.get("layer")
                and same_pcb_net(f.get("net"), p.get("net"))
                and valid_fill_geometry(f)
                and (f.get("pour_id") == pid if (f.get("pour_id") is not None or pour_groups[grp] > 1) else True)
                for f in fills
            ):
                constraint_issues.append(["unpoured_copper_region", pid, p.get("layer"), p.get("net")])
        paths = inspect(requests, board["lines"], fills, vias)
    angles_found, cutout_issues = [], []
    joints = defaultdict(list)
    holes, clearance = cutout_geometry(board)
    pads = list(board.get("pads",[]))
    parts = board.get("components",[])
    for ref,part in parts.items() if isinstance(parts,dict) else ((p.get("ref"),p) for p in parts):
        pads.extend(dict({"ref":ref},**p) for p in part.get("pads",[]))
    constraint_issues.extend(board_geometry_issues(board,pads,holes))
    canon_nets = {}
    for item in (*pads, *vias, *board["lines"]):
        raw_net = item.get("net")
        nk = norm_pcb_net(raw_net)
        if nk and nk not in canon_nets:
            canon_nets[nk] = raw_net.strip()
    for i,line in enumerate(board["lines"]):
        layer = line["layer"]
        line_nk = norm_pcb_net(line.get("net"))
        if (allowed is not None and layer not in allowed) or any(layer not in limit for limit in net_limits.get(line_nk,())):
            constraint_issues.append(["disallowed_copper_layer",i,layer])
        if "min_width_mil" in constraints and finite(line["width_mil"])+WIDTH_QUANT_TOL_MIL<constraints["min_width_mil"]:
            constraint_issues.append(["trace_width_below_min",i,line["width_mil"]])
        a,b = xy(line["start"]),xy(line["end"])
        if holes:
            width = finite(line["width_mil"])
            require(width>0,"invalid trace width")
            segment_mm = [(x * .0254, y * .0254) for x, y in (a, b)]
            if any(shapes_touch(segment_mm, hole, width * .0127 + clearance) for hole in holes):
                cutout_issues.append(["line",i])
        if board.get("check_angles") and a!=b and line_nk:
            for center,tip in ((a,b),(b,a)):
                key = (canon_nets[line_nk],line["layer"],tuple(center))
                joints[key].append(tip)
    for key,incident in joints.items():
        if len(incident)<2:
            continue
        net,layer,center = key
        if any(same_pcb_net(p.get("net"), net) and p.get("layer") in (layer,12)
               and pad_overlap(p,center[0]*0.0254,center[1]*0.0254,0) for p in pads):
            continue
        if any(same_pcb_net(v.get("net"), net) and layer in v.get("layers",[layer])
               and dist(center,via_position(v))*0.0508<=finite(v["diameter_mm"]) for v in vias):
            continue
        branch = len(incident)>2
        for i,tip in enumerate(incident):
            for other in incident[:i]:
                u,v = (tip[0]-center[0],tip[1]-center[1]),(other[0]-center[0],other[1]-center[1])
                angle = math.degrees(math.atan2(abs(u[0]*v[1]-u[1]*v[0]),sum(x*y for x,y in zip(u,v))))
                if 0 < angle < (89.5 if branch else 134.5):
                    angles_found.append(["acute_branch",key,angle] if branch else [key,angle])
    for i,via in enumerate(vias):
        if "min_via_diameter_mm" in constraints and finite(via["diameter_mm"])+VIA_QUANT_TOL_MM<constraints["min_via_diameter_mm"]:
            constraint_issues.append(["via_diameter_below_min",i,via["diameter_mm"]])
        if "min_via_hole_mm" in constraints:
            hole = finite(via.get("hole_diameter_mm"))
            require(0<hole<finite(via["diameter_mm"]),"invalid via hole diameter")
            if hole+VIA_QUANT_TOL_MM<constraints["min_via_hole_mm"]:
                constraint_issues.append(["via_hole_below_min",i,hole])
    cutout_issues.extend(["via", i] for i in vias_in_cutouts(vias, holes, clearance))
    return {"ok": all(r["passed"] for r in paths) and not (angles_found or cutout_issues or constraint_issues),
            "constraint_issues":constraint_issues,
            "paths":paths,"angle_issues":angles_found,"cutout_issues":cutout_issues,
            "warnings":[["split_reference_waived",r["id"],r["split_reason"]]
                        for r in paths if r.get("split_reference_waived")]}


def csv_text(path):
    return decode_csv(Path(path).read_bytes())


def decode_csv(raw):
    if raw.startswith(b"PK\x03\x04"):
        raise ValueError("xlsx_export_not_csv: pass fileType='csv'")
    if raw.startswith((b"\xff\xfe",b"\xfe\xff")):
        return raw.decode("utf16")
    if b"\0" in raw[:120]:
        return raw.decode("utf-16-le")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("gb18030")


def fab(a):
    spec = read_json(a.spec)
    parts = spec["components"]
    require(parts and spec["stackup"],"missing fabrication ground truth")
    spec["allow_empty_copper"] = a.allow_empty_copper or []
    spec["allow_empty_copper_reason"] = a.empty_reason or ""
    require(set(spec["allow_empty_copper"])<=set(spec["stackup"]), "unknown empty copper layer")
    artwork_parts = []
    for ref,p in parts.items():
        if not p.get("bom_exclude") and not p.get("dnp"):
            for k in ("x_mm","y_mm"):
                finite(p[k])
            if p.get("polarized") or p.get("asymmetric"):
                finite(p["pin1_rotation"])
            require(p["side"] in ("top","bottom"),"invalid assembly side")
            counts = p["smd_pads"]
            require(isinstance(counts,dict) and counts and all(k in ("top","bottom") and type(v) is int and v>=0
                    for k,v in counts.items()), "smd_pads must give expected counts per side")
        artwork_parts.append({"ref":ref,"smd_pads":p.get("smd_pads",{})})
    with ZipFile(a.gerber) as archive:
        issues,warnings = verify_artwork(archive,spec,artwork_parts)
    bom,cpl = csv_text(a.bom),csv_text(a.cpl)
    columns = spec.get("columns",{})
    if a.out_clean_cpl:
        target = safe_output(a.out_clean_cpl,".csv")
        cpl = placement_export(cpl,{r for r,p in parts.items() if p.get("bom_exclude")},columns)
    result = verify(parts,bom,cpl,columns)
    issues.extend(result["issues"])
    if not issues and a.out_clean_cpl:
        with target.open("x",encoding="utf-8-sig",newline="") as stream:
            stream.write(cpl)
    return {"ok":not issues,"issues":issues,"warnings":warnings,"visual_review":result["visual_review"]}


class JsonParser(argparse.ArgumentParser):
    def error(self, message):
        print(json.dumps({"ok": False, "error": message}))
        self.exit(2)


def main():
    parser = JsonParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, handler, required, optional in (
        ("check-official",check_official,"","stage official-dir out-report"),
        ("check-reuse",check_reuse,"plan","bom out-report"),
        ("slice-pdf",slice_pdf,"pdf out-dir vendor mpn package","pages"),
        ("check-library",library_trial,"project bom evidence phase","reuse-plan out-report"),
        ("check-schematic",schematic,"schematic","netlist expected-netlist subskill-evidence official-dir allow-single-pin-prefix out-report"),
        ("check-netlist",netlist,"netlist","allow-single-pin-prefix allow-bridged-pair reference-netlist reference-net-map allow-reference-diff"),
        ("check-placement",placement,"current","locked-baseline ratsnest-eval"),
        ("check-copper",copper,"board",""),
        ("check-fab",fab,"gerber bom cpl spec","out-clean-cpl empty-reason out-report"),
    ):
        sub = commands.add_parser(name,allow_abbrev=False)
        sub.set_defaults(handler=handler)
        for key in required.split():
            choices = ("trial", "freeze") if key == "phase" else None
            sub.add_argument("--"+key,required=True, choices=choices)
        for key in optional.split():
            opt_choices = list(STEPS) if key == "stage" else None
            sub.add_argument("--"+key,choices=opt_choices)
        if name=="check-copper":
            sub.add_argument("--pre-autoroute",action="store_true")
        if name=="check-fab":
            sub.add_argument("--allow-empty-copper",action="append",type=int)
    args = parser.parse_args()
    report = None
    try:
        if getattr(args,"out_report",None):
            report = safe_output(args.out_report,".json")
        result = args.handler(args)
    except Exception as exc:
        result = {"ok":False,"error":str(exc)}
    if report:
        try:
            with report.open("x",encoding="utf8") as stream:
                json.dump(result,stream,indent=2,ensure_ascii=False)
        except OSError as exc:
            result = {"ok":False,"error":str(exc)}
    print(json.dumps(result,ensure_ascii=True,allow_nan=False))
    return 0 if result["ok"] else 1


if __name__=="__main__":
    sys.exit(main())
