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


def require(condition, message):
    if not condition:
        raise ValueError(message)


def finite(value):
    require(type(value) in (int, float) and math.isfinite(value), "invalid finite number")
    return value


def read_json(path):
    return json.loads(Path(path).read_bytes(), parse_float=lambda s: finite(float(s)), parse_constant=lambda _: finite(float("nan")))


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


SKILL_ROOT = Path(__file__).resolve().parents[2]
REPAIR_STAGES = {"3","4","6","7","8"}
HASH_TAGS = {"sha256","enet-sha256","project-sha256","routing-plan-sha256"}


def parse_lock(raw):
    locks = {}
    for line in raw.decode("utf-8-sig").splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            name, commit = line.split()
            require(name not in locks and re.fullmatch("[0-9a-f]{40}", commit), "invalid lock")
            locks[name] = commit
    require(locks, "empty lock")
    return locks


UI_PREFIX = re.compile(r"^(?:[1-9]\d*[.)、]\s*)?(?:\(Recommended\)\s*|（推荐）\s*|\[推荐\]\s*)?")
STAGE_START_QUOTES = {
    "3": {"可以开始：库冻结", "确认接棒输入与工艺偏好，可以开始：库冻结"},
    "4": {"可以开始：原理图绘制", "确认库冻结清单，可以开始：原理图绘制"},
    "5": {"可以开始：原理图审查", "确认第 4 步自检通过，可以开始：原理图审查"},
    "6": {"可以开始：板框机械", "确认层叠与制板工艺方案，可以开始：板框机械"},
    "7": {"可以开始：摆件", "确认板框机械与层叠基线，可以开始：摆件"},
    "8": {"确认布线规划单，可以开始：布线", "确认四段式布线规划单，可以开始：布线"},
    "9": {"可以开始：投板资料", "确认当前 PCB，可以开始：投板资料"},
}
REFUSAL = re.compile(r"不同意|不批准|不放行|不授权|暂缓|暂不|拒绝|否决|取消返修|停止返修|待定|延后|稍后|待议|再议|观望|确认收到|仅收到")
ACTION_REFUSAL = re.compile(r"[不勿禁拒否暂缓别免莫]|未(?!通|连|灌)|取消|停止|待定|延后|稍后|待议|再议|再看|考虑|观望|收到")
DESIGNATOR = re.compile(r"(?<![A-Za-z0-9_.])(?:IC|LED|CON|CN|SW|TP|FB|RN|BT|[URCLDQJYXFKHTP])\d+(?:\.\d+)?(?![A-Za-z0-9_.])",
                        re.ASCII | re.IGNORECASE)
TARGET = re.compile(r"[A-Za-z0-9_.:/-]+")


def clean_line(value):
    return (isinstance(value,str) and value and value == value.strip()
            and len(value.splitlines()) == 1
            and all(unicodedata.category(ch) not in {"Cc","Cf","Zl","Zp"} for ch in value))


def repair_targets_match(quote, targets):
    match = re.fullmatch(r"确认局部返修\s*\[([^\[\]]+)\]\s*[：:]\s*(.+)", UI_PREFIX.sub("",quote,count=1))
    if not match or not isinstance(targets,list):
        return False
    action = unicodedata.normalize("NFKC",match[2]).strip()
    if len(action)<2 or re.search(r"[\[\]?？]|可以开始:",action) or ACTION_REFUSAL.search(action):
        return False
    named = [t.strip() for t in re.split("[,，、]",match[1])]
    if not all(isinstance(t,str) and TARGET.fullmatch(t) for t in named+targets):
        return False
    expected = {t.lower() for t in targets}
    # A placement landmark does not grant permission to edit the outline.
    scoped_action = re.sub(r"(?:到|在|距|离)\s*板框(?=中心|边缘|内侧|外侧|附近|\s*\d)", "", action)
    for noun,role in (("板框","outline"),("铺铜","pour"),("覆铜","pour")):
        if noun in scoped_action and role not in expected:
            return False
    for token in DESIGNATOR.findall(action):
        component = token.lower()
        if component not in expected and component.partition(".")[0] not in expected:
            return False
    return len(named)==len(expected)==len(targets) and expected=={t.lower() for t in named}


def validate_entry(entry, locks):
    require(entry["workflow"]=="7step-v2", "invalid workflow")
    stage = entry["stage"]
    require(stage in STEPS,"invalid stage")
    actor = entry["approver"]
    require(actor=="user" or (isinstance(actor,str) and re.fullmatch(r"delegate:[A-Za-z0-9_.:-]+",actor)),
            "invalid approver")
    require(stage!="9" or actor=="user","stage 9 requires user")
    project = Path(entry["project"])
    require(project.is_absolute(), "invalid project path")
    hashes = {}
    for token in filter(None,(s.strip() for s in entry["input"].split(";"))):
        match = re.fullmatch(r"([a-z0-9-]+):([0-9a-f]{64})",token)
        require(match and match[1] in HASH_TAGS and match[1] not in hashes,"invalid or duplicate input digest")
        hashes[match[1]] = match[2]
    require(hashes, "missing input digests")
    if stage=="8":
        require({"project-sha256","enet-sha256","routing-plan-sha256"} <= hashes.keys(),"missing stage 8 baseline digests")
    repos = entry["official"]
    require(isinstance(repos, dict) and repos and all(k in locks and locks[k]==v for k,v in repos.items()),
            "invalid official commits")
    at = datetime.fromisoformat(entry["at"].replace("Z","+00:00"))
    require(at.utcoffset() is not None, "timestamp needs timezone")
    kind = entry.get("kind","start")
    quote = entry["quote"]
    clean = clean_line(quote)
    if kind=="start":
        require(clean and UI_PREFIX.sub("",quote,count=1) in STAGE_START_QUOTES[stage], "invalid start quote")
    else:
        require(kind=="repair" and stage in REPAIR_STAGES and clean
                and not any(v[1] in quote for v in STEPS.values()), "invalid repair quote or stage")
        targets = entry["targets"]
        require(isinstance(targets,list) and targets and all(isinstance(t,str) and t.strip() for t in targets),
                "missing repair targets")
        require(repair_targets_match(quote, targets), "invalid repair quote or stage")
    return project.resolve(), at, hashes


def project_hash(project):
    if project.is_file():
        return sha256(project.read_bytes()).hexdigest()
    require(project.is_dir() and project.suffix.lower()==".eprj3","missing or unsupported project")
    files = []
    pending = [project]
    while pending:
        for path in pending.pop().iterdir():
            info = path.lstat()
            require(not path.is_symlink() and not (getattr(info,"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT),
                    "linked project member")
            if stat.S_ISDIR(info.st_mode):
                pending.append(path)
            else:
                require(stat.S_ISREG(info.st_mode),"unsupported project member")
                files.append(path.relative_to(project).as_posix())
    require(files,"empty project directory")
    digest = sha256()
    for name in sorted(files):
        for data in (name.encode("utf8"), (project/name).read_bytes()):
            digest.update(len(data).to_bytes(8,"big"))
            digest.update(data)
    return digest.hexdigest()


def verify_inputs(hashes, project, source, tag, enet, evidence, plan=None):
    # Each declared role has one source. A generic digest can bind the live
    # project when it is itself the primary input.
    if "sha256" in hashes and "enet-sha256" in hashes and enet is None:
        return {}
    paths = {}
    for key in hashes:
        if key=="project-sha256":
            paths[key]=project
        elif key=="routing-plan-sha256":
            paths[key]=plan or source
        elif key=="enet-sha256" and enet is not None:
            paths[key]=enet
        else:
            paths[key]=source
    if "project-sha256" in paths and paths.get("sha256") == project:
        return {}
    if plan and paths.get("routing-plan-sha256")!=plan:
        return {}
    if "routing-plan-sha256" in paths:
        plan_path = paths["routing-plan-sha256"]
        if plan_path==project or any(p==plan_path for k,p in paths.items() if k!="routing-plan-sha256"):
            return {}
    if tag and (tag not in paths or paths[tag]!=source):
        return {}
    if tag and any(path==source and key!=tag and key!="project-sha256" for key,path in paths.items()):
        return {}
    if source not in paths.values() or (enet and paths.get("enet-sha256")!=enet):
        return {}
    if paths.get("project-sha256")!=project and paths.get("sha256")!=project:
        return {}
    checked = {key:{"path":str(path),"sha256":evidence[path]} for key,path in paths.items()}
    if any(checked[key]["sha256"]!=expected for key,expected in hashes.items()):
        return {}
    return checked


def same_external_inputs(start, repair, checked, project):
    for role in ("routing-plan-sha256", "enet-sha256"):
        if start.get(role) != repair.get(role):
            return False
    paired = {"project-sha256", "sha256"}
    ext_start = start["sha256"] if paired <= start.keys() else None
    ext_repair = repair["sha256"] if paired <= repair.keys() else None
    if ext_start != ext_repair:
        return False
    return ext_repair is None or Path(checked["sha256"]["path"]) != project


def validate_routing_plan(plan, board, enet_hash, placement_hash):
    require(isinstance(plan,dict) and isinstance(board,dict),"invalid routing evidence")
    fanout = plan.get("fanout_and_vias")
    require(isinstance(fanout,(dict,list)) and fanout,"missing fanout_and_vias")
    corridors = plan.get("corridors_and_return")
    require(isinstance(corridors,dict),"missing corridors_and_return")
    corridor = corridors.get("gnd_return_corridor")
    require((isinstance(corridor,str) and corridor.strip()) or (isinstance(corridor,dict) and corridor),
            "missing gnd_return_corridor")
    split = plan.get("routing_split")
    require(isinstance(split,dict),"missing routing_split")
    for key in ("locked_nets","auto_routing_whitelist","ignore_nets"):
        nets = split.get(key)
        require(isinstance(nets,list) and all(isinstance(n,str) and n.strip() for n in nets),"invalid "+key)
    require(split["locked_nets"] or split["auto_routing_whitelist"],"missing planned nets")
    baseline = plan.get("baseline")
    require(isinstance(baseline,dict)
            and baseline.get("enet_sha256")==enet_hash and baseline.get("placement_sha256")==placement_hash,
            "routing plan baseline mismatch")
    constraints = plan.get("constraints")
    require(isinstance(constraints,dict) and "allowed_sides" in constraints,"missing routing constraints")
    stack = layer_ids(constraints.get("expected_stackup"),"expected_stackup")
    layers = layer_ids(constraints.get("allowed_copper_layers"),"allowed_copper_layers")
    require(set(layers)<=set(stack),"allowed copper outside stackup")
    for key in ("min_width_mil","min_via_diameter_mm","min_via_hole_mm"):
        require(finite(constraints.get(key))>0,"invalid "+key)
    require(not stackup_issues(board,constraints),"placement stackup mismatch")
    require(not side_issues(components(board),constraints),"placement side mismatch")


def read_delegation(filename, project, inputs):
    path = Path(filename).resolve(strict=True)
    project_dir = project if project.is_dir() else project.parent
    require(path.is_file() and not path.is_relative_to(project_dir),"delegation inside project or not a file")
    require(not any(path.samefile(other) for other in inputs),"delegation overlaps an input")
    raw = path.read_bytes()
    grant = json.loads(raw)
    require(isinstance(grant,dict) and grant.get("workflow")=="7step-v2","invalid delegation workflow")
    subject = Path(grant["project"])
    require(subject.is_absolute() and subject.resolve()==project,"invalid delegation project")
    require(isinstance(grant["delegate"],str) and re.fullmatch(r"delegate:[A-Za-z0-9_.:-]+",grant["delegate"]),
            "invalid delegate")
    stages = grant["allowed_stages"]
    require(isinstance(stages,list) and stages and all(s in ("3","4","5","6","7","8") for s in stages),
            "invalid delegated stages")
    require("8" not in stages or grant.get("allow_copper_routing") is True,"routing delegation required")
    require(all(isinstance(grant[k],str) for k in ("issued_at","expires_at")),"invalid delegation timestamp")
    issued,expires = [datetime.fromisoformat(grant[k].replace("Z","+00:00")) for k in ("issued_at","expires_at")]
    require(issued.utcoffset() is not None and expires.utcoffset() is not None
            and timedelta(0)<expires-issued<=timedelta(days=1),"invalid delegation interval")
    limit = grant["max_entries"]
    require(type(limit) is int and 1<=limit<=30,"invalid delegation limit")
    require(clean_line(grant["quote"]) and not REFUSAL.search(grant["quote"])
            and not re.search(r"不|勿|禁止|撤销|取消|停止|未授权",grant["quote"]),"invalid delegation quote")
    return grant, issued, expires, {"delegation_path":str(path),"delegation_sha256":sha256(raw).hexdigest()}


def approval(a, *, approvals_path=SKILL_ROOT/"ours/approvals.json", lock_path=SKILL_ROOT/"ours/official.lock"):
    external = getattr(a, "approvals", None)
    if external:
        approvals_path = Path(external).resolve()
    result = {"ok":False, "verified_inputs":{}, "warnings":[], "approvals_path":str(approvals_path), "lock_path":str(lock_path),
              "input_file":str(Path(a.input_file).resolve())}
    try:
        if external:
            project = Path(a.project).resolve()
            require(not approvals_path.is_relative_to(project if project.is_dir() else project.parent), "approval ledger inside project")
        raw = approvals_path.read_bytes()
        result["approvals_sha256"] = sha256(raw).hexdigest()
        lock_raw = lock_path.read_bytes()
        result["lock_sha256"] = sha256(lock_raw).hexdigest()
        locks = parse_lock(lock_raw)
        project = Path(a.project)
        require(project.is_absolute(), "absolute project path required")
        project = project.resolve(strict=True)
        evidence = {project:project_hash(project)}
        result["project_sha256"] = evidence[project]
        source = Path(a.input_file).resolve(strict=True)
        enet = Path(a.enet_file).resolve(strict=True) if a.enet_file else None
        plan = Path(a.routing_plan).resolve(strict=True) if getattr(a,"routing_plan",None) else None
        placement = None
        snapshots = {}
        if a.stage=="8":
            plan = plan or source
            require(enet and getattr(a,"placement_baseline",None),"missing routing baseline files")
            placement = Path(a.placement_baseline).resolve(strict=True)
            require(len({project,enet,plan,placement})==4,"ambiguous routing baseline files")
        for path in (source,enet,plan,placement):
            if path is not None and path not in evidence:
                require(path.is_file(),"input must be a regular file")
                contents = path.read_bytes()
                evidence[path]=sha256(contents).hexdigest()
                if placement and path in (plan,placement):
                    snapshots[path]=json.loads(contents)
        if placement:
            validate_routing_plan(snapshots[plan],snapshots[placement],evidence[enet],evidence[placement])
        result["computed_input"] = "sha256:"+evidence[source]
        starts, candidates = [], []
        entries = json.loads(raw)["entries"]
        require(isinstance(entries,list), "invalid ledger")
        inputs = [approvals_path,*evidence]
        current = read_delegation(a.delegation_file,project,inputs) if getattr(a,"delegation_file",None) else None
        historical = (read_delegation(a.historical_delegation_file,project,inputs)
                      if getattr(a,"historical_delegation_file",None) and a.repair_quote else None)
        validated = []
        for i,entry in enumerate(entries):
            try:
                require(isinstance(entry,dict),"invalid entry")
                if "workflow" not in entry:
                    continue
                recorded, at, hashes = validate_entry(entry,locks)
            except (KeyError,ValueError,TypeError,AttributeError,OSError,RuntimeError) as exc:
                result["warnings"].append({"index":i,"reason":str(exc)})
                continue
            if recorded==project:
                validated.append((i,entry,at,hashes))
        def within_quota(record):
            if record is None:
                return None
            grant,issued,expires,_ = record
            count = sum(e["approver"]==grant["delegate"] and issued<=t<=expires for _,e,t,_ in validated)
            return record if count<=grant["max_entries"] else None

        def permits(record, actor, at):
            if record is None:
                return False
            grant,issued,expires,_ = record
            return actor==grant["delegate"] and a.stage in grant["allowed_stages"] and issued<=at<=expires

        current,historical = within_quota(current),within_quota(historical)
        now = datetime.now(timezone.utc)
        for i,entry,at,hashes in validated:
            if entry["stage"]!=a.stage:
                continue
            actor = entry["approver"]
            kind = entry.get("kind","start")
            live = actor=="user" or (permits(current,actor,at) and at<=now<=current[2])
            past = kind=="start" and a.repair_quote and (permits(historical,actor,at) or permits(current,actor,at))
            if not live and not past:
                continue
            if kind=="start":
                if placement and snapshots[plan]["baseline"].get("project_sha256",hashes["project-sha256"]) != hashes["project-sha256"]:
                    continue
                starts.append((at,hashes))
            if not live:
                continue
            checked = verify_inputs(hashes,project,source,a.input_tag,enet,evidence,plan)
            if checked and placement:
                checked["placement-baseline"]={"path":str(placement),"sha256":evidence[placement]}
            if checked and ((a.repair_quote is None and kind=="start") or
                                    (kind=="repair" and entry["quote"]==a.repair_quote)):
                candidates.append((at,i,entry,hashes,checked))
        for at,_,entry,hashes,checked in sorted(candidates,reverse=True):
            if a.repair_quote is None or any(
                    start_at < at and same_external_inputs(start_hashes,hashes,checked,project)
                    for start_at,start_hashes in starts):
                return dict(result,ok=True,verified_inputs=checked,stage=a.stage,at=entry["at"],kind=entry.get("kind","start"),
                            targets=entry.get("targets",[]),approver=entry["approver"],
                            **(current[3] if entry["approver"]!="user" else {}))
        result["error"] = "no_matching_v2_approval"
    except (KeyError,ValueError,TypeError,OSError) as exc:
        result["error"] = str(exc)
    return result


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
    diagnostics = issues if spec.get("require_outline_and_drill") is True else warnings
    outlines = files.get(".gko", []) + files.get(".gm1", [])
    if not outlines:
        diagnostics.append(["missing_outline_layer"])
    for entry in outlines:
        if not closed_gerber_outline(archive.read(entry)):
            diagnostics.append(["invalid_outline_layer", entry.filename])
    drills = files.get(".drl", [])
    no_drill = spec.get("allow_no_drill") is True
    if not drills and not no_drill:
        diagnostics.append(["missing_drill_file"])
    for entry in drills:
        status = drill_program_status(archive.read(entry))
        if status == "invalid" or (status == "empty" and not no_drill):
            diagnostics.append(["invalid_drill_file", entry.filename])
    for side,ext in [("top",".gtp"),("bottom",".gbp")]:
        openings=sum(g["flash"]+g["region"] for f in files.get(ext,[])
                     for g in [gerber_graphics(archive.read(f))])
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


def netlist(a):
    parts, nets, owners = parse_netlist_graph(read_json(a.netlist))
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
        ref_parts, ref_nets, ref_owners = parse_netlist_graph(read_json(a.reference_netlist))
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
        ("check-approval",approval,"project stage input-file","input-tag repair-quote enet-file approvals routing-plan placement-baseline delegation-file historical-delegation-file"),
        ("slice-pdf",slice_pdf,"pdf out-dir vendor mpn package","pages"),
        ("check-netlist",netlist,"netlist","allow-single-pin-prefix allow-bridged-pair reference-netlist reference-net-map allow-reference-diff"),
        ("check-placement",placement,"current","locked-baseline ratsnest-eval"),
        ("check-copper",copper,"board",""),
        ("check-fab",fab,"gerber bom cpl spec","out-clean-cpl empty-reason out-report"),
    ):
        sub = commands.add_parser(name,allow_abbrev=False)
        sub.set_defaults(handler=handler)
        for key in required.split():
            sub.add_argument("--"+key,required=True, choices=list(STEPS) if key=="stage" else None)
        for key in optional.split():
            sub.add_argument("--"+key,choices=sorted(HASH_TAGS) if key=="input-tag" else None)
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
