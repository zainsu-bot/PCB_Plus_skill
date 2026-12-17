"""Exercise the production CLI on isolated exports, then audit the read-only vendor baseline."""
import hashlib
import importlib.util
from argparse import Namespace
from unittest.mock import patch
import shutil
import math
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ours/scripts"))
from sync_official import official_dir
OFFICIAL = official_dir()
SCRIPT = ROOT / "ours/scripts/verify_pcb_plus.py"


module_spec=importlib.util.spec_from_file_location("verify_pcb_plus",SCRIPT)
verify=importlib.util.module_from_spec(module_spec)
module_spec.loader.exec_module(verify)


class Checks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def data(self,name,value):
        path = (self.root / "project" if name.endswith((".eprj2",".eprj3")) else self.root) / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(value),encoding="utf8")
        return path

    def cli(self,name,ok=True,**args):
        cmd = [sys.executable,"-B",str(SCRIPT),name]
        for key,value in args.items():
            cmd.extend(["--"+key.replace("_","-"),str(value)])
        run = subprocess.run(cmd,capture_output=True,text=True)
        result = json.loads(run.stdout)
        self.assertEqual((run.returncode,result["ok"]),(0 if ok else 1,ok),result)
        return result

    def test_approval(self):
        lock = self.root/"lock"
        lock.write_text("api "+"a"*40)
        source = self.data("snapshot", {"version": 2})
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        project = self.root/"work"/"a.eprj3"
        project.parent.mkdir()
        project.write_bytes(b"board")
        live = hashlib.sha256(project.read_bytes()).hexdigest()
        args = Namespace(enet_file=None,project=str(project),stage="3",input_file=source,input_tag=None,repair_quote=None)
        start = dict(stage="3",quote="可以开始：库冻结",project=str(project),
                     input="project-sha256:"+live+"; enet-sha256:"+digest,
                     at="2026-11-27T00:00:00Z",official={"api":"a"*40},approver="user",workflow="7step-v2")
        def check(rows,ok):
            res=verify.approval(args,approvals_path=self.data("ledger",{"entries":rows}),lock_path=lock)
            self.assertEqual(res["ok"],ok,res)
            self.assertEqual(res["computed_input"],"sha256:"+digest)
            return res
        check([{k:v for k,v in start.items() if k!="workflow"}],False)
        check([dict(start,workflow="old")],False)
        check([dict(start,official={"api":"b"*40})],False)
        if os.name=="nt":
            args.project=str(project).swapcase()
        check([start],True)
        check([dict(start,quote="(Recommended) 确认接棒输入与工艺偏好，"+start["quote"])],True)
        for text in ("暂不"+start["quote"], start["quote"]+"，可以开始：布线", start["quote"]+"\n",start["quote"]+"\r附言"):
            check([dict(start,quote=text)],False)
        for stage,quote,ok in (
            ("3","确认接棒输入与工艺偏好，可以开始：库冻结",True),
            ("4","确认库冻结清单，可以开始：原理图绘制",True),
            ("5","确认第 4 步自检通过，可以开始：原理图审查",True),
            ("6","可以开始：板框机械",True),
            ("6","(Recommended) 确认层叠与制板工艺方案，可以开始：板框机械",True),
            ("7","确认板框机械与层叠基线，可以开始：摆件",True),
            ("8","确认布线规划单，可以开始：布线",True),
            ("8","1. (Recommended) 确认四段式布线规划单，可以开始：布线",True),
            ("9","确认当前 PCB，可以开始：投板资料",True),
            ("8","暂缓，可以开始：布线",False),
            ("8","确认收到布线规划单，可以开始：布线",False),
            ("8","稍后决定，可以开始：布线",False),
            ("8","确认布线规划单待议，可以开始：布线",False),
            ("8","不是现在，可以开始：布线",False),
            ("8","不 要，可以开始：布线",False),
            ("8","确认\u200b布线规划单，可以开始：布线",False),
            ("8","确认布线规划单，可以开始：布线\u2028附加内容",False),
            ("8","确认布线规划单，可以开始：布线，并授权改原理图和写铜",False),
            ("8","可以开始：布线",False),
            ("8","可以开始：布线（确认布线规划单）",False),
            ("8","确认布线规划单，可以开始：布线（改库）",False),
            ("8","确认暂缓布线规划，可以开始：布线",False),
        ):
            with self.subTest(stage=stage,quote=quote):
                row=dict(start,stage=stage,quote=quote)
                locks_for_row=dict(start["official"])
                if stage in ("4","5"):
                    req_sub=verify.STAGE_REQUIRED_SUBSKILLS[stage]
                    with self.assertRaisesRegex(ValueError,f"stage_{stage}_missing_official_subskill"):
                        verify.validate_entry(row,dict(locks_for_row,**{req_sub:"c"*40}))
                    locks_for_row[req_sub]="c"*40
                    row["official"]=dict(locks_for_row)
                if stage=="8":
                    row["input"]+=";routing-plan-sha256:"+"a"*64
                if ok:
                    verify.validate_entry(row,locks_for_row)
                else:
                    with self.assertRaisesRegex(ValueError,"invalid start quote"):
                        verify.validate_entry(row,locks_for_row)
        args.stage="3"
        args.input_tag="project-sha256"
        check([start],False)
        args.input_tag=None
        repair=dict(start,kind="repair",quote="确认局部返修 [U1]：修复符号",targets=["U1"],at="2026-11-27T01:00:00Z")
        check([repair],False)
        for text in ("确认收到 U1","稍后决定","再议 U1","观望","暂缓修复 U1","不要修复 U1","修复\u200bU1","修复\u2029U1"," 修复 U1","请修复 U1，可以开始：布线","请修复\nU1"):
            args.repair_quote=text
            check([start,dict(repair,quote=text)],False)
        args.repair_quote=repair["quote"]
        check([repair],False)
        check([start,dict(repair,targets=[])],False)
        check([start,dict(repair,at=start["at"])],False)
        check([start,dict(repair,kind="start")],False)
        check([dict(start,project=str(project.parent/"b.eprj3")),repair],False)
        res=check([None,start,dict(start,at="invalid"),repair],True)
        self.assertEqual(len(res["warnings"]),2)
        self.assertEqual(res["targets"],["U1"])
        args.repair_quote=start["quote"]
        check([start,dict(repair,quote=start["quote"])],False)
        args.repair_quote=None
        source.write_bytes(b"changed")
        digest=hashlib.sha256(source.read_bytes()).hexdigest()
        check([start],False)

    def test_repair_external_spec_binding(self):
        project = self.data("board.eprj2", {"revision":0})
        extra = self.data("spec.json", {"width":5})
        def digest(path):
            return hashlib.sha256(path.read_bytes()).hexdigest()
        def inputs():
            return "project-sha256:"+digest(project)+";sha256:"+digest(extra)
        start = dict(stage="6",approver="user",workflow="7step-v2",at="2026-01-01T00:00:00Z",
                     project=str(project),quote="可以开始：板框机械",input=inputs(),
                     official=verify.parse_lock((ROOT/"ours/official.lock").read_bytes()))
        def check(rows,ok,source,**options):
            return self.cli("check-approval",ok,stage="6",project=project,input_file=source,
                            approvals=self.data("ledger.json",{"entries":rows}),**options)
        check([start],True,extra,input_tag="sha256")
        both_project = "project-sha256:"+digest(project)+";sha256:"+digest(project)
        check([dict(start,input=both_project)],False,project,input_tag="sha256")
        self.data("board.eprj2", {"revision":1})
        repair = dict(start,kind="repair",at="2026-01-02T00:00:00Z",targets=["outline"],
                      quote="确认局部返修 [outline]：调整板框圆角",input=inputs())
        options = dict(repair_quote=repair["quote"])
        result = check([start,repair],True,extra,input_tag="sha256",**options)
        self.assertEqual(result["kind"],"repair")
        dropped = dict(repair,input="project-sha256:"+digest(project))
        check([start,dropped],False,project,**options)
        swapped = dict(repair,input="sha256:"+digest(project))
        check([start,swapped],False,project,**options)
        self.data("spec.json", {"width":6})
        check([start,dict(repair,input=inputs())],False,extra,input_tag="sha256",**options)

    def test_stage8_plan_binding(self):
        project=self.data("board.eprj2",{})
        enet=self.data("board.enet",{"net":"CLK"})
        board=dict(components={"U1":{"side":"top"}},copper_layers=[1,2])
        placement=self.data("placement.json",board)
        digest=lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
        constraints=dict(expected_stackup=[1,2],allowed_sides=["top"],allowed_copper_layers=[1],
                         min_width_mil=4,min_via_diameter_mm=.5,min_via_hole_mm=.25)
        plan=dict(fanout_and_vias=["north"],corridors_and_return={"gnd_return_corridor":"bottom"},
                  routing_split=dict(locked_nets=["CLK"],auto_routing_whitelist=[],ignore_nets=["CLK"]),
                  baseline=dict(enet_sha256=digest(enet),placement_sha256=digest(placement)),constraints=constraints)
        file=self.data("plan.json",plan)
        locks=verify.parse_lock((ROOT/"ours/official.lock").read_bytes())
        base="project-sha256:"+digest(project)+";enet-sha256:"+digest(enet)
        row=dict(stage="8",approver="user",workflow="7step-v2",at="2026-01-01T00:00:00Z",project=str(project),official=locks,
                 quote="1. (Recommended) 确认四段式布线规划单，可以开始：布线")
        def sign():
            row["input"]=base+";routing-plan-sha256:"+digest(file)
        def check(ok,entries=None,**changes):
            args=dict(project=project,stage="8",input_file=file,enet_file=enet,placement_baseline=placement,
                      approvals=self.data("ledger.json",{"entries":[row] if entries is None else entries}))
            args.update(changes)
            return self.cli("check-approval",ok,**{k:v for k,v in args.items() if v is not None})
        sign()
        result=check(True)
        self.assertEqual(result["verified_inputs"]["placement-baseline"]["sha256"],digest(placement))
        from datetime import datetime, timedelta, timezone
        now = datetime.now(timezone.utc)
        delegated = dict(row, approver="delegate:router", at=now.isoformat())
        grant = dict(workflow="7step-v2", project=str(project), delegate=delegated["approver"],
                     allowed_stages=["8"], issued_at=(now-timedelta(hours=1)).isoformat(),
                     expires_at=(now+timedelta(hours=1)).isoformat(), max_entries=1, quote="授权本轮布线")
        with tempfile.TemporaryDirectory() as external:
            grant_path = Path(external)/"delegation.json"
            grant_path.write_text(json.dumps(grant), encoding="utf8")
            check(False, entries=[delegated], delegation_file=grant_path)
            grant["allow_copper_routing"] = True
            grant_path.write_text(json.dumps(grant), encoding="utf8")
            approved = check(True, entries=[delegated], delegation_file=grant_path)
            self.assertEqual(approved["delegation_sha256"], digest(grant_path))
            self.assertEqual(Path(approved["delegation_path"]), grant_path.resolve())
        check(True,routing_plan=file,input_file=project)
        check(False,enet_file=None)
        check(False,placement_baseline=None)
        row["input"]=base
        check(False)
        sign()
        file.write_bytes(file.read_bytes()+b" ")
        check(False)
        sign()
        placement.write_bytes(placement.read_bytes()+b" ")
        check(False)
        plan["baseline"]["placement_sha256"]=digest(placement)
        constraints["expected_stackup"]=[2,1]
        self.data("plan.json",plan)
        sign()
        self.assertIn("stackup",check(False)["error"])
        constraints["expected_stackup"]=[1,2]
        constraints["allowed_sides"]=["bottom"]
        self.data("plan.json",plan)
        sign()
        self.assertIn("side",check(False)["error"])


        constraints["allowed_sides"]=["top"]
        # Sign a valid A before changing the external plan to B.
        self.data("plan.json",plan)
        sign()
        start_a = dict(row)
        initial_project = digest(project)
        plan["baseline"]["project_sha256"] = initial_project
        plan["fanout_and_vias"] = ["south"]
        self.data("plan.json",plan)
        sign()
        start_b = dict(row)
        repair = dict(row,kind="repair",at="2026-01-02T00:00:00Z",quote="确认局部返修 [CLK]：修复走线",targets=["CLK"])
        check(False,entries=[start_a,repair],repair_quote=repair["quote"])
        check(True,entries=[start_b])
        project.write_bytes(b"board after routing")
        repair["input"] = repair["input"].replace("project-sha256:"+initial_project,
                                                  "project-sha256:"+digest(project))
        wrong_start = dict(start_b,input=repair["input"])
        check(False,entries=[wrong_start])
        check(False,entries=[wrong_start,repair],repair_quote=repair["quote"])
        result = check(True,entries=[start_a,start_b,repair],repair_quote=repair["quote"])
        self.assertEqual(result["kind"],"repair")
        self.assertEqual(result["targets"],["CLK"])

    def test_live_project_cli(self):
        # Isolated installation exercises real CLI exit codes and fixed skill-relative paths.
        script=self.root/"skill/ours/scripts/verify_pcb_plus.py"
        script.parent.mkdir(parents=True)
        shutil.copyfile(SCRIPT,script)
        ours=script.parent.parent
        (ours/"official.lock").write_text("api "+"a"*40)
        project=self.data("demo.eprj3",{"board":1})
        enet=self.data("export.enet",{"net":"VCC"})
        extra=self.data("spec.json",{"spec":1})
        digest=lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
        project_token="project-sha256:"+digest(project)
        net_token="enet-sha256:"+digest(enet)
        def check(tokens,source,ok,*options):
            row=dict(stage="3",project=str(project),approver="user",workflow="7step-v2",input=tokens,
                     at="2026-11-27T00:00:00Z",quote="可以开始：库冻结",official={"api":"a"*40})
            (ours/"approvals.json").write_text(json.dumps({"entries":[row]}))
            run=subprocess.run([sys.executable,"-B",str(script),"check-approval","--project",str(project),
                                "--stage","3","--input-file",str(source),*options],capture_output=True,text=True)
            res=json.loads(run.stdout)
            self.assertEqual((run.returncode,res["ok"]),(0 if ok else 1,ok),res)
            return res
        both=project_token+";"+net_token
        res=check(both,enet,True)
        external=self.root/"separate-ledger.json"
        shutil.copyfile(ours/"approvals.json",external)
        check(both,enet,True,"--approvals",str(external))
        self.assertEqual(res["project_sha256"],digest(project))
        self.assertEqual(res["verified_inputs"]["enet-sha256"]["path"],str(enet.resolve()))
        check(both+";sha256:"+digest(extra),extra,True,"--enet-file",str(enet),"--input-tag","sha256")
        check(both+";free text",enet,False)
        check(both+";"+net_token,enet,False)
        check(both,extra,False,"--enet-file",str(enet))
        old=self.root/"old.eprj3"
        shutil.copyfile(project,old)
        check(project_token,old,False)
        project.write_bytes(b"updated")
        check(both,enet,False)
        check(project_token,old,False)
        project.unlink()
        check(both,enet,False)
        project.mkdir()
        check(project_token,project,False)
        (project/"a").write_bytes(b"A")
        (project/"b").write_bytes(b"B")
        parts=[b"a",b"A",b"b",b"B"]
        directory_hash=hashlib.sha256(b"".join(len(v).to_bytes(8,"big")+v for v in parts)).hexdigest()
        check("project-sha256:"+directory_hash,project,True)
        (project/"a").rename(project/"c")
        check("project-sha256:"+directory_hash,project,False)

    def test_stage3_first_article_and_freeze(self):
        import copy
        locks = verify.parse_lock((ROOT / "ours/official.lock").read_bytes())
        work = self.root / "work"
        work.mkdir()
        proj_eprj2 = work / "buck_module.eprj2"
        old_proj = work / "legacy_active.eprj2"
        proj_eprj2.write_bytes(b"initial-eprj2")
        old_proj.write_bytes(b"stale-eprj2")
        spec_file = self.data("handoff_spec.json", {"rail": "3V3"})
        spec_sha = hashlib.sha256(spec_file.read_bytes()).hexdigest()

        # 1. Ordinary Stage 3 start via check-approval still succeeds without trial/freeze evidence.
        def ledger_for(proj_path, stage="3", quote="确认接棒输入与工艺偏好，可以开始：库冻结"):
            p_sha = verify.project_hash(proj_path)
            entry = dict(
                workflow="7step-v2",
                stage=stage,
                approver="user",
                project=str(proj_path),
                input=f"project-sha256:{p_sha};sha256:{spec_sha}",
                quote=quote,
                at="2026-12-17T01:00:00Z",
                official={"easyeda-api-skill": locks["easyeda-api-skill"]},
            )
            return self.data("stage3_ledger.json", {"entries": [entry]})

        ordinary = self.cli(
            "check-approval",
            True,
            stage="3",
            project=proj_eprj2,
            input_file=spec_file,
            input_tag="sha256",
            approvals=ledger_for(proj_eprj2),
        )
        self.assertEqual(ordinary["stage"], "3")
        self.assertNotIn("library_verification", ordinary)

        bom = {
            "U1": {
                "mpn": "TPS62177DQCR",
                "source_device_id": "0819f05c4eef4c71ace90d822a990e87:dev_tps62177",
                "pins": ["1", "2", "3", "9"],
                "pads": ["1", "2", "3", "9", "MP1"],
                "pin_to_pads": {"1": ["1"], "2": ["2"], "3": ["3"], "9": ["9"]},
            },
            "R1": {
                "mpn": "RC0603FR-0710KL",
                "source_device_id": "0819f05c4eef4c71ace90d822a990e87:dev_r10k",
                "pins": ["1", "2"],
                "pads": ["1", "2"],
                "pin_to_pads": {"1": ["1"], "2": ["2"]},
            },
            "C1": {
                "mpn": "CL10A106KP8NNNC",
                "source_device_id": "0819f05c4eef4c71ace90d822a990e87:dev_c10u",
                "pins": ["1", "2"],
                "pads": ["1", "2"],
                "pin_to_pads": {"1": ["1"], "2": ["2"]},
            },
        }
        bom_path = self.data("bom.json", bom)

        proj_eprj2.write_bytes(b"trial-saved-eprj2")
        trial_sha = verify.project_hash(proj_eprj2)
        u1_instance = {
            "ref": "U1",
            "instance_id": "inst_u1_1",
            "mpn": "TPS62177DQCR",
            "device_id": "proj_dev_u1",
            "symbol_id": "proj_sym_u1",
            "footprint_id": "proj_fp_u1",
            "pins": ["9", "3", "2", "1"],
            "pads": ["1", "2", "3", "9", "MP1"],
            "pin_to_pads": {"1": ["1"], "2": ["2"], "3": ["3"], "9": ["9"]},
        }
        base_evidence = {
            "created": {
                "method": "dmt_Project.createProject",
                "path": str(proj_eprj2),
                "format": "eprj2",
                "project_id": "proj_uuid_1001",
            },
            "active": {
                "path": str(proj_eprj2),
                "format": "eprj2",
                "project_id": "proj_uuid_1001",
                "session": "sess_write_1",
            },
            "ref": "U1",
            "copy": {
                "api": "lib_Device.copy",
                "source_library": {"kind": "uuid", "value": "0819f05c4eef4c71ace90d822a990e87"},
                "library": {"kind": "sentinel", "value": "project"},
                "source_device_id": bom["U1"]["source_device_id"],
                "device_id": "proj_dev_u1",
                "symbol_id": "proj_sym_u1",
                "footprint_id": "proj_fp_u1",
            },
            "place": {
                "api": "sch_SourcePrimitiveComponent.add",
                "library": {"kind": "uuid", "value": "550e8400-e29b-41d4-a716-446655440000"},
                "device_id": "proj_dev_u1",
                "instance_id": "inst_u1_1",
            },
            "saved": True,
            "closed": True,
            "reopened": {
                "path": str(proj_eprj2),
                "format": "eprj2",
                "project_id": "proj_uuid_1001",
                "session": "sess_reopen_2",
                "project_sha256": trial_sha,
                "instances": [u1_instance],
            },
        }

        ev_trial_path = self.data("trial_ok.json", base_evidence)
        trial_res = self.cli("check-library", True, project=proj_eprj2, bom=bom_path,
                             evidence=ev_trial_path, phase="trial")
        self.assertEqual((trial_res["phase"], trial_res["ref"], trial_res["frozen_refs"]), ("trial", "U1", []))
        joint_trial = self.cli(
            "check-approval",
            True,
            stage="3",
            project=proj_eprj2,
            input_file=spec_file,
            input_tag="sha256",
            approvals=ledger_for(proj_eprj2),
            library_phase="trial",
            bom=bom_path,
            library_evidence=ev_trial_path,
        )
        self.assertEqual(joint_trial["library_verification"]["phase"], "trial")

        # 2. Full BOM freeze after batch copy under the exact same project, format, and interfaces.
        proj_eprj2.write_bytes(b"frozen-all-bom-eprj2")
        freeze_sha = verify.project_hash(proj_eprj2)
        frozen_parts = {
            "U1": {
                "mpn": bom["U1"]["mpn"],
                "source_device_id": bom["U1"]["source_device_id"],
                "device_id": "proj_dev_u1",
                "symbol_id": "proj_sym_u1",
                "footprint_id": "proj_fp_u1",
                "pins": bom["U1"]["pins"],
                "pads": bom["U1"]["pads"],
                "pin_to_pads": bom["U1"]["pin_to_pads"],
            },
            "R1": {
                "mpn": bom["R1"]["mpn"],
                "source_device_id": bom["R1"]["source_device_id"],
                "device_id": "proj_dev_r1",
                "symbol_id": "proj_sym_r1",
                "footprint_id": "proj_fp_r1",
                "pins": bom["R1"]["pins"],
                "pads": bom["R1"]["pads"],
                "pin_to_pads": bom["R1"]["pin_to_pads"],
            },
            "C1": {
                "mpn": bom["C1"]["mpn"],
                "source_device_id": bom["C1"]["source_device_id"],
                "device_id": "proj_dev_c1",
                "symbol_id": "proj_sym_c1",
                "footprint_id": "proj_fp_c1",
                "pins": bom["C1"]["pins"],
                "pads": bom["C1"]["pads"],
                "pin_to_pads": bom["C1"]["pin_to_pads"],
            },
        }
        freeze_evidence = copy.deepcopy(base_evidence)
        freeze_evidence["batch"] = {
            "path": str(proj_eprj2),
            "format": "eprj2",
            "project_id": "proj_uuid_1001",
            "project_sha256": freeze_sha,
            "copy": {"api": "lib_Device.copy", "library": {"kind": "sentinel", "value": "project"}},
            "place": {
                "api": "sch_SourcePrimitiveComponent.add",
                "library": {"kind": "uuid", "value": "550e8400-e29b-41d4-a716-446655440000"},
            },
            "parts": frozen_parts,
        }
        ev_freeze_path = self.data("freeze_ok.json", freeze_evidence)
        freeze_report = self.root / "library_freeze_report.json"
        freeze_res = self.cli("check-library", True, project=proj_eprj2, bom=bom_path,
                              evidence=ev_freeze_path, phase="freeze", out_report=freeze_report)
        self.assertEqual(freeze_res["frozen_refs"], ["C1", "R1", "U1"])
        self.assertTrue(json.loads(freeze_report.read_bytes())["ok"])
        freeze_ledger = ledger_for(proj_eprj2)
        joint_freeze = self.cli(
            "check-approval",
            True,
            stage="3",
            project=proj_eprj2,
            input_file=spec_file,
            input_tag="sha256",
            approvals=freeze_ledger,
            library_phase="freeze",
            bom=bom_path,
            library_evidence=ev_freeze_path,
        )
        self.assertEqual(joint_freeze["library_verification"]["frozen_refs"], ["C1", "R1", "U1"])
        self.cli("check-approval", False, stage="6", project=proj_eprj2, input_file=spec_file,
                 approvals=ledger_for(proj_eprj2, stage="6", quote="可以开始：板框机械"),
                 library_phase="freeze", bom=bom_path, library_evidence=ev_freeze_path)
        self.cli("check-approval", False, stage="3", project=proj_eprj2, input_file=spec_file,
                 input_tag="sha256", approvals=freeze_ledger, library_phase="freeze", bom=bom_path)

        # Helper asserting a failure blocks BOTH trial and freeze (including check-approval freeze gate).
        idx = 0
        def assert_blocks_freeze(mutator, *, trial_also_fails=True):
            nonlocal idx
            idx += 1
            bad = copy.deepcopy(freeze_evidence)
            mutator(bad)
            bad_path = self.data(f"bad_{idx}.json", bad)
            if trial_also_fails:
                proj_eprj2.write_bytes(b"trial-saved-eprj2")
                self.cli("check-library", False, project=proj_eprj2, bom=bom_path,
                         evidence=bad_path, phase="trial")
            proj_eprj2.write_bytes(b"frozen-all-bom-eprj2")
            self.cli("check-library", False, project=proj_eprj2, bom=bom_path,
                     evidence=bad_path, phase="freeze")
            self.cli("check-approval", False, stage="3", project=proj_eprj2, input_file=spec_file,
                     input_tag="sha256", approvals=freeze_ledger,
                     library_phase="freeze", bom=bom_path, library_evidence=bad_path)

        # 3. Stale active project (not switched / open_return shortcut) -> blocks trial & freeze.
        assert_blocks_freeze(lambda d: d["active"].update(path=str(old_proj)))
        assert_blocks_freeze(lambda d: d["active"].update(project_id="stale_proj_id"))
        assert_blocks_freeze(lambda d: d["active"].update(source="open_return"))
        assert_blocks_freeze(lambda d: d["reopened"].update(path=str(old_proj)))

        # 4. Session-only existence (not saved/closed, same session, or 0 instances on reopen) -> blocks trial & freeze.
        assert_blocks_freeze(lambda d: d.update(saved=False))
        assert_blocks_freeze(lambda d: d.update(closed=False))
        assert_blocks_freeze(lambda d: d["reopened"].update(session=d["active"]["session"]))
        assert_blocks_freeze(lambda d: d["reopened"].update(instances=[]))

        # 5. Duplicate instances / blind retry without re-read -> blocks trial & freeze.
        assert_blocks_freeze(lambda d: d["reopened"].update(
            instances=[u1_instance, dict(u1_instance, instance_id="inst_u1_dup")]
        ))
        assert_blocks_freeze(lambda d: d["reopened"].update(
            instances=[u1_instance, dict(u1_instance, ref="U?", instance_id="inst_unassigned")]
        ))
        assert_blocks_freeze(lambda d: d["place"].update(attempts=2))
        assert_blocks_freeze(lambda d: d["place"].update(reread_before_retry=False))

        # 6. Library selector misuse (project sentinel treated as path / uuid / id) -> blocks trial & freeze.
        assert_blocks_freeze(lambda d: d["copy"].update(library={"kind": "path", "value": "project"}))
        assert_blocks_freeze(lambda d: d["copy"].update(library={"kind": "path", "value": str(self.root / "project")}))
        assert_blocks_freeze(lambda d: d["place"].update(library={"kind": "uuid", "value": "project"}))
        assert_blocks_freeze(lambda d: d["place"].update(library={"kind": "id", "value": "project"}))
        assert_blocks_freeze(lambda d: d["place"].update(library={"kind": "uuid", "value": "not-a-valid-uuid"}))
        assert_blocks_freeze(lambda d: d["place"].update(library={"kind": "id", "value": str(proj_eprj2)}))

        # 7. Broken symbol/footprint association or pin-to-pad mapping -> blocks trial & freeze.
        assert_blocks_freeze(lambda d: d["reopened"]["instances"][0].update(symbol_id="wrong_sym"))
        assert_blocks_freeze(lambda d: d["reopened"]["instances"][0].update(footprint_id="wrong_fp"))
        assert_blocks_freeze(lambda d: d["reopened"]["instances"][0].update(pins=["1", "2", "3"]))
        assert_blocks_freeze(lambda d: d["reopened"]["instances"][0].update(
            pin_to_pads={"1": ["1"], "2": ["2"], "3": ["3"], "9": ["1"]}
        ))

        # 8. Switching project / format / interface in batch without re-verification or partial BOM -> blocks freeze.
        assert_blocks_freeze(lambda d: d["batch"].update(format="eprj3"), trial_also_fails=False)
        assert_blocks_freeze(lambda d: d["batch"].update(project_id="other_proj"), trial_also_fails=False)
        assert_blocks_freeze(lambda d: d["batch"]["place"].update(api="sch_PrimitiveComponent.create"),
                             trial_also_fails=False)
        assert_blocks_freeze(lambda d: d["batch"]["copy"].update(
            library={"kind": "uuid", "value": "550e8400-e29b-41d4-a716-446655440000"}
        ), trial_also_fails=False)
        assert_blocks_freeze(lambda d: d["batch"]["parts"]["R1"].update(
            place={"api": "sch_PrimitiveComponent.create", "library": d["place"]["library"]}
        ), trial_also_fails=False)
        assert_blocks_freeze(lambda d: d["batch"]["parts"].pop("C1"), trial_also_fails=False)
        assert_blocks_freeze(lambda d: d["batch"]["parts"]["U1"].update(device_id="mutated_dev"),
                             trial_also_fails=False)

        # Evidence or BOM inside project directory is rejected.
        inside_ev = work / "inside_evidence.json"
        inside_ev.write_text(json.dumps(freeze_evidence), encoding="utf8")
        self.cli("check-library", False, project=proj_eprj2, bom=bom_path, evidence=inside_ev, phase="freeze")
        inside_ev.unlink()

        # 9. Format neutrality: folder-based .eprj3 project with path + id selectors and valid reread retry also passes.
        eprj3_root = self.root / "v3work" / "power_stage.eprj3"
        eprj3_root.mkdir(parents=True)
        (eprj3_root / "project.json").write_bytes(b'{"v":3}')
        eprj3_trial_sha = verify.project_hash(eprj3_root)
        eprj3_ev = copy.deepcopy(freeze_evidence)
        for section in ("created", "active", "reopened", "batch"):
            eprj3_ev[section]["path"] = str(eprj3_root)
            eprj3_ev[section]["format"] = "eprj3"
            eprj3_ev[section]["project_id"] = "proj_v3_2002"
        eprj3_ev["copy"]["library"] = {"kind": "path", "value": str(eprj3_root)}
        eprj3_ev["place"]["library"] = {"kind": "id", "value": "embedded_v3_lib"}
        eprj3_ev["place"]["attempts"] = 2
        eprj3_ev["place"]["reread_before_retry"] = True
        eprj3_ev["batch"]["copy"]["library"] = {"kind": "path", "value": str(eprj3_root)}
        eprj3_ev["batch"]["place"]["library"] = {"kind": "id", "value": "embedded_v3_lib"}
        eprj3_ev["reopened"]["project_sha256"] = eprj3_trial_sha
        ev_v3_trial = self.data("v3_trial.json", eprj3_ev)
        self.cli("check-library", True, project=eprj3_root, bom=bom_path, evidence=ev_v3_trial, phase="trial")
        (eprj3_root / "devices.json").write_bytes(b'{"frozen":3}')
        eprj3_ev["batch"]["project_sha256"] = verify.project_hash(eprj3_root)
        ev_v3_freeze = self.data("v3_freeze.json", eprj3_ev)
        v3_res = self.cli("check-library", True, project=eprj3_root, bom=bom_path, evidence=ev_v3_freeze, phase="freeze")
        self.assertEqual((v3_res["format"], v3_res["frozen_refs"]), ("eprj3", ["C1", "R1", "U1"]))

        # 10. Slash-drift path, leftover non-BOM R_TEST, blind timeout retry, and dual-view readback binding.
        if proj_eprj2.as_posix() != str(proj_eprj2):
            assert_blocks_freeze(lambda d: d["reopened"].update(path=proj_eprj2.as_posix()))
        assert_blocks_freeze(lambda d: d["reopened"].update(
            instances=[u1_instance, dict(u1_instance, ref="R_TEST", instance_id="inst_r_test")]
        ))
        assert_blocks_freeze(lambda d: d["batch"].update(
            instances=[u1_instance, dict(u1_instance, ref="R_TEST", instance_id="inst_r_test")]
        ), trial_also_fails=False)
        assert_blocks_freeze(lambda d: d["copy"].update(timeouts=1))
        assert_blocks_freeze(lambda d: d["batch"]["copy"].update(timeouts=1), trial_also_fails=False)
        assert_blocks_freeze(lambda d: d["reopened"].update(
            readback_library={"kind": "uuid", "value": "550e8400-e29b-41d4-a716-446655440000"}
        ))
        assert_blocks_freeze(lambda d: d["batch"]["parts"]["R1"].update(
            readback_library={"kind": "uuid", "value": "550e8400-e29b-41d4-a716-446655440000"}
        ), trial_also_fails=False)

        # Dual-channel (.eprj2 uuid copy + 'project' sentinel Device.create fallback after timeout diff) passes when verified.
        proj_eprj2.write_bytes(b"frozen-all-bom-eprj2")
        dual_ev = copy.deepcopy(freeze_evidence)
        uuid_lib = {"kind": "uuid", "value": "137c41ba7993d4ce75afa98a6d9121796085bf8139588cb5be6b647939a3734f"}
        sent_lib = {"kind": "sentinel", "value": "project"}
        dual_ev["copy"].update(library=uuid_lib, timeouts=1, inventory_before_retry=True)
        dual_ev["reopened"]["readback_library"] = uuid_lib
        r1_inst = {
            "ref": "R1", "instance_id": "inst_r1_1", "mpn": bom["R1"]["mpn"],
            "device_id": "proj_dev_r1", "symbol_id": "proj_sym_r1", "footprint_id": "proj_fp_r1",
            "pins": bom["R1"]["pins"], "pads": bom["R1"]["pads"], "pin_to_pads": bom["R1"]["pin_to_pads"],
        }
        dual_ev["additional_trials"] = [{
            "ref": "R1",
            "copy": {
                "api": "lib_Device.create", "library": sent_lib,
                "source_device_id": bom["R1"]["source_device_id"],
                "device_id": "proj_dev_r1", "symbol_id": "proj_sym_r1", "footprint_id": "proj_fp_r1",
            },
            "place": {
                "api": "sch_SourcePrimitiveComponent.add", "library": sent_lib,
                "device_id": "proj_dev_r1", "instance_id": "inst_r1_1",
            },
            "saved": True, "closed": True,
            "reopened": {
                "path": str(proj_eprj2), "format": "eprj2", "project_id": "proj_uuid_1001",
                "session": "sess_reopen_3", "readback_library": sent_lib,
                "instances": [u1_instance, r1_inst],
            },
        }]
        dual_ev["batch"]["copy"] = {"api": "lib_Device.copy", "library": uuid_lib, "timeouts": 1, "inventory_before_retry": True}
        dual_ev["batch"]["parts"]["U1"]["readback_library"] = uuid_lib
        dual_ev["batch"]["parts"]["C1"]["readback_library"] = uuid_lib
        dual_ev["batch"]["parts"]["R1"].update(
            copy={"api": "lib_Device.create", "library": sent_lib},
            place={"api": "sch_SourcePrimitiveComponent.add", "library": sent_lib},
            readback_library=sent_lib,
        )
        self.cli("check-library", True, project=proj_eprj2, bom=bom_path,
                 evidence=self.data("dual_ok.json", dual_ev), phase="freeze")
        # Mixing sentinel readback on a uuid-written part in dual mode MUST fail:
        dual_bad = copy.deepcopy(dual_ev)
        dual_bad["batch"]["parts"]["C1"]["readback_library"] = sent_lib
        self.cli("check-library", False, project=proj_eprj2, bom=bom_path,
                 evidence=self.data("dual_bad_rb.json", dual_bad), phase="freeze")

    def test_approval_cli_sources(self):
        src=self.data("snapshot",{})
        base=[sys.executable,"-B",str(SCRIPT),"check-approval","--project",str(self.root/"a.eprj3"),"--stage","3"]
        for extra in ([],["--input","self-reported"],
                      ["--input-file",str(src),"--lock",str(src)]):
            run=subprocess.run(base+extra,capture_output=True,text=True)
            self.assertEqual(run.returncode,2)
            self.assertFalse(json.loads(run.stdout)["ok"])
        res=self.cli("check-approval",False,project=self.root/"a.eprj3",stage=3,input_file=src)
        for key,name in (("lock","official.lock"),("approvals","approvals.json")):
            p=ROOT/"ours"/name
            self.assertEqual(res[key+"_path"],str(p))
            self.assertEqual(res[key+"_sha256"],hashlib.sha256(p.read_bytes()).hexdigest())
        self.assertEqual(res["input_file"],str(src.resolve()))

    def test_netlist(self):
        nets={"I2C_SDA":["U1.1","L1.1"],"IIC_SDA":["U1.2"],"FB":["U1.3","U2.1"],"VOUT":["L1.2","C1.1"]}
        result=self.cli("check-netlist",False,netlist=self.data("a.enet",{"parts":{},"nets":nets}))
        self.assertEqual({i[0] for i in result["issues"]},{"single_pin_net","near_miss_net_typo","private_net_collision","unapproved_bridged_domain"})
        self.assertEqual(result["bridged_domains"],[["I2C_SDA","VOUT"]])

    def test_native_and_text_netlist(self):
        parts={r:{"props":{"Designator":r},"pinInfoMap":{"0":{"number":"1","net":"VCC"}}} for r in ["C1","U1"]}
        self.cli("check-netlist",netlist=self.data("export.enet",{"components":parts}))
        path=self.root/"pins.txt"
        path.write_text("VCC: C1.1 U1.1")
        self.cli("check-netlist",False,netlist=path)

    def test_official_ne555_and_zero_ohm(self):
        fixture=OFFICIAL/"easyeda-schematic-review-skill/tests/fixtures/projects/ne555.enet"
        self.assertIn(["single_pin_net","OUT"],self.cli("check-netlist",False,netlist=fixture)["issues"])
        pins={"1":{"number":"1","net":"TP_A"},"2":{"number":"2","net":"TEST_B"}}
        for value in ("0R","0Ω","0","0.0","0.0R","0欧","0欧姆","0 ohm","0 ohms"):
            path=self.data("bridge.enet",{"components":{"x":{"props":{"Designator":"R1","Value":value},"pinInfoMap":pins}}})
            blocked=self.cli("check-netlist",False,netlist=path,allow_single_pin_prefix="TP_,TEST_")
            self.assertIn(["unapproved_bridged_domain",["TEST_B","TP_A"]],blocked["issues"])
            res=self.cli("check-netlist",netlist=path,allow_single_pin_prefix="TP_,TEST_",allow_bridged_pair="TEST_B:TP_A")
            self.assertEqual(res["bridged_domains"],[["TEST_B","TP_A"]])
            self.assertFalse(self.cli("check-netlist",False,netlist=path)["ok"])

    def test_gnd_vcc_resistance(self):
        nets = {"GND":["R1.1","U1.1"], "VCC":["R1.2","U1.2"]}
        cases = [
            ({"Value":"0R"}, "", "unapproved_bridged_domain"),
            ({}, "", "missing_resistor_value"),
            ({"DeviceName":"RES_0603"}, "", "unknown_resistor_value"),
            ({"DeviceName":"R0603"}, "", "unknown_resistor_value"),
            ({"Value":"0R0"}, "", "unapproved_bridged_domain"),
            ({"Value":"4R7"}, "", None),
            ({"Value":"0R0"}, "GND:VCC", None),
            ({"Value":"10K","Manufacturer Part":"0R00"}, "", "unapproved_bridged_domain"),
            ({"DeviceName":"0"}, "", "unknown_resistor_value"),
        ]
        for fields,pair,issue in cases:
            with self.subTest(fields=fields, pair=pair):
                path = self.data("input.enet", {"parts":{"R1":fields},"nets":nets})
                result = self.cli("check-netlist",issue is None,netlist=path,allow_bridged_pair=pair)
                self.assertEqual([i[0] for i in result["issues"]], [issue] if issue else [])

    def test_resistance_units(self):
        for text,expected in [("0R0",0),("00R0",0),("R00",0),("0K0",0),("R010",0.01),
                              ("4K7 ±1% 1/8W",4700),("1M5",1500000),(".1 mΩ",0.0001),
                              ("1 MΩ",1000000),("100k 5% 0.1W",100000),("0R1",0.1)]:
            with self.subTest(text=text):
                self.assertAlmostEqual(verify.resistance_ohms(text),expected)
        for text in ["0603","R0402","RC0603","RES_0603","ABC100K","123","0","0.0"]:
            self.assertIsNone(verify.resistance_ohms(text))
        self.assertEqual(verify.resistance_ohms("0.0",allow_bare_zero=True),0.0)

    def test_reference_netlist_passive_audit(self):
        for text,expected in [("100nF",1e-7),("0.1uF",1e-7),("0.1µF 16V X7R",1e-7),("4u7",4.7e-6),
                              ("1.0 µF ±10% 10V",1e-6),("18 pF C0G",18e-12),("10µF 0603",1e-5)]:
            with self.subTest(text=text):
                self.assertAlmostEqual(verify.capacitance_farads(text),expected)
        for bad in ("0402","C0603","100","0uF","-1nF"):
            self.assertIsNone(verify.capacitance_farads(bad))
        ref_net = self.data("ref.enet", {
            "parts": {
                "C1": {"Value": "1.0µF"},
                "C2": {"Value": "0.1µF"},
                "C3": {"Value": "10µF"},
                "C9": {"Value": "4.7µF"},
                "R1": {"Value": "100k"},
            },
            "nets": {
                "VDD": ["U1.1", "C1.1", "C2.1", "C3.1"],
                "RST_N": ["U1.2", "R1.1"],
                "LEGACY_IO": ["U1.3", "C9.1"],
                "GND": ["U1.4", "C1.2", "C2.2", "C3.2", "C9.2", "R1.2"],
            },
        })
        cur_bad = self.data("cur_bad.enet", {
            "parts": {"C1": {"Value": "100nF"}, "R1": {"Value": "10kΩ"}},
            "nets": {
                "VDD": ["U1.1", "C1.1"],
                "RST_N": ["U1.2", "R1.1"],
                "GND": ["U1.4", "C1.2", "R1.2"],
            },
        })
        res_bad = self.cli("check-netlist", False, netlist=cur_bad, reference_netlist=ref_net)
        mismatch_pairs = [row[1] for row in res_bad["issues"] if row[0] == "reference_passive_mismatch"]
        self.assertEqual(mismatch_pairs, [["GND", "RST_N"], ["GND", "VDD"]])
        cur_good = self.data("cur_good.enet", {
            "parts": {
                "C1": {"Value": "1uF 10V"},
                "C2": {"Value": "100nF"},
                "C3": {"Value": "10uF"},
                "R1": {"Value": "10kΩ"},
            },
            "nets": {
                "VDD": ["U1.1", "C1.1", "C2.1", "C3.1"],
                "RST_N": ["U1.2", "R1.1"],
                "GND": ["U1.4", "C1.2", "C2.2", "C3.2", "R1.2"],
            },
        })
        self.cli("check-netlist", False, netlist=cur_good, reference_netlist=ref_net)
        self.cli("check-netlist", True, netlist=cur_good, reference_netlist=ref_net, allow_reference_diff="RST_N:GND,LEGACY_IO:GND")
        # Excess duplicate passive on preserved net pair must also trigger reference_passive_mismatch
        cur_excess = self.data("cur_excess.enet", {
            "parts": {
                "C1": {"Value": "1uF"},
                "C2": {"Value": "100nF"},
                "C3": {"Value": "10uF"},
                "C4": {"Value": "0.1uF"},
                "R1": {"Value": "100k"},
            },
            "nets": {
                "VDD": ["U1.1", "C1.1", "C2.1", "C3.1", "C4.1"],
                "RST_N": ["U1.2", "R1.1"],
                "GND": ["U1.4", "C1.2", "C2.2", "C3.2", "C4.2", "R1.2"],
            },
        })
        res_ex = self.cli("check-netlist", False, netlist=cur_excess, reference_netlist=ref_net)
        self.assertEqual([r[1] for r in res_ex["issues"] if r[0]=="reference_passive_mismatch"], [["GND", "VDD"]])

    def test_pre_autoroute_and_unpoured_copper(self):
        base = {
            "copper_layers": [1, 2],
            "constraints": {"expected_stackup": [1, 2], "allowed_copper_layers": [1, 2], "min_width_mil": 6},
            "lines": [{"net": "SIG1", "layer": 1, "start": [0, 0], "end": [20, 0], "width_mil": 6}],
            "vias": [],
            "pours": [],
            "fills": [],
            "check_angles": True,
        }
        clean_path = self.data("pre_clean.json", base)
        run_ok = subprocess.run([sys.executable, "-B", str(SCRIPT), "check-copper", "--board", str(clean_path), "--pre-autoroute"],
                                capture_output=True, text=True)
        self.assertEqual((run_ok.returncode, json.loads(run_ok.stdout)["ok"]), (0, True), run_ok.stdout)
        early_pour = dict(base, pours=[{"id": "p_top", "layer": 1, "net": "GND"}])
        early_path = self.data("pre_pour.json", early_pour)
        run_blk = subprocess.run([sys.executable, "-B", str(SCRIPT), "check-copper", "--board", str(early_path), "--pre-autoroute"],
                                 capture_output=True, text=True)
        blk_json = json.loads(run_blk.stdout)
        self.assertEqual((run_blk.returncode, blk_json["ok"]), (1, False), blk_json)
        self.assertIn(["pour_before_autoroute", 1, "GND"], blk_json["constraint_issues"])
        # Post-route: unpoured shell or empty/open/degenerate fill loops blocked until valid closed polygon exists
        unpoured = self.cli("check-copper", False, board=early_path)
        self.assertIn(["unpoured_copper_region", "p_top", 1, "GND"], unpoured["constraint_issues"])
        for bad_loops in ([], [[0, 0, "L", 10, 0]], [[0, 0, "L", 10, 0, 20, 0, 0, 0]], [[0, 0, "L", 10, 0, "L", 10, 10]]):
            empty_fill = dict(early_pour, fills=[{"layer": 1, "net": "GND", "filled": True, "loops": bad_loops}])
            bad_res = self.cli("check-copper", False, board=self.data("empty_fill.json", empty_fill))
            self.assertIn(["unpoured_copper_region", "p_top", 1, "GND"], bad_res["constraint_issues"])
        closed_l = dict(early_pour, fills=[{"pour_id": "p_top", "layer": 1, "net": "GND", "filled": True,
                                            "loops": [[0, 0, "L", 10, 0, "L", 10, 10, "L", 0, 0]]}])
        self.cli("check-copper", True, board=self.data("closed_l.json", closed_l))
        # Multi-pour same layer & net: A filled, B empty -> B specifically reported; A & B both filled -> passes
        two_pours = dict(base, pours=[{"id": "A", "layer": 1, "net": "GND"}, {"id": "B", "layer": 1, "net": "GND"}])
        only_a = dict(two_pours, fills=[{"pour_id": "A", "layer": 1, "net": "GND", "filled": True, "loops": [["R", -10, 40, 50, 50, 0]]}])
        res_b = self.cli("check-copper", False, board=self.data("only_a.json", only_a))
        self.assertEqual(res_b["constraint_issues"], [["unpoured_copper_region", "B", 1, "GND"]])
        both_ab = dict(two_pours, fills=[
            {"pour_id": "A", "layer": 1, "net": "GND", "filled": True, "loops": [["R", -10, 40, 50, 50, 0]]},
            {"pour_id": "B", "layer": 1, "net": "GND", "filled": True, "loops": [[60, 0, "L", 80, 0, 80, 20, 60, 20, 60, 0]]},
        ])
        self.cli("check-copper", True, board=self.data("both_ab.json", both_ab))
        poured = dict(early_pour, fills=[{"layer": 1, "net": "GND", "filled": True, "loops": [["R", -10, 40, 50, 50, 0]]}])
        self.cli("check-copper", True, board=self.data("poured.json", poured))

    def test_bridge_values_and_pairs(self):
        nets={"AGND":["R1.1","U1.1"],"GND":["R1.2","L1.1"],"GNDA":["L1.2","C1.1"]}
        part={"Value":"={Value}"}
        data={"parts":{"R1":part},"nets":nets}
        def check(ok,pairs):
            return self.cli("check-netlist",ok,netlist=self.data("n",data),allow_bridged_pair=pairs)
        self.assertIn(["missing_resistor_value","R1"],check(False,"GND:GNDA")["issues"])
        for field in ("Manufacturer Part","LCSC Part Name"):
            part.clear()
            part.update(Value="={Value}",props={field:"0R"})
            check(False,"AGND:GND")
            check(True,"GND:AGND,GNDA:GND")

    def test_invalid_vias_and_numbers(self):
        board={"components":{"U1":{}},"vias":{},"pads":[]}
        def check():
            return self.cli("check-placement",False,current=self.data("board",board))
        self.assertIn("vias",check()["error"])
        pad=dict(x_mm=0,y_mm=0,width_mm=1,height_mm=1,smd=False,net="A")
        board.update(vias=[dict(x_mm=0,y_mm=0,net="B")],pads=[pad])
        self.assertIn("diameter_mm",check()["error"])
        board["vias"][0]["diameter_mm"]=0
        self.assertIn("diameter",check()["error"])
        board["vias"][0]["diameter_mm"]=0.3
        for net in ("A",""):
            pad["net"]=net
            self.assertEqual(check()["issues"][0][0],"netless_via_in_pad")
        path=self.root/"overflow"
        path.write_text('{"components":{"U1":{"unused":1e999}},"vias":[]}')
        self.assertEqual(self.cli("check-placement",False,current=path)["error"],"invalid finite number")

    def test_via_radius_and_rotation(self):
        via=dict(x_mm=0,y_mm=0,net="VCC",diameter_mm=0.3)
        board=dict(components={"U1":{}},vias=[via])
        def check(ok):
            return self.cli("check-placement",ok,current=self.data("board",board))
        self.assertEqual(check(False)["error"],"missing_pads_for_via_check")
        board["pads"]=[]
        self.assertEqual(check(False)["error"],"missing_pads_for_via_check")
        pad=dict(width_mm=2,height_mm=0.2,x_mm=0,y_mm=0,net="GND")
        board["pads"]=[pad]
        for angle in (30,-30):
            pad["rotation"]=angle
            via.update(x_mm=1.1*math.cos(math.radians(angle)),y_mm=1.1*math.sin(math.radians(angle)))
            self.assertEqual(check(False)["issues"][0][0],"netless_via_in_pad")
            pad["rotation"]=-angle
            check(True)
        pad.update(shape="circle",diameter_mm=1)
        via.update(x_mm=0.64,y_mm=0)
        check(False)
        via["x_mm"]=0.66
        check(True)

    def test_gerber_modes(self):
        count=verify.gerber_graphics
        self.assertEqual(count(b"%LPC*%X1Y1D03*%LPD*%X1Y1D01*M02*"),{"stroke":1})
        self.assertEqual(count(b"%SRX1Y1*%G36*X0Y0D02*X1Y0D01*X1Y1D01*X0Y0D01*G37*%SR*%M02*"),{"region":1})
        self.assertEqual(count(b"%SRX1Y1I0J0*%X2Y2D03*%SR*%M02*"),{"flash":1})
        with self.assertRaisesRegex(ValueError,"unsupported_step_repeat"):
            count(b"%SRX2Y1I1J0*%X0Y0D03*%SR*%M02*")

    def test_placement(self):
        comp=dict(x_mm=0,y_mm=0,rotation=0,side="top",footprint="QFN")
        board={"components":{"U1":comp},"vias":[],"pads":[]}
        locked=self.data("locked",board)
        self.cli("check-placement",current=locked,locked_baseline=locked)
        comp["x_mm"]=0.007
        pts=[dict(name=n,x_mm=x,y_mm=y) for n,x,y in [("P1",0,0),("P2",1,0),("P3",2,0)]]
        comp["three_point_check"]={"points":pts,"expected_sign":1}
        board["pads"]=[dict(x_mm=0,y_mm=0,width_mm=1,height_mm=1,net="GND")]
        board["vias"]=[dict(x_mm=0,y_mm=0,net="",diameter_mm=0.3)]
        for y in (0,-1):
            pts[2]["y_mm"]=y
            res=self.cli("check-placement",False,current=self.data("readback",board),locked_baseline=locked)
            self.assertEqual({i[0] for i in res["issues"]},{"component_pose_locked_violation","netless_via_in_pad","three_point_orientation"})

    def test_connector_orientation(self):
        same=[[[0,0],[2,0]],[[0,1],[2,1]]]
        crossed=[[[0,0],[2,1]],[[0,1],[2,0]]]
        angles=self.data("angles",{"candidates":[dict(angle=180,segments=crossed),dict(angle=0,segments=same)]})
        board=self.data("board",dict(components={"U1":{}},vias=[],pads=[]))
        ranks=self.cli("check-placement",current=board,ratsnest_eval=angles)["ranking"]
        self.assertEqual([(r["angle"],r["crossings"],r["manhattan_mm"]) for r in ranks],[(0,0,4),(180,1,6)])

    def test_same_net_via_exemptions(self):
        pad = dict(x_mm=0,y_mm=0,width_mm=1,height_mm=1,number="1",net="A")
        board = dict(components={"U":{}}, pads=[pad],vias=[dict(x_mm=0,y_mm=0,diameter_mm=.3,net="A")])
        for attrs,ok in (({},False),({"epad":True},True),({"epad":False,"smd":False},True)):
            pad.update(attrs)
            report = self.cli("check-placement",ok,current=self.data("board",board))
            if not ok:
                self.assertEqual(report["issues"][0][0],"via_in_smd_pad")

    def test_layer_transition(self):
        req=dict(id="A",net="A",layer=1,end_layer=2,plane_layers={"1":2,"2":1},
                 plane_net="GND",start_mm=[0,0],end_mm=[2.54,0],max_mm=3)
        lines=[dict(net="A",layer=k,start=[x,0],end=[x+50,0]) for k,x in ((1,0),(2,50))]
        fills=[dict(layer=k,net="GND",filled=True,loops=[["R",-5,5,110,10,0]]) for k in (1,2)]
        via=dict(x_mm=1.27,y_mm=0,net="A")
        first=verify.inspect([req],lines,fills,[via])[0]
        self.assertTrue(first["passed"])
        self.assertAlmostEqual(first["length_mm"],2.54)
        self.assertFalse(verify.inspect([req],lines,fills[:1],[via])[0]["passed"])
        via["layers"]=[1]
        self.assertFalse(verify.inspect([req],lines,fills,[via])[0]["passed"])

    def test_readonly_evidence(self):
        script=ROOT/"ours/scripts/export_board_evidence.js"
        mock="""const fs=require('node:fs');
        const AsyncFunction=(async()=>{}).constructor;
        const object=data=>new Proxy({}, {get:(_,k)=>()=>data[k.replace('getState_','')]});
        const api=(...objects)=>({getAll:async()=>objects});
        const c=object({PrimitiveId:'c',Designator:'U1',X:100,Y:0,Layer:1,Rotation:0,Footprint:{name:'pkg'}});
        const p=object({PrimitiveId:'p',PadNumber:'EP',X:50,Y:0,Layer:1,Rotation:0,Net:'GND',Pad:['RECT',30,30]});
        const poly=object({Layer:11,Polygon:{getSource:()=>['R',0,100,200,200,0,1]}});
        const eda={pcb_Layer:{getStackup:()=>({totalThickness:1.6,unit:'mm',layers:[
          {kind:'copper',layerId:2,zIndex:9000},{kind:'copper',layerId:16,zIndex:1003},
          {kind:'dielectric',layerId:361,zIndex:1001},{kind:'copper',layerId:15,zIndex:1001},
          {kind:'copper',layerId:1,zIndex:1000}]})},
          dmt_Pcb:{getCurrentPcbInfo:()=>({uuid:'pcb'})},pcb_Document:{getCanvasOrigin:()=>({x:3,y:4})},
          pcb_PrimitiveComponent:{...api(c),getAllPinsByPrimitiveId:()=>[p]},pcb_PrimitivePad:api(p),
          pcb_PrimitiveVia:api(object({X:50,Y:0,Net:'GND',Diameter:10,HoleDiameter:4,ViaType:0})),
          pcb_PrimitiveFill:api(object({Layer:12,FillMode:0,ComplexPolygon:{getSource:()=>[150,60,160,60,160,50,150,50]}})),
          pcb_PrimitivePolyline:api(poly),pcb_PrimitiveArc:api(),pcb_PrimitiveLine:api(),
          pcb_PrimitivePour:api(object({PrimitiveId:'pour_1',Net:'GND',Layer:2})),
          pcb_PrimitivePoured:api(object({PourPrimitiveId:'pour_1',Layer:2,
            PourFills:[{fill:true,path:{getSourceStrictComplex:()=>[[0,0,'L',10,0,10,10,0,10,0,0]]}}]}))};
        new AsyncFunction('eda',fs.readFileSync(process.argv[1],'utf8'))(eda).then(v=>console.log(JSON.stringify(v)));
        """
        board=json.loads(subprocess.check_output(["node","-e",mock,str(script)]))
        self.assertEqual(board["fills"][0]["pour_id"],"pour_1")
        self.assertEqual(board["copper_layers"],[1,15,16,2])
        self.assertEqual(board["cutouts"], [[[150,60],[160,60],[160,50],[150,50],[150,60]]])
        self.assertEqual(board["outline"],[[0,100],[200,100],[200,-100],[0,-100],[0,100]])
        self.assertEqual(board["stackup"]["total_thickness"],1.6)
        self.assertAlmostEqual(board["vias"][0]["hole_diameter_mm"],4*.0254)
        self.assertEqual(len(board["pads"]),1)
        self.assertEqual(board["components"][0]["x_mm"],2.54)
        self.assertEqual([board["components"][0][k] for k in ("x_mil","y_mil")],[100,0])
        self.assertTrue(board["pads"][0]["epad"])
        self.assertEqual(board["origin"],{"x":3,"y":4})
        self.cli("check-placement",current=self.data("export",board))
        self.cli("check-copper",board=self.data("export",board))
        slot_mock = mock.replace("150,60,160,60,160,50,150,50", "45,5,55,5,55,-5,45,-5")
        slotted = self.data("slotted", json.loads(subprocess.check_output(["node","-e",slot_mock,str(script)])))
        for command, flag in (("check-placement","--current"), ("check-copper","--board")):
            result = subprocess.run([sys.executable,str(SCRIPT),command,flag,str(slotted)],capture_output=True,text=True)
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertIn("cutout", result.stdout)

        arc = "object({Layer:1,StartX:75,StartY:0,EndX:100,EndY:25,ArcAngle:90,LineWidth:4,Net:'A',PrimitiveId:'arc'})"
        for spec,shape in (("['OVAL',60,24]","oval"),("['NGON',30,6]","ngon"),
                           ("['RECT',30,20,5]","rect"),("['ELLIPSE',30,20]","ellipse"),
                           ("['POLYGON',[0,0,'L',10,0,10,10,0,0]]","polygon")):
            source = mock.replace("['RECT',30,30]",spec).replace("pcb_PrimitiveArc:api()","pcb_PrimitiveArc:api("+arc+")")
            curved = json.loads(subprocess.check_output(["node","-e",source,str(script)]))
            self.assertEqual(curved["pads"][0]["shape"],shape)
            self.assertGreater(len(curved["lines"]),1)
            self.cli("check-placement",current=self.data("shape",curved))
            self.cli("check-copper",board=self.data("shape",curved))
        outline_mock = mock.replace("['R',0,100,200,200,0,1]",
                                    "[0,100,'L',180,100,'ARC',-90,200,80,'L',200,-100,0,-100,0,100]")
        rounded = json.loads(subprocess.check_output(["node","-e",outline_mock,str(script)]))
        self.assertGreater(len(rounded["outline"]),6)
        self.assertEqual(rounded["outline"][0],rounded["outline"][-1])
        self.cli("check-placement",current=self.data("rounded",rounded))
        # Physical copper layer order error (Bottom layerId:2 having lower zIndex than Top layerId:1) must throw
        bad_mock = mock.replace("{kind:'copper',layerId:2,zIndex:9000}", "{kind:'copper',layerId:2,zIndex:999}")
        bad_run = subprocess.run(["node","-e",bad_mock,str(script)], capture_output=True, text=True)
        self.assertNotEqual(bad_run.returncode, 0)
        self.assertIn("Invalid stackup order or copper IDs", bad_run.stderr)

    def test_quantized_endpoints_via_and_thermal_spokes(self):
        req=dict(id="A",net="A",layer=1,end_layer=2,plane_layer=3,plane_net="G",
                 start_mm=[0,0],end_mm=[2.54,0],max_mm=3)
        lines=[dict(net="A",layer=layer,start=a,end=b) for layer,a,b in
               ((1,[.03,.04],[49.97,.04]),(2,[50.03,-.04],[100.03,-.04]))]
        loops=[["R",-1,3,110,4,0],[12,0,"L",12,1],[15,0,15,1]]
        fill=dict(layer=3,net="G",filled=True,loops=loops)
        via=dict(x=50,y=0,net="A")
        def passes():
            return verify.inspect([req],lines,[fill],[via])[0]["passed"]
        self.assertTrue(passes())
        req["start_mm"]=[-.2*.0254,0]
        self.assertFalse(passes())
        req["start_mm"]=[0,0]
        loops.append(["R",10,.5,2,1,0])
        self.assertFalse(passes())

    def test_branches_and_anchors(self):
        lines=[dict(net="A",layer=1,start=[0,0],end=p) for p in ([20,0],[0,20],[-20,0])]
        board=dict(lines=lines,check_angles=True)
        def check(ok):
            return self.cli("check-copper",ok,board=self.data("angles",board))
        check(True)
        lines[-1]["end"]=[10,10]
        self.assertEqual(check(False)["angle_issues"][0][0],"acute_branch")
        lines.pop()
        check(False)
        pad=dict(net="A",layer=1,x_mm=.2,y_mm=0,width_mm=.1,height_mm=.5,rotation=90)
        board["pads"]=[pad]
        check(True)
        pad["layer"]=2
        check(False)
        board["vias"]=[dict(net="A",layers=[1],x=1,y=0,diameter_mm=.1)]
        check(True)
        board["vias"][0]["net"]="B"
        check(False)

    def test_csv_encodings_and_zip(self):
        value="位号,型号"
        for encoding in ("gb18030","utf-8-sig","utf-16"):
            path=self.root/"bom.csv"
            path.write_bytes(value.encode(encoding))
            self.assertEqual(verify.csv_text(path),value)
        path.write_bytes(b"PK\x03\x04data")
        with self.assertRaisesRegex(ValueError,"xlsx_export_not_csv"):
            verify.csv_text(path)

    def test_export_fab_assets(self):
        mock="""const fs=require('node:fs'),AsyncFunction=(async()=>{}).constructor;
        const file=a=>new Blob([Uint8Array.from(a)]);
        const calls=[],zip=[80,75,3,4,...new Array(25000).fill(128)];
        const api={getGerberFile:(...a)=>(calls.push(a),file(zip)),
          getBomFile:(...a)=>(calls.push(a),file(process.argv[2]==='bad'?zip:[255,254])),
          getPickAndPlaceFile:(...a)=>(calls.push(a),file([65,66]))};
        const eda={dmt_Pcb:{getCurrentPcbInfo:()=>({uuid:'id'})},pcb_ManufactureData:api,
                   pcb_Document:{getCanvasOrigin:()=>({x:1,y:2})}};
        new AsyncFunction('eda',fs.readFileSync(process.argv[1],'utf8'))(eda)
          .then(r=>console.log(JSON.stringify({r,calls}))).catch(e=>console.log(JSON.stringify(e.message)));
        """
        args=["node","-e",mock,str(ROOT/"ours/scripts/export_fab_assets.js")]
        output=json.loads(subprocess.check_output(args))
        self.assertEqual(output["calls"],[["gerber"],["bom","csv"],["cpl","csv","mm"]])
        import base64
        self.assertEqual(base64.b64decode(output["r"]["gerber_base64"]),b"PK\x03\x04"+bytes([128])*25000)
        self.assertEqual(output["r"]["origin"],{"x":1,"y":2})
        self.assertEqual(json.loads(subprocess.check_output(args+["bad"])),"xlsx_export_not_csv: pass fileType='csv'")

    def test_global_geometry(self):
        board=dict(check_angles=True,cutouts_mil=[[[4,1],[6,1],[6,3],[4,3]]],
                   lines=[dict(net="A",layer=1,width_mil=2,start=a,end=b)
                          for a,b in (([0,0],[10,0]),([10,0],[10,10]))],
                   vias=[dict(x=5,y=4,diameter_mm=.06,net="A")])
        report=self.cli("check-copper",False,board=self.data("copper",board))
        self.assertEqual(report["cutout_issues"],[["line",0],["via",0]])
        self.assertEqual(report["angle_issues"][0][1],90)

    def test_slot_overlap_and_board_edge(self):
        pad=dict(ref="U1",layer=1,number="1",net="A",shape="oval",width_mm=2,height_mm=1,x_mm=1.27,y_mm=1.27)
        board=dict(components={"U1":{}},pads=[pad,dict(pad,ref="C1",net="B")],
                   outline=[[0,0],[100,0],[100,100],[0,100]],cutouts_mil=[[[45,45],[55,45],[55,55],[45,55]]],
                   vias=[dict(x_mm=3,y_mm=1,diameter_mm=.4)],lines=[dict(start=[10,10],end=[101,10],width_mil=2,net="A",layer=1)])
        for cmd,key,field in (("check-placement","current","issues"),("check-copper","board","constraint_issues")):
            result=self.cli(cmd,False,**{key:self.data("geometry",board)})
            self.assertEqual({r[0] for r in result[field]},{"pad_in_cutout","pad_overlap","via_outside_outline","line_outside_outline"})
        self.assertFalse(verify.pad_overlap(pad,2.25,1.74,0))
        pad["rotation"]=90
        self.assertTrue(verify.pad_overlap(pad,1.27,2.2,0))

    def test_via_cutout_clearance_in_placement_and_copper(self):
        via = dict(x_mm=2.5, y_mm=2.5, diameter_mm=.5, net="GND")
        board = dict(components={"U1": {}},
                     pads=[dict(ref="U1", number="1", shape="circle", net="VCC",
                                x_mm=.5, y_mm=.5, diameter_mm=.2)],
                     vias=[via], lines=[], outline=[[0, 0], [200, 0], [200, 200], [0, 200]],
                     cutouts_mm=[[[2, 2], [3, 2], [3, 3], [2, 3]]], clearance_mm=.125)
        # Inside, overlapping copper, clearance violation, exact contact, then clear.
        for x_mm, ok in ((2.5, False), (3.125, False), (3.3125, False),
                         (3.375, False), (3.5, True)):
            with self.subTest(x_mm=x_mm):
                via["x_mm"] = x_mm
                path = self.data("via-slot", board)
                placed = self.cli("check-placement", ok, current=path)
                copper = self.cli("check-copper", ok, board=path)
                self.assertEqual(placed["issues"], [] if ok else [["via_in_cutout", 0]])
                self.assertEqual(copper["cutout_issues"], [] if ok else [["via", 0]])
                self.assertEqual(copper["constraint_issues"], [])

    def test_reference_rail_mapping(self):
        parts={"C1":{"Value":"1uF"}}
        ref=self.data("ref",dict(parts=parts,nets={"+3V3":["U1.1","C1.1"],"GND":["U1.2","C1.2"]}))
        current=self.data("cur",dict(parts=parts,nets={"VCC_3V3":["U1.1","C1.1"],"GND":["U1.2","C1.2"]}))
        opts=dict(netlist=current,reference_netlist=ref)
        self.assertEqual(self.cli("check-netlist",False,**opts)["unmatched_reference_pairs"],[["+3V3","GND"]])
        opts["reference_net_map"]=self.data("map",{"+3V3":"VCC_3V3"})
        self.cli("check-netlist",True,**opts)
        self.data("cur",dict(parts={},nets={"VCC_3V3":["U1.1","U2.1"],"GND":["U1.2","U2.2"]}))
        self.assertEqual(self.cli("check-netlist",False,**opts)["issues"][0][0],"reference_passive_mismatch")

    def test_outline_drill(self):
        profile = b"%FSLAX45Y45*%\n%MOMM*%\n%ADD10C,0.15*%\nD10*X0Y0D02*X100Y0D01*X100Y100D01*X0Y0D01*M02*"
        nc_header = b"M48\nMETRIC,LZ\nT01C0.30\n%\nG90\nT01\n"
        def inspect(files, **options):
            path = self.root / "outline.zip"
            with ZipFile(path, "w") as archive:
                for name, data in files.items():
                    archive.writestr(name, data)
            with ZipFile(path) as archive:
                return verify.verify_artwork(archive, dict(stackup=[], components={}, **options), [])
        expected = [["missing_outline_layer"], ["missing_drill_file"]]
        strict = {"require_outline_and_drill": True}
        self.assertEqual(inspect({}), ([], expected))
        self.assertEqual(inspect({}, **strict), (expected, []))
        invalid = [["invalid_outline_layer", "board.gko"], ["invalid_drill_file", "board.drl"]]
        self.assertEqual(inspect({"board.gko": b"", "board.drl": b""}, **strict), (invalid, []))
        self.assertEqual(inspect({"board.gko": profile}, allow_no_drill=True, **strict), ([], []))
        self.assertFalse(verify.closed_gerber_outline(profile.replace(b"X0Y0D01*", b"")))
        self.assertFalse(verify.closed_gerber_outline(profile.replace(b"X100Y100", b"X200Y0")))
        self.assertTrue(verify.closed_gerber_outline(profile.split(b"X100Y0D01*")[0] + b"G75*G03X0Y0I50J0D01*M02*"))
        for body in (b"G05\nX1Y1", b"X1Y1G85X3Y1", b"G00X0Y0\nM15\nG01X3Y0\nM16"):
            self.assertEqual(inspect({"board.gm1": profile, "board.drl": nc_header + body + b"\nM30"}, **strict), ([], []))
        for body in (b"G05", b"G00X1Y1", b"T02\nX1Y1"):
            self.assertEqual(inspect({"board.gko": profile, "board.drl": nc_header + body + b"\nM30"}, **strict), ([invalid[1]], []))

    def test_outline_intersections(self):
        header = b"%FSLAX45Y45*%%MOMM*%%ADD10C,0.15*%D10*G75*"
        square = b"G01X0Y0D02*X100Y0D01*X100Y100D01*X0Y100D01*X0Y0D01*"
        def circle(x, y, radius):
            return f"X{x+radius}Y{y}D02*G03X{x+radius}Y{y}I{-radius}J0D01*".encode()
        cases = {
            "asymmetric bow tie": (False, b"G01X0Y0D02*X80Y90D01*X0Y90D01*X120Y0D01*X0Y0D01*"),
            "adjacent line reversal": (False, b"G01X0Y0D02*X100Y0D01*X30Y0D01*X100Y90D01*X0Y0D01*"),
            "corner touches unrelated edge": (False, b"G01X0Y0D02*X100Y0D01*X100Y100D01*X30Y0D01*X0Y100D01*X0Y0D01*"),
            "arc crosses profile": (False, square + circle(90, 50, 20)),
            "arc tangent to profile": (False, square + circle(80, 50, 20)),
            "circle crossings": (False, circle(0, 0, 40) + circle(65, 0, 40)),
            "overlap on same circle": (False, circle(0, 0, 40) + b"X0Y40D02*G03X0Y-40I0J-40D01*G01X0Y40D01*"),
            "disjoint nested cutout": (True, square + circle(50, 50, 20)),
            "opposite semicircles": (True, b"X0Y0D02*G03X100Y0I50J0D01*X0Y0I-50J0D01*"),
            "straight diameter closes arc": (True, b"X0Y0D02*G03X100Y0I50J0D01*G01X0Y0D01*"),
        }
        for label, (expected, draws) in cases.items():
            with self.subTest(label=label):
                self.assertEqual(verify.closed_gerber_outline(header + draws + b"M02*"), expected)

    def test_external_ledger_inside_project(self):
        project=self.root/"board.eprj3"
        project.mkdir()
        ledger=project/"ledger.json"
        ledger.write_text('{"entries":[]}')
        res=self.cli("check-approval",False,project=project,stage=3,input_file=ledger,approvals=ledger)
        self.assertIn("inside project",res["error"])

        file_project=self.data("single.eprj2",{})
        sibling=file_project.with_name("approvals.json")
        sibling.write_bytes(ledger.read_bytes())
        res=self.cli("check-approval",False,project=file_project,stage=3,input_file=file_project,approvals=sibling)
        self.assertIn("inside project",res["error"])

    def test_placement_constraints(self):
        constraints=dict(expected_stackup=[1,2],expected_copper_layers=2,allowed_sides=["top"])
        board=dict(components={"U":{"side":"top"},"D":{"dnp":True}},vias=[],constraints=constraints)
        def check(ok):
            return self.cli("check-placement",ok,current=self.data("board",board))
        self.assertIn("copper_layers",check(False)["error"])
        board["copper_layers"]=[1,2]
        check(True)
        board["copper_layers"].reverse()
        del board["components"]["U"]["side"]
        self.assertEqual({row[0] for row in check(False)["issues"]},{"stackup_mismatch","disallowed_component_side"})

    def test_copper_constraints(self):
        constraints=dict(expected_stackup=[1,2],expected_copper_layers=2,allowed_copper_layers=[1],
                         min_width_mil=5,min_via_diameter_mm=.4,min_via_hole_mm=.2)
        line=dict(net="A",layer=1,start=[0,0],end=[100,0],width_mil=5)
        via=dict(net="A",x=50,y=0,diameter_mm=.4,hole_diameter_mm=.2)
        board=dict(constraints=constraints,lines=[line],vias=[via],copper_layers=[1,2])
        def check(ok):
            return self.cli("check-copper",ok,board=self.data("board",board))
        check(True)
        board.update(copper_layers=[2,1])
        line.update(layer=2,width_mil=4)
        via.update(diameter_mm=.3,hole_diameter_mm=.1)
        self.assertEqual({i[0] for i in check(False)["constraint_issues"]},
                         {"stackup_mismatch","disallowed_copper_layer","trace_width_below_min",
                          "via_diameter_below_min","via_hole_below_min"})
        for hole in (None,0,.3):
            via["hole_diameter_mm"]=hole
            self.assertIn("error",check(False))
        del via["hole_diameter_mm"]
        self.assertIn("error",check(False))
        board.update(constraints={},vias=[],requests=[dict(id="A",net="A",layer=2,plane_net="G",plane_layer=1,
                     start_mm=[0,0],end_mm=[2.54,0],max_mm=4,allowed_layers=[1])],
                     fills=[dict(net="G",layer=1,filled=True,loops=[["R",-10,10,120,20,0]])])
        result=check(False)
        self.assertEqual(result["paths"][0]["disallowed_layers"],[2])
        self.assertFalse(result["paths"][0]["passed"])
        self.assertEqual(result["constraint_issues"][0][0],"disallowed_copper_layer")

    def test_split_reference_waiver(self):
        req=dict(id="A",net="A",layer=1,plane_net="G",plane_layer=2,
                 start_mm=[0,0],end_mm=[2.54,0],max_mm=3)
        line=dict(net="A",layer=1,start=[0,0],end=[100,0])
        fill=dict(net="G",layer=2,filled=True,loops=[["R",-5,5,110,10,0],["R",40,2,10,4,0]])
        board=dict(requests=[req],lines=[line],fills=[fill])
        def check(ok):
            return self.cli("check-copper",ok,board=self.data("split",board))
        self.assertEqual(check(False)["warnings"],[])
        for invalid in (1,0,"true",None):
            req["allow_split_reference"]=invalid
            self.assertIn("allow_split_reference",check(False)["error"])
        req["allow_split_reference"]=True
        self.assertEqual(check(False)["error"],"split_reason required")
        req["split_reason"]="  "
        self.assertEqual(check(False)["error"],"split_reason required")
        req["split_reason"]="  reviewed return path  "
        waived=check(True)
        self.assertIs(waived["paths"][0]["reference_continuous"],False)
        self.assertIs(waived["paths"][0]["split_reference_waived"],True)
        self.assertAlmostEqual(waived["paths"][0]["length_mm"],2.54)
        self.assertEqual(waived["warnings"],[["split_reference_waived","A","reviewed return path"]])
        req["max_mm"]=2
        self.assertEqual(check(False)["warnings"],waived["warnings"])
        req["max_mm"]=3
        fill["loops"].pop()
        self.assertEqual(check(True)["warnings"],[])
        line["end"]=[40,0]
        board["lines"].append(dict(line,start=[50,0],end=[100,0]))
        broken=check(False)
        self.assertEqual(broken["paths"][0]["reason"],"open_trace_path")
        self.assertEqual(broken["warnings"],[])

    def test_copper(self):
        req=dict(id="CLK",net="CLK",layer=1,plane_net="GND",plane_layer=2,
                 start_mm=[0,0],end_mm=[2.54,0],max_mm=4)
        pts=[[0,0],[0,20],[100,20],[100,0]]
        lines=[dict(net="CLK",layer=1,start=x,end=y) for x,y in zip(pts,pts[1:])]
        fill=dict(layer=2,net="GND",filled=True,loops=[["R",-10,30,120,40,0]])
        board=dict(requests=[req],lines=lines,fills=[fill])
        def check(ok):
            return self.cli("check-copper",ok,board=self.data("copper",board))["paths"][0]
        self.assertAlmostEqual(check(True)["length_mm"],3.556)
        req["max_mm"]=3
        check(False)
        req["max_mm"]=4
        fill["loops"].append(["R",50,25,4,15,0])
        self.assertFalse(check(False)["reference_continuous"])

    def test_rect_top_left_and_pad_outline(self):
        # JLC EDA ["R", x, y, w, h, rot, isCCW, round] has (x, y) as top-left -> [y-h, y]
        for rect in (["R",0,0,200,100],["R",0,0,200,100,0],["R",0,0,200,100,0,1],["R",0,0,200,100,0,1,0]):
            self.assertEqual(verify.ring(rect),[(0,0),(200,0),(200,-100),(0,-100)])
        for bad in (["R",0,0,200,100,45,0,0],["R",0,0,200,100,0,0,10]):
            with self.assertRaises(ValueError):
                verify.ring(bad)
        # Flipped negative-Y outline ["R", 0, 0, 200, 100] -> y in [-100, 0] mil; pad at +50 mil must fail
        neg_outline = [[0,0],[200,0],[200,-100],[0,-100],[0,0]]
        pad_pos = dict(ref="U1",number="1",x_mm=50*0.0254,y_mm=50*0.0254,width_mm=0.5,height_mm=0.5,net="SIG")
        res = self.cli("check-placement",False,current=self.data("off_outline",
                       {"components":{"U1":{}},"outline":neg_outline,"pads":[pad_pos],"vias":[]}))
        self.assertEqual(res["issues"],[["pad_outside_outline","U1","1"]])
        # Castellated stamp-hole pad centered right on board edge y=0 passes
        castellated = dict(pad_pos,y_mm=0)
        self.cli("check-placement",True,current=self.data("edge_outline",
                 {"components":{"U1":{}},"outline":neg_outline,"pads":[castellated],"vias":[]}))
        # Wide horizontal pad (2.0 x 0.2 mm, rot=0) at y=+0.60 mm (nearest edge +0.50 mm outside y<=0) must fail
        wide_off = dict(ref="U1",number="2",x_mm=2.54,y_mm=0.60,width_mm=2.0,height_mm=0.2,rotation=0,net="SIG")
        res_wide = self.cli("check-placement",False,current=self.data("wide_off",
                            {"components":{"U1":{}},"outline":neg_outline,"pads":[wide_off],"vias":[]}))
        self.assertEqual(res_wide["issues"],[["pad_outside_outline","U1","2"]])
        # Rotating that same 2.0 x 0.2 mm pad by 90 deg makes it span y=[-0.40, +1.60] mm across y=0 -> passes
        wide_rot = dict(wide_off,rotation=90)
        self.cli("check-placement",True,current=self.data("wide_rot",
                 {"components":{"U1":{}},"outline":neg_outline,"pads":[wide_rot],"vias":[]}))

    def test_autorouter_case_and_width_quantization(self):
        constraints = dict(expected_stackup=[1,2],allowed_copper_layers=[1,2],
                           min_width_mil=6,min_via_diameter_mm=0.4,min_via_hole_mm=0.2)
        pads = [
            dict(ref="U1",number="1",layer=1,x_mm=0,y_mm=0,width_mm=0.5,height_mm=0.5,net="nRESET"),
            dict(ref="U2",number="2",layer=2,x_mm=2.54,y_mm=0,width_mm=0.5,height_mm=0.5,net="nRESET"),
        ]
        # Autorouter writes UPPERCASE net name and 5.979985 mil quantized trace width
        lines = [
            dict(net="NRESET",layer=1,start=[0,0],end=[50,0],width_mil=5.979985),
            dict(net="NRESET",layer=2,start=[50,0],end=[100,0],width_mil=5.979985),
        ]
        vias = [dict(net="NRESET",x_mm=1.27,y_mm=0,diameter_mm=0.398,hole_diameter_mm=0.198)]
        pours = [dict(id="p1",layer=2,net="gnd"), dict(id="p2",layer=1,net="gnd")]
        fills = [
            dict(layer=2,net="GND",filled=True,loops=[["R",-10,10,120,20,0]]),
            dict(layer=1,net="GND",filled=True,loops=[["R",-10,10,120,20,0]]),
        ]
        req = dict(id="RST",net="nRESET",layer=1,end_layer=2,plane_layers={"1":2,"2":1},
                   plane_net="gnd",start_mm=[0,0],end_mm=[2.54,0],max_mm=3,allowed_layers=[1,2])
        board = dict(copper_layers=[1,2],constraints=constraints,pads=pads,lines=lines,
                     vias=vias,pours=pours,fills=fills,requests=[req],check_angles=True)
        ok_res = self.cli("check-copper",True,board=self.data("autoroute_ok",board))
        self.assertTrue(ok_res["paths"][0]["passed"])
        # Same-net through-hole pad with mixed-case vs uppercase via passes check-placement
        tht_pad = dict(ref="J1",number="1",layer=12,smd=False,x_mm=1.27,y_mm=0,width_mm=0.8,height_mm=0.8,net="nRESET")
        self.cli("check-placement",True,current=self.data("case_place",
                 {"copper_layers":[1,2],"components":{"J1":{}},"pads":[tht_pad],"vias":vias}))
        # Width / via dimensions genuinely below tolerance still fail
        lines[0]["width_mil"] = 5.94
        vias[0]["diameter_mm"] = 0.395
        vias[0]["hole_diameter_mm"] = 0.195
        bad_res = self.cli("check-copper",False,board=self.data("autoroute_bad",board))
        self.assertEqual({i[0] for i in bad_res["constraint_issues"]},
                         {"trace_width_below_min","via_diameter_below_min","via_hole_below_min"})

    def test_structured_repair_targets(self):
        locks = {"api":"a"*40}
        base = dict(approver="user",workflow="7step-v2",stage="6",kind="repair",project=str(self.root),
                    input="project-sha256:"+"b"*64,at="2026-12-07T10:00:00Z",official=locks)
        for quote,targets in (("确认局部返修 [U2]：把 U2 调整到板框中心",["u2"]),
                              ("1. (Recommended) 确认局部返修 [U1、U2]: 调整位置",["u2","u1"])):
            verify.validate_entry(dict(base,quote=quote,targets=targets),locks)
        for text,targets in (("把 U2 调整到板框中心",["U2"]),("确认局部返修 [U2]：调整位置",["U2","outline"]),
                             ("确认局部返修 [U2,outline]：调整位置",["U2"]),("确认局部返修 [U2,u2]：调整位置",["U2"]),
                             ("确认局部返修 [U2]：调整位置",["U2","u2"]),("确认局部返修 [U2,]：调整位置",["U2"])):
            with self.assertRaises(ValueError):
                verify.validate_entry(dict(base,quote=text,targets=targets),locks)
        for action in ("暂缓","确认收到","调整？","可以开始：布线","增加[R1]","修"):
            with self.assertRaises(ValueError):
                verify.validate_entry(dict(base,quote="确认局部返修 [U2]："+action,targets=["U2"]),locks)

    def test_explicit_approver_and_repair_scope_cli(self):
        project = self.data("board.eprj2", {})
        start = dict(workflow="7step-v2", approver="user", project=str(project),
                     official=verify.parse_lock((ROOT/"ours/official.lock").read_bytes()),
                     input="project-sha256:"+hashlib.sha256(project.read_bytes()).hexdigest(),
                     at="2026-01-01T00:00:00Z")
        for stage in ("9", "6"):
            start.update(stage=stage, quote=verify.STEPS[stage][1])
            args = dict(project=project, stage=stage, input_file=project,
                        approvals=self.data("ledger", {"entries":[start]}))
            self.cli("check-approval", **args)
            self.data("ledger", {"entries":[{k:v for k,v in start.items() if k!="approver"}]})
            self.cli("check-approval", False, **args)
        for targets, action, ok in (
                (["U1"], "调整 U2 位置", False), (["U1","outline"], "移动 U1", True),
                (["U1"], "不要修改 U1", False), (["U1"], "暂缓", False),
                (["U1"], "补布 u1.2 未通网络", True), (["U1.1"], "连接 U1.2", False),
                (["U1.1"], "修复 U1.1 未连焊盘", True), (["TP1"], "检查未灌区域", True),
                (["TP1"], "尚未批准", False), (["U1"],"调整 ＲＮ１",False), (["U1"],"别移动 U1",False),
                (["U1"],"修改板框",False), (["pour"],"重做铺铜",True), (["U1"],"铺铜",False), (["U1"],"将板框扩大",False)):
            with self.subTest(action=action):
                quote = "确认局部返修 ["+", ".join(targets)+"]："+action
                repair = dict(start, kind="repair", targets=targets, quote=quote, at="2026-01-01T01:00:00Z")
                self.data("ledger", {"entries":[start, repair]})
                self.cli("check-approval", ok, repair_quote=quote, **args)

    def test_delegation_file(self):
        from datetime import datetime,timedelta,timezone
        work=self.root/"work"
        work.mkdir()
        project=work/"board.eprj2"
        project.write_bytes(b"board")
        now=datetime.now(timezone.utc)
        actor="delegate:review-1"
        row=dict(workflow="7step-v2",stage="6",project=str(project),approver=actor,at=now.isoformat(),
                 input="project-sha256:"+hashlib.sha256(b"board").hexdigest(),quote="可以开始：板框机械",
                 official=verify.parse_lock((ROOT/"ours/official.lock").read_bytes()))
        grant=dict(workflow="7step-v2",project=str(project),delegate=actor,allowed_stages=["6"],
                   issued_at=(now-timedelta(hours=1)).isoformat(),expires_at=(now+timedelta(hours=1)).isoformat(),
                   max_entries=1,quote="授权监管线程批准本阶段")
        ledger=self.data("ledger",{"entries":[row]})
        def check(ok,**opts):
            return self.cli("check-approval",ok,project=project,stage=row["stage"],input_file=project,approvals=ledger,**opts)
        def delegated(ok,**changes):
            return check(ok,delegation_file=self.data("grant",dict(grant,**changes)))
        self.assertEqual(delegated(True)["approver"],actor)
        check(False)
        check(False,delegation_file=ledger)
        delegated(False,expires_at=(now+timedelta(days=2)).isoformat())
        delegated(False,expires_at=(now-timedelta(minutes=1)).isoformat())
        delegated(False,allowed_stages=["6","8"])
        delegated(False,allowed_stages=["6","9"])
        old = dict(row,at=(now-timedelta(days=2)).isoformat())
        self.data("ledger",{"entries":[old,row]})
        delegated(True)
        expired=self.data("archived",dict(grant,issued_at=(now-timedelta(days=2,hours=1)).isoformat(),
                                         expires_at=(now-timedelta(days=1,hours=23)).isoformat()))
        quote="确认局部返修 [U1]：移动 U1"
        project.write_bytes(b"updated board")
        repair=dict(row,approver="user",kind="repair",targets=["U1"],quote=quote,
                    input="project-sha256:"+hashlib.sha256(project.read_bytes()).hexdigest())
        self.data("ledger",{"entries":[old,repair]})
        check(False,repair_quote=quote)
        self.assertEqual(check(True,repair_quote=quote,historical_delegation_file=expired)["approver"],"user")
        check(False,historical_delegation_file=expired)
        project.write_bytes(b"board")
        self.data("ledger",{"entries":[old]})
        check(False,delegation_file=expired)
        self.data("ledger",{"entries":[row,row]})
        delegated(False)
        row.update(stage="9",quote="可以开始：投板资料")
        self.data("ledger",{"entries":[row]})
        delegated(False)

    def test_custom_cpl_and_trailing_comma(self):
        cpl='位号,Custom,Layer,Rotation,Mid X,Mid Y\nwrong,"J1,",top,0,0,0\nwrong,U1,top,0,0,0\n'
        result=verify.placement_export(cpl,{"J1"},{"ref":"Custom"})
        self.assertNotIn("J1",result)
        self.assertIn("U1",result)

    def test_fab(self):
        spec={"stackup":[1,2],"components":{"J1":{"bom_exclude":True},
              "U1":dict(x_mm=0,y_mm=0,side="top",asymmetric=True,pin1_rotation=90,
                        smd_pads={"top":1},mpn="ABC",lcsc="C1")}}
        artwork={".gko":"%MOMM*%%ADD10C,0.15*%D10*X0Y0D02*X50Y0D01*X50Y50D01*X0Y0D01*", ".drl":"M48\nMETRIC\nT01C0.3\n%\nT01\nX1Y1\nM30", ".gtl":"X1Y1D03*",".gbl":"X1Y1D03*",".gtp":"%MOMM*%%ADD10C,0.1*%D10*X20000Y20000D03*"}
        bom=self.root/"bom.csv"
        bom.write_text("位号\t制造商料号\t供应商料号\nU1,\tABC\tC1\n",encoding="utf-16-le")
        cpl=self.root/"cpl.csv"
        good="位号,层,角度,中心X,中心Y\nU1,顶层,90,0.009,0\n"
        cpl.write_text(good,encoding="utf8")
        def check(ok,**extra):
            archive=self.root/"gerber.zip"
            with ZipFile(archive,"w") as z:
                for ext,graphics in artwork.items():
                    z.writestr("board"+ext,graphics if ext==".drl" else "%FSLAX25Y25*%\n"+graphics+"\nM02*")
            return self.cli("check-fab",ok,gerber=archive,bom=bom,cpl=cpl,spec=self.data("spec",spec),**extra)
        report=self.root/"verification.json"
        single = artwork[".gtp"]
        second = "X40000Y40000D03*"
        first = "X20000Y20000D03*"
        spec["components"]["U1"]["smd_pads"]["top"] = 2
        for tail, count in (("", 2), ("%LPC*%"+first, 1), ("%LPC*%"+first+second, 0),
                            ("%LPC*%"+first+second+"%LPD*%"+first+second, 2)):
            with self.subTest(paste=tail):
                artwork[".gtp"] = single + second + tail
                result = check(count == 2)
                if count < 2:
                    self.assertIn(["missing_paste_aperture", "top", {"expected":2, "observed":count}],
                                  result["issues"])
        for unsupported in ("%LPC*%X21000Y20000D03*", "%LR45*%", "%LPC*%X30000Y20000D01*"):
            artwork[".gtp"] = single + second + unsupported
            self.assertEqual(check(False)["issues"][0][:2], ["paste_geometry_indeterminate", "top"])
        artwork[".gtp"] = single
        spec["components"]["U1"]["smd_pads"]["top"] = 1
        check(True,out_report=report)
        self.assertTrue(json.loads(report.read_bytes())["ok"])
        spec["components"]["U1"].pop("lcsc")
        self.assertIn(["bom","U1","lcsc"],check(False)["issues"])
        spec["components"]["U1"]["no_lcsc_reason"]=" "
        self.assertEqual(check(False)["error"],"no_lcsc_reason required")
        spec["components"]["U1"]["no_lcsc_reason"]="custom engineering library part"
        self.assertIn(["bom","U1","lcsc"],check(False)["issues"])
        bom.write_text("位号\t制造商料号\t供应商料号\nU1,\tABC\t\n",encoding="utf-16-le")
        check(True)
        spec["components"]["U1"].pop("no_lcsc_reason")
        spec["components"]["U1"]["lcsc"]="C1"
        bom.write_text("位号\t制造商料号\t供应商料号\nU1,\tABC\tC1\n",encoding="utf-16-le")
        artwork[".gtp"]+="X40000Y40000D03*"
        self.assertEqual(check(True)["warnings"],[["paste_aperture_excess","top",{"observed":2,"expected":1}]])
        artwork[".gtp"]="%MOMM*%%ADD10C,0.1*%D10*X20000Y20000D03*"
        artwork[".gbl"]=""
        self.assertIn("empty_copper_layer",check(False)["error"])
        check(False,allow_empty_copper=2)
        check(True,allow_empty_copper=2,empty_reason="intentional")
        artwork[".gbl"]="X1Y1D03*"
        artwork[".gtp"]=""
        self.assertEqual(check(False)["issues"][0][0],"missing_paste_aperture")
        artwork[".gtp"]="%MOMM*%%ADD10C,0.1*%D10*X20000Y20000D03*"
        cpl.write_text(good+"J1,顶层,0,0,0\n",encoding="utf8")
        self.assertIn(["cpl","J1","assembly_or_dnp"],check(False)["issues"])
        check(True,out_clean_cpl=self.root/"cpl.clean.csv")
        self.assertIn("J1",cpl.read_text(encoding="utf8"))
        cpl.write_text(good.replace("90","270"),encoding="utf8")
        bad=self.root/"failed.clean.csv"
        self.assertIn(["cpl","U1","pin1_rotation"],check(False,out_clean_cpl=bad)["issues"])
        self.assertFalse(bad.exists())
        project=self.root/"project"
        project.mkdir()
        (project/"project.eprj3").touch()
        check(False,out_report=project/"report.json")
        self.assertFalse((project/"report.json").exists())

    def test_pdf(self):
        from pypdf import PdfWriter
        writer=PdfWriter()
        writer.add_blank_page(width=100,height=100)
        pdf=self.root/"input.pdf"
        writer.write(pdf)
        out=self.root/"slices"
        result=self.cli("slice-pdf",pdf=pdf,out_dir=out,vendor="A",mpn="B",package="C",pages="1")
        self.assertEqual(result["pages"],[1])
        self.assertEqual({p.name for p in out.iterdir()},{"slices.pdf","slices_manifest.json","layout_rules.json","pin_truth.json"})

    def _stage4_subskill_evidence(self):
        locks = verify.parse_lock((ROOT / "ours/official.lock").read_bytes())
        skill_md = (OFFICIAL / "easyeda-enhanced-schematic-skill/SKILL.md").resolve()
        meta, _ = verify.parse_skill_frontmatter(skill_md.read_bytes())
        return {
            "path": str(skill_md),
            "version": meta["version"],
            "sha256": hashlib.sha256(skill_md.read_bytes()).hexdigest(),
            "commit": locks["easyeda-enhanced-schematic-skill"],
            "execution": {
                "channel": "cli-invoke",
                "fanout_offset_units": 10,
                "power_symbol": "NetFlag:Power",
                "ground_symbol": "NetFlag:Ground",
                "signal_symbol": "NetLabel:same-page;NetPort:cross-page",
            },
        }

    def test_stage4_and_stage5_subskill_gate(self):
        project = self.data("hub.eprj2", {"sheet": "P1"})
        freeze = self.data("freeze.json", {"U1": {"nets": {"1": "DM4"}}})
        digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
        locks = verify.parse_lock((ROOT / "ours/official.lock").read_bytes())
        partial_official = {k: locks[k] for k in ("easyeda-api-skill", "easyeda-cli-skill", "easyeda-client-cli")}
        inputs = f"project-sha256:{digest(project)};sha256:{digest(freeze)}"
        sub_ev = self._stage4_subskill_evidence()

        # Exact multiport controller regression: stage 4 entry without easyeda-enhanced-schematic-skill in official.
        skipped_official = dict(
            stage="4", workflow="7step-v2", approver="user", at="2026-12-15T12:43:23+08:00",
            project=str(project), official=partial_official, input=inputs,
            quote="确认库冻结清单，可以开始：原理图绘制",
        )
        res = self.cli("check-approval", False, stage="4", project=project, input_file=freeze,
                       approvals=self.data("ledger_skip.json", {"entries": [skipped_official]}))
        self.assertIn("stage_4_missing_official_subskill: easyeda-enhanced-schematic-skill", res["error"])

        # Locked in official, but SKILL.md was not loaded / no subskill execution evidence recorded.
        with_lock_only = dict(skipped_official, official=dict(
            partial_official, **{"easyeda-enhanced-schematic-skill": locks["easyeda-enhanced-schematic-skill"]}
        ))
        res = self.cli("check-approval", False, stage="4", project=project, input_file=freeze,
                       approvals=self.data("ledger_no_ev.json", {"entries": [with_lock_only]}))
        self.assertIn("stage_4_subskill_evidence_required", res["error"])

        # Missing official sub-skill directory on disk blocks writing immediately.
        empty_official = self.root / "empty_official"
        empty_official.mkdir()
        res = self.cli("check-approval", False, stage="4", project=project, input_file=freeze,
                       official_dir=empty_official,
                       approvals=self.data("ledger_no_dir.json", {"entries": [with_lock_only]}))
        self.assertIn("missing_locked_subskill_dir", res["error"])

        # Wrong version, wrong path, wrong sha256, or wrong fanout offset (e.g. 85) are all blocked.
        for field, bad_val, expected_err in (
            ("version", "0.9.0", "stage_4_subskill_version_mismatch"),
            ("path", str(self.root / "wrong_SKILL.md"), "stage_4_subskill_path_mismatch"),
            ("sha256", "0" * 64, "stage_4_subskill_sha256_mismatch"),
        ):
            tampered = dict(sub_ev, **{field: bad_val})
            row = dict(with_lock_only, subskills={"easyeda-enhanced-schematic-skill": tampered})
            res = self.cli("check-approval", False, stage="4", project=project, input_file=freeze,
                           approvals=self.data(f"ledger_{field}.json", {"entries": [row]}))
            self.assertIn(expected_err, res["error"])

        bad_exec = dict(sub_ev, execution=dict(sub_ev["execution"], fanout_offset_units=85))
        row_bad_exec = dict(with_lock_only, subskills={"easyeda-enhanced-schematic-skill": bad_exec})
        res = self.cli("check-approval", False, stage="4", project=project, input_file=freeze,
                       approvals=self.data("ledger_bad_offset.json", {"entries": [row_bad_exec]}))
        self.assertIn("stage_4_subskill_offset_must_be_10", res["error"])

        # Valid Stage 4 approval with inline subskills record and external --subskill-evidence.
        good_row = dict(with_lock_only, subskills={"easyeda-enhanced-schematic-skill": sub_ev})
        ev_file = self.data("subskill_ev.json", {"easyeda-enhanced-schematic-skill": sub_ev})
        ok_res = self.cli("check-approval", True, stage="4", project=project, input_file=freeze,
                          subskill_evidence=ev_file,
                          approvals=self.data("ledger_ok4.json", {"entries": [good_row]}))
        self.assertEqual(ok_res["verified_subskills"]["easyeda-enhanced-schematic-skill"]["version"], "1.2.0")
        self.assertEqual(ok_res["verified_inputs"]["subskill-evidence"]["sha256"], digest(ev_file))

        # Stage 5 requires easyeda-schematic-review-skill in official.
        stage5_bad = dict(skipped_official, stage="5", quote="确认第 4 步自检通过，可以开始：原理图审查")
        res5_bad = self.cli("check-approval", False, stage="5", project=project, input_file=freeze,
                            approvals=self.data("ledger_bad5.json", {"entries": [stage5_bad]}))
        self.assertIn("stage_5_missing_official_subskill: easyeda-schematic-review-skill", res5_bad["error"])
        stage5_ok = dict(stage5_bad, official=dict(
            partial_official, **{"easyeda-schematic-review-skill": locks["easyeda-schematic-review-skill"]}
        ))
        res5_ok = self.cli("check-approval", True, stage="5", project=project, input_file=freeze,
                           approvals=self.data("ledger_ok5.json", {"entries": [stage5_ok]}))
        self.assertEqual(res5_ok["verified_subskills"]["easyeda-schematic-review-skill"]["skill"],
                         "easyeda-schematic-review-skill")

    def _build_multiport_controller_fixture(self, *, stub_u1_left=10, stub_u1_right=10, stub_usba=10, bare_labels=False):
        components = []
        net_symbols = []
        wires = []
        pin_nets = {}
        expected_freeze = {}
        sym_seq = 0
        wire_seq = 0

        def add_wire(pts, net=""):
            nonlocal wire_seq
            wire_seq += 1
            wires.append({"id": f"w{wire_seq}", "net": net, "line": [pts]})

        def add_sym(kind, sub_type, net, x, y, rot):
            nonlocal sym_seq
            sym_seq += 1
            net_symbols.append({
                "id": f"s{sym_seq}", "kind": kind, "sub_type": sub_type,
                "net": net, "x": x, "y": y, "rotation": rot,
            })

        def fanout(px, py, rot, net, length=10):
            dx, dy = verify.SCH_FANOUT_VECTORS[rot]
            tx, ty = px + dx * length, py + dy * length
            add_wire([px, py, tx, ty], net)
            if bare_labels:
                return
            if net == "GND":
                srot = 0 if rot == 270 else (90 if rot == 0 else (270 if rot == 180 else rot))
                add_sym("netflag", "Ground", net, tx, ty, srot)
            elif net in ("5V", "VDD33", "VDD18"):
                srot = 0 if rot == 90 else (270 if rot == 0 else (90 if rot == 180 else rot))
                add_sym("netflag", "Power", net, tx, ty, srot)
            else:
                add_sym("netlabel", "Label", net, tx, ty, rot)

        def record_comp(ref, x, y, pins, pin_net_map):
            components.append({"ref": ref, "x": x, "y": y, "rotation": 0, "pins": pins})
            expected_freeze[ref] = {"nets": {}}
            for p in pins:
                num = p["number"]
                n = "" if p.get("no_connect") else pin_net_map[num]
                pin_nets[(ref, num)] = n
                expected_freeze[ref]["nets"][num] = "NC" if p.get("no_connect") else n

        # U1: 16-pin controller (16 pins, left 1..8 at x=550, right 9..16 at x=670)
        u1_nets = ["DM4", "DP4", "DM3", "DP3", "DM2", "DP2", "DM1", "DP1",
                   "UP_DM", "UP_DP", "5V", "GND", "VDD33", "VDD18", "XOUT", "XIN"]
        u1_pins, u1_map = [], {}
        for idx, net in enumerate(u1_nets, 1):
            px = 550 if idx <= 8 else 670
            py = (805 - 10 * (idx - 1)) if idx <= 8 else (735 + 10 * (idx - 9))
            rot = 180 if idx <= 8 else 0
            u1_pins.append({"number": str(idx), "name": net, "x": px, "y": py, "rotation": rot, "no_connect": False})
            u1_map[str(idx)] = net
            fanout(px, py, rot, net, stub_u1_left if idx <= 8 else stub_u1_right)
        record_comp("U1", 610, 770, u1_pins, u1_map)

        # J1: USB-C with NC pins (A8/B8), direct local pull-down wire A5->R1.1 (CC1, 305 units),
        # standard 10-unit fanouts on left pins, and local multi-pin shell ground bus on pins 1..4.
        j1_left = [
            ("A1B12", 825, "GND", False), ("A4B9", 815, "5V", False), ("B8", 805, "", True),
            ("A5", 795, "CC1", False), ("B7", 785, "UP_DM", False), ("A6", 775, "UP_DP", False),
            ("A7", 765, "UP_DM", False), ("B6", 755, "UP_DP", False), ("A8", 745, "", True),
            ("B5", 735, "CC2", False), ("B4A9", 725, "5V", False), ("B1A12", 715, "GND", False),
        ]
        j1_pins, j1_map = [], {}
        for num, py, net, nc in j1_left:
            j1_pins.append({"number": num, "name": num, "x": 205, "y": py, "rotation": 180, "no_connect": nc})
            if not nc:
                j1_map[num] = net
                if num != "A5":
                    fanout(205, py, 180, net, 95 if bare_labels else 10)
        for idx, py in enumerate([715, 725, 735, 745], 1):
            j1_pins.append({"number": str(idx), "name": "EH", "x": 275, "y": py, "rotation": 0, "no_connect": False})
            j1_map[str(idx)] = "GND"
        add_wire([275, 745, 330, 745, 330, 680], "GND")
        for py in (735, 725, 715):
            add_wire([275, py, 330, py], "GND")
        add_sym("netflag", "Ground", "GND", 330, 680, 0)
        record_comp("J1", 240, 770, j1_pins, j1_map)

        # R1 (local direct wire from J1.A5 on CC1, length = 65 + 240 = 305 units > 10) & R2 (standard fanout on CC2)
        add_wire([205, 795, 140, 795, 140, 555], "CC1")
        fanout(140, 515, 270, "GND", 10)
        record_comp("R1", 140, 535, [
            {"number": "1", "name": "1", "x": 140, "y": 555, "rotation": 90, "no_connect": False},
            {"number": "2", "name": "2", "x": 140, "y": 515, "rotation": 270, "no_connect": False},
        ], {"1": "CC1", "2": "GND"})

        fanout(290, 555, 90, "CC2", 10)
        fanout(290, 515, 270, "GND", 10)
        record_comp("R2", 290, 535, [
            {"number": "1", "name": "1", "x": 290, "y": 555, "rotation": 90, "no_connect": False},
            {"number": "2", "name": "2", "x": 290, "y": 515, "rotation": 270, "no_connect": False},
        ], {"1": "CC2", "2": "GND"})

        # Y1 crystal + C5/C6 load caps: direct local entity solid wires (130+ units > 10) + NetPort branches
        add_wire([590, 520, 475, 520, 475, 505], "XIN")
        if bare_labels:
            add_wire([475, 520, 410, 520], "XIN")
        else:
            add_wire([475, 520, 465, 520], "XIN")
            add_sym("netlabel", "Label", "XIN", 465, 520, 180)
        add_wire([650, 540, 765, 540, 765, 505], "XOUT")
        if bare_labels:
            add_wire([765, 540, 830, 540], "XOUT")
        else:
            add_wire([765, 540, 775, 540], "XOUT")
            add_sym("netlabel", "Label", "XOUT", 775, 540, 0)
        add_wire([590, 540, 560, 540, 560, 590, 690, 590, 690, 520, 650, 520], "GND")
        add_wire([690, 520, 690, 445], "GND")
        add_sym("netflag", "Ground", "GND", 690, 445, 0)
        record_comp("Y1", 620, 530, [
            {"number": "1", "name": "OSC1", "x": 590, "y": 520, "rotation": 180, "no_connect": False},
            {"number": "2", "name": "GND", "x": 650, "y": 520, "rotation": 0, "no_connect": False},
            {"number": "3", "name": "OSC2", "x": 650, "y": 540, "rotation": 0, "no_connect": False},
            {"number": "4", "name": "GND", "x": 590, "y": 540, "rotation": 180, "no_connect": False},
        ], {"1": "XIN", "2": "GND", "3": "XOUT", "4": "GND"})

        for ref, cx, net in (("C5", 475, "XIN"), ("C6", 765, "XOUT")):
            fanout(cx, 475, 270, "GND", 10)
            record_comp(ref, cx, 490, [
                {"number": "1", "name": "1", "x": cx, "y": 505, "rotation": 90, "no_connect": False},
                {"number": "2", "name": "2", "x": cx, "y": 475, "rotation": 270, "no_connect": False},
            ], {"1": net, "2": "GND"})

        # R3 + D1 LED: direct local wire LED_A (45 units > 10, internal 2-pin net without redundant NetPort)
        fanout(170, 320, 90, "5V", 10)
        add_wire([170, 280, 170, 235], "LED_A")
        fanout(170, 195, 270, "GND", 10)
        record_comp("R3", 170, 300, [
            {"number": "1", "name": "1", "x": 170, "y": 320, "rotation": 90, "no_connect": False},
            {"number": "2", "name": "2", "x": 170, "y": 280, "rotation": 270, "no_connect": False},
        ], {"1": "5V", "2": "LED_A"})
        record_comp("D1", 170, 215, [
            {"number": "1", "name": "K", "x": 170, "y": 195, "rotation": 270, "no_connect": False},
            {"number": "2", "name": "A", "x": 170, "y": 235, "rotation": 90, "no_connect": False},
        ], {"1": "GND", "2": "LED_A"})

        # Decoupling caps C1, C3, C4 for 5V, VDD33, VDD18
        for ref, cx, rail in (("C1", 440, "5V"), ("C3", 660, "VDD33"), ("C4", 770, "VDD18")):
            fanout(cx, 280, 90, rail, 10)
            fanout(cx, 240, 270, "GND", 10)
            record_comp(ref, cx, 260, [
                {"number": "1", "name": "1", "x": cx, "y": 280, "rotation": 90, "no_connect": False},
                {"number": "2", "name": "2", "x": cx, "y": 240, "rotation": 270, "no_connect": False},
            ], {"1": rail, "2": "GND"})

        # J2..J5 USB-A1HSB6 + local parallel decoupling pairs C7/C8..C13/C14 (160-unit local power/ground rails > 10)
        for i in range(4):
            y = 830 - 200 * i
            jref = f"J{i + 2}"
            dm, dp = f"DM{i + 1}", f"DP{i + 1}"
            fanout(1030, y + 15, 180, "5V", 10)
            fanout(1030, y + 5, 180, dm, stub_usba)
            fanout(1030, y - 5, 180, dp, stub_usba)
            fanout(1030, y - 15, 180, "GND", 10)
            add_wire([1090, y + 15, 1140, y + 15, 1140, y - 55], "GND")
            add_wire([1090, y - 15, 1140, y - 15], "GND")
            add_sym("netflag", "Ground", "GND", 1140, y - 55, 0)
            record_comp(jref, 1060, y, [
                {"number": "1", "name": "VCC", "x": 1030, "y": y + 15, "rotation": 180, "no_connect": False},
                {"number": "2", "name": "D-", "x": 1030, "y": y + 5, "rotation": 180, "no_connect": False},
                {"number": "3", "name": "D+", "x": 1030, "y": y - 5, "rotation": 180, "no_connect": False},
                {"number": "4", "name": "GND", "x": 1030, "y": y - 15, "rotation": 180, "no_connect": False},
                {"number": "5", "name": "EH", "x": 1090, "y": y - 15, "rotation": 0, "no_connect": False},
                {"number": "6", "name": "EH", "x": 1090, "y": y + 15, "rotation": 0, "no_connect": False},
            ], {"1": "5V", "2": dm, "3": dp, "4": "GND", "5": "GND", "6": "GND"})

            ca, cb = f"C{7 + 2 * i}", f"C{8 + 2 * i}"
            add_wire([1210, y + 20, 1210, y + 50, 1310, y + 50, 1310, y + 20], "5V")
            add_sym("netflag", "Power", "5V", 1210, y + 50, 0)
            add_wire([1210, y - 20, 1210, y - 55, 1310, y - 55, 1310, y - 20], "GND")
            add_sym("netflag", "Ground", "GND", 1210, y - 55, 0)
            for cref, cx in ((ca, 1210), (cb, 1310)):
                record_comp(cref, cx, y, [
                    {"number": "1", "name": "1", "x": cx, "y": y + 20, "rotation": 90, "no_connect": False},
                    {"number": "2", "name": "2", "x": cx, "y": y - 20, "rotation": 270, "no_connect": False},
                ], {"1": "5V", "2": "GND"})

        enet_components = {}
        for idx, comp in enumerate(components, 1):
            ref = comp["ref"]
            pin_info = {}
            for p in comp["pins"]:
                num = p["number"]
                pin_info[num] = {"name": p["name"], "number": num, "net": pin_nets[(ref, num)]}
            enet_components[f"gge{idx}"] = {
                "props": {"Designator": ref, "Value": ref},
                "pinInfoMap": pin_info,
            }
        reloaded_enet = {"version": "2.0.0", "components": enet_components}
        return {
            "subskill": self._stage4_subskill_evidence(),
            "components": components,
            "net_symbols": net_symbols,
            "wires": wires,
            "texts": [],
            "netlist": reloaded_enet,
            "erc": [],
        }, expected_freeze

    def test_schematic_hub_85_95_regression_and_standard_fanout(self):
        # 1. Standard 10-unit fanout + preserved local direct wiring (>10 units) MUST PASS.
        good_sch, expected_freeze = self._build_multiport_controller_fixture()
        exp_path = self.data("expected_freeze.json", expected_freeze)
        good_res = self.cli("check-schematic", True, schematic=self.data("good_sch.json", good_sch),
                            expected_netlist=exp_path)
        self.assertEqual(good_res["issues"], [])
        self.assertEqual(good_res["verified_subskill"]["version"], "1.2.0")
        self.assertGreaterEqual(good_res["summary"]["local_entity_clusters"], 10)
        self.assertGreater(good_res["summary"]["standard_fanout_pins"], 30)

        # 2. Failure regression A: exact multiport controller connect.js bug (90/95 units on U1, 85 units on USB-A, bare labels).
        bare_bad, _ = self._build_multiport_controller_fixture(stub_u1_left=90, stub_u1_right=95, stub_usba=85, bare_labels=True)
        bare_res = self.cli("check-schematic", False, schematic=self.data("bare_bad.json", bare_bad))
        issue_codes = {row[0] for row in bare_res["issues"]}
        self.assertIn("fanout_length_deviation", issue_codes)
        self.assertIn("fanout_missing_symbol", issue_codes)
        self.assertIn("dangling_wire_endpoint", issue_codes)
        deviations = {row[1]: row[2]["observed_units"] for row in bare_res["issues"] if row[0] == "fanout_length_deviation"}
        self.assertEqual(deviations["U1.1"], 90)
        self.assertEqual(deviations["U1.9"], 95)
        self.assertEqual(deviations["J2.2"], 85)

        # 3. Failure regression B: 85/90/95-unit unexplained deviation even when NetFlag/NetPort symbols are attached.
        long_bad, _ = self._build_multiport_controller_fixture(stub_u1_left=90, stub_u1_right=95, stub_usba=85, bare_labels=False)
        long_res = self.cli("check-schematic", False, schematic=self.data("long_bad.json", long_bad))
        long_devs = {row[1]: row[2]["observed_units"] for row in long_res["issues"] if row[0] == "fanout_length_deviation"}
        self.assertEqual((long_devs["U1.1"], long_devs["U1.16"], long_devs["J2.3"]), (90, 95, 85))

        # Explained waiver for a single pin passes with explicit disclosure warning.
        waived_sch, _ = self._build_multiport_controller_fixture()
        for w in waived_sch["wires"]:
            if w["line"] == [[1030, 835, 1020, 835]]:
                w["line"] = [[1030, 835, 1010, 835]]
        for s in waived_sch["net_symbols"]:
            if (s["x"], s["y"], s["net"]) == (1020, 835, "DM1"):
                s["x"] = 1010
        waived_sch["fanout_waivers"] = {"J2.2": {"length_units": 20, "reason": "避让相邻标注框"}}
        waived_res = self.cli("check-schematic", True, schematic=self.data("waived_sch.json", waived_sch))
        self.assertEqual(waived_res["warnings"][0][0], "fanout_length_waived")

        # 4. Direction, symbol type, text collision, skipped subskill, and netlist mismatch checks.
        no_sub = dict(good_sch)
        no_sub.pop("subskill")
        no_sub_res = self.cli("check-schematic", False, schematic=self.data("no_sub.json", no_sub))
        self.assertEqual(no_sub_res["issues"][0][0], "subskill_gate_failed")

        wrong_dir = json.loads(json.dumps(good_sch))
        for w in wrong_dir["wires"]:
            if w["line"] == [[550, 805, 540, 805]]:
                w["line"] = [[550, 805, 560, 805]]
        for s in wrong_dir["net_symbols"]:
            if (s["x"], s["y"], s["net"]) == (540, 805, "DM4"):
                s["x"] = 560
        dir_res = self.cli("check-schematic", False, schematic=self.data("wrong_dir.json", wrong_dir))
        self.assertIn("fanout_wrong_direction", {r[0] for r in dir_res["issues"]})

        wrong_sym = json.loads(json.dumps(good_sch))
        for s in wrong_sym["net_symbols"]:
            if (s["x"], s["y"], s["net"]) == (680, 755, "5V"):
                s["kind"], s["sub_type"], s["rotation"] = "netport", "BI", 0
        sym_res = self.cli("check-schematic", False, schematic=self.data("wrong_sym.json", wrong_sym))
        self.assertIn("wrong_net_symbol_type", {r[0] for r in sym_res["issues"]})

        colliding_text = json.loads(json.dumps(good_sch))
        colliding_text["texts"] = [
            {"id": "t1", "kind": "free_text", "text": "USB_HUB", "x": 500, "y": 900, "font_size": 12},
            {"id": "t2", "kind": "free_text", "text": "OVERLAP", "x": 502, "y": 900, "font_size": 12},
            {"id": "t3", "kind": "free_text", "text": "ON_CHIP", "x": 610, "y": 770, "font_size": 12},
        ]
        txt_res = self.cli("check-schematic", False, schematic=self.data("txt_bad.json", colliding_text))
        txt_codes = {r[0] for r in txt_res["issues"]}
        self.assertIn("text_overlap", txt_codes)
        self.assertIn("text_overlaps_component", txt_codes)

        bad_netlist = json.loads(json.dumps(good_sch))
        bad_netlist["netlist"]["components"]["gge1"]["pinInfoMap"]["1"]["net"] = "DP4"
        nl_res = self.cli("check-schematic", False, schematic=self.data("nl_bad.json", bad_netlist))
        self.assertIn("netlist_pin_mismatch", {r[0] for r in nl_res["issues"]})

    def test_export_schematic_evidence_js(self):
        script = ROOT / "ours/scripts/export_schematic_evidence.js"
        mock = """const fs = require('node:fs');
        const AsyncFunction = (async () => {}).constructor;
        const obj = data => new Proxy({}, { get: (_, k) => k in data ? data[k] : () => data[k.replace('getState_', '')] });
        // Raw symbol inward rotations (0 on left x=550, 180 on right x=670) normalized outward by exporter:
        const p1 = obj({ PinNumber: '1', PinName: 'SIG', X: 550, Y: 800, Rotation: 0, NoConnected: false });
        const p2 = obj({ PinNumber: '2', PinName: 'GND', X: 670, Y: 800, Rotation: 180, NoConnected: false });
        const p5 = obj({ PinNumber: '5', PinName: '5V', X: 670, Y: 820, Rotation: 180, NoConnected: false });
        const p3 = obj({ PinNumber: '3', PinName: 'SIG', X: 400, Y: 800, Rotation: 180, NoConnected: false });
        const p4 = obj({ PinNumber: '4', PinName: '5V', X: 460, Y: 800, Rotation: 0, NoConnected: false });
        const p6 = obj({ PinNumber: '6', PinName: 'GND', X: 460, Y: 780, Rotation: 0, NoConnected: false });
        const u1 = obj({ PrimitiveId: 'c1', ComponentType: 'part', Designator: 'U1', X: 610, Y: 810, Rotation: 0 });
        const u2 = obj({ PrimitiveId: 'c2', ComponentType: 'part', Designator: 'U2', X: 430, Y: 790, Rotation: 0 });
        // Single-sided 1x2 collinear header J1 (both pins on right edge x=300, inward raw_rotation=180 -> outward 0)
        const jp1 = obj({ PinNumber: '1', PinName: '5V', X: 300, Y: 780, Rotation: 180, NoConnected: false });
        const jp2 = obj({ PinNumber: '2', PinName: 'GND', X: 300, Y: 800, Rotation: 180, NoConnected: false });
        const j1 = obj({ PrimitiveId: 'cj1', ComponentType: 'part', Designator: 'J1', X: 280, Y: 790, Rotation: 0 });
        const pwr3 = obj({ PrimitiveId: 'sv3', ComponentType: 'netflag', Designator: null, Net: '5V', Symbol: { name: 'Power-VCC' }, X: 310, Y: 780, Rotation: 270 });
        const gnd3 = obj({ PrimitiveId: 'sg3', ComponentType: 'netflag', Designator: null, Net: 'GND', Symbol: { name: 'Ground-GND' }, X: 310, Y: 800, Rotation: 90 });
        const wj1 = obj({ PrimitiveId: 'wj1', Net: '5V', Line: [300, 780, 310, 780] });
        const wj2 = obj({ PrimitiveId: 'wj2', Net: 'GND', Line: [300, 800, 310, 800] });
        const port1 = obj({ PrimitiveId: 'sp1', ComponentType: 'netlabel', Designator: null, Net: 'SIG', Symbol: { name: 'NetLabel' }, X: 540, Y: 800, Rotation: 180 });
        const port2 = obj({ PrimitiveId: 'sp2', ComponentType: 'netlabel', Designator: null, Net: 'SIG', Symbol: { name: 'NetLabel' }, X: 390, Y: 800, Rotation: 180 });
        const gnd = obj({ PrimitiveId: 'sg1', ComponentType: 'netflag', Designator: null, Net: 'GND', Symbol: { name: 'Ground-GND' }, X: 680, Y: 800, Rotation: 90 });
        const gnd2 = obj({ PrimitiveId: 'sg2', ComponentType: 'netflag', Designator: null, Net: 'GND', Symbol: { name: 'Ground-GND' }, X: 470, Y: 780, Rotation: 90 });
        const pwr = obj({ PrimitiveId: 'sv1', ComponentType: 'netflag', Designator: null, Net: '5V', Symbol: { name: 'Power-VCC' }, X: 470, Y: 800, Rotation: 270 });
        const pwr2 = obj({ PrimitiveId: 'sv2', ComponentType: 'netflag', Designator: null, Net: '5V', Symbol: { name: 'Power-VCC' }, X: 680, Y: 820, Rotation: 270 });
        const w1 = obj({ PrimitiveId: 'w1', Net: 'SIG', Line: [550, 800, 540, 800] });
        const w2 = obj({ PrimitiveId: 'w2', Net: 'GND', Line: [670, 800, 680, 800] });
        const w5 = obj({ PrimitiveId: 'w5', Net: '5V', Line: [670, 820, 680, 820] });
        const w3 = obj({ PrimitiveId: 'w3', Net: 'SIG', Line: [400, 800, 390, 800] });
        const w4 = obj({ PrimitiveId: 'w4', Net: '5V', Line: [460, 800, 470, 800] });
        const w6 = obj({ PrimitiveId: 'w6', Net: 'GND', Line: [460, 780, 470, 780] });
        const netlist = {
          version: '2.0.0',
          components: {
            g1: { props: { Designator: 'U1' }, pinInfoMap: { '1': { number: '1', net: 'SIG' }, '2': { number: '2', net: 'GND' }, '5': { number: '5', net: '5V' } } },
            g2: { props: { Designator: 'U2' }, pinInfoMap: { '3': { number: '3', net: 'SIG' }, '4': { number: '4', net: '5V' }, '6': { number: '6', net: 'GND' } } },
            gj: { props: { Designator: 'J1' }, pinInfoMap: { '1': { number: '1', net: '5V' }, '2': { number: '2', net: 'GND' } } }
          }
        };
        const eda = {
          dmt_SelectControl: { getCurrentDocumentInfo: async () => ({ uuid: 'page1', documentType: 1 }) },
          dmt_Project: { getCurrentProjectInfo: async () => ({ uuid: 'proj1', friendlyName: 'Demo' }) },
          sch_Primitive: { getPrimitivesBBox: async ([id]) => id === 'cj1' ? ({ minX: 260, minY: 770, maxX: 300, maxY: 810 }) : null },
          sch_PrimitiveComponent: {
            getAll: async () => [u1, u2, j1, port1, port2, gnd, gnd2, gnd3, pwr, pwr2, pwr3],
            getAllPinsByPrimitiveId: async id => id === 'c1' ? [p1, p2, p5] : (id === 'c2' ? [p3, p4, p6] : [jp1, jp2])
          },
          sch_PrimitiveWire: { getAll: async () => [w1, w2, w5, w3, w4, w6, wj1, wj2] },
          sch_PrimitiveText: { getAll: async () => [] },
          sch_PrimitiveAttribute: { getAll: async () => [] },
          sch_PrimitiveRectangle: { getAll: async () => [] },
          sch_Netlist: { getNetlist: async () => JSON.stringify(netlist) },
          sch_Drc: { check: async () => [] }
        };
        new AsyncFunction('eda', fs.readFileSync(process.argv[1], 'utf8'))(eda).then(v => console.log(JSON.stringify(v)));
        """
        exported = json.loads(subprocess.check_output(["node", "-e", mock, str(script)], text=True))
        self.assertEqual([p["rotation"] for p in exported["components"][0]["pins"]], [180, 0, 0])
        self.assertEqual([p["rotation"] for p in exported["components"][2]["pins"]], [0, 0])
        exported["subskill"] = self._stage4_subskill_evidence()
        res = self.cli("check-schematic", True, schematic=self.data("exported_sch.json", exported))
        self.assertTrue(res["ok"])

    def _scope_sheet(self, page_b, kind):
        def pin(ref, number, x, y, rot, page):
            return {"ref": ref, "x": x, "y": y, "rotation": 0, "page": page, "pins": [
                {"number": number, "name": number, "x": x, "y": y, "rotation": rot, "no_connect": False}]}
        dx = verify.SCH_FANOUT_VECTORS[0][0]
        return {
            "subskill": self._stage4_subskill_evidence(),
            "components": [
                pin("U1", "1", 0, 0, 0, "P1"),
                pin("U2", "1", 200, 0, 180, page_b),
            ],
            "net_symbols": [
                {"id": "a", "kind": kind, "sub_type": "Label" if kind == "netlabel" else "BI",
                 "net": "UP_DP", "x": 10, "y": 0, "rotation": 0, "page": "P1"},
                {"id": "b", "kind": kind, "sub_type": "Label" if kind == "netlabel" else "BI",
                 "net": "UP_DP", "x": 190, "y": 0, "rotation": 180, "page": page_b},
            ],
            "wires": [
                {"id": "w1", "net": "UP_DP", "line": [[0, 0, 10 * dx, 0]]},
                {"id": "w2", "net": "UP_DP", "line": [[200, 0, 190, 0]]},
            ],
            "texts": [],
            "erc": [],
            "netlist": {"components": {
                "u1": {"props": {"Designator": "U1"}, "pinInfoMap": {"1": {"number": "1", "net": "UP_DP"}}},
                "u2": {"props": {"Designator": "U2"}, "pinInfoMap": {"1": {"number": "1", "net": "UP_DP"}}},
            }},
        }

    def test_same_page_netlabel_and_cross_page_netport(self):
        same_ok = self.cli("check-schematic", True, schematic=self.data("same_label.json", self._scope_sheet("P1", "netlabel")))
        self.assertEqual(same_ok["issues"], [])
        same_bad = self.cli("check-schematic", False, schematic=self.data("same_port.json", self._scope_sheet("P1", "netport")))
        self.assertIn("same_page_signal_used_netport", {row[0] for row in same_bad["issues"]})
        cross_ok = self.cli("check-schematic", True, schematic=self.data("cross_port.json", self._scope_sheet("P2", "netport")))
        self.assertEqual(cross_ok["issues"], [])
        cross_bad = self.cli("check-schematic", False, schematic=self.data("cross_label.json", self._scope_sheet("P2", "netlabel")))
        self.assertIn("cross_page_signal_used_netlabel", {row[0] for row in cross_bad["issues"]})


class Repository(unittest.TestCase):
    def test_links_and_stage_gates(self):
        # Do not descend into vendor worktrees to discover project documentation.
        skill_files=[]
        for base,dirs,names in os.walk(ROOT):
            dirs[:]=[d for d in dirs if d != ".git"]
            for name in names:
                if name.endswith(".md"):
                    md=Path(base)/name
                    if name=="SKILL.md":
                        skill_files.append(md)
                    for line in md.read_text(encoding="utf8").splitlines():
                        self.assertLessEqual(len(line),350,str(md))
                    for href in re.findall(r"\]\(([^)]+)\)",md.read_text(encoding="utf8")):
                        if "://" not in href:
                            self.assertTrue((md.parent/href.split("#")[0]).exists(),(md,href))
        self.assertEqual(skill_files,[ROOT/"SKILL.md"])
        spec=importlib.util.spec_from_file_location("verify",SCRIPT)
        mod=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(list(mod.STEPS),list("3456789"))
        for stage,(name,quote,close) in mod.STEPS.items():
            for path in [ROOT/"SKILL.md",ROOT/"ours/review.md"]:
                self.assertIn(f"| {stage} | {name} | {quote} | {close} |",path.read_text(encoding="utf8"))
            details=ROOT/"ours"/("schematic-and-lib.md" if int(stage)<6 else "layout-steps.md")
            section=details.read_text(encoding="utf8").split(f"## 第 {stage} 步 · {name}")[1].split("\n## ")[0]
            for token in [quote,*close.split(" / ")]:
                self.assertIn(token,section)

    def test_safe_output_rejects_project_directories(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            work=base/"work"
            work.mkdir()
            (work/"board.eprj2").touch()
            def blocked(output):
                args=["verify","check-fab","--out-report",str(output)]
                for flag in ("--bom","--cpl","--gerber","--spec"):
                    args.extend([flag,"unused"])
                from contextlib import redirect_stdout
                from io import StringIO
                capture=StringIO()
                with patch.object(sys,"argv",args), redirect_stdout(capture):
                    self.assertEqual(verify.main(),1)
                self.assertFalse(output.exists())
                return json.loads(capture.getvalue())["error"]
            for folder in [work,work/"sub",base/"foo.eprj3"]:
                self.assertEqual(blocked(folder/"verification.json"),"output inside project directory")
            with patch.object(os,"scandir",side_effect=PermissionError("denied")):
                self.assertEqual(blocked(base/"report.json"),"denied")

    def test_empty_ledger_template(self):
        self.assertEqual(json.loads((ROOT/"ours/approvals.json").read_bytes()), {"entries":[]})

    def test_no_sample_board_leakage(self):
        # Assemble identifiers at runtime to scan this source and its bytecode too.
        fragments = [(b"sm",b"64"), (b"sm",b"_car"), (b"smart",b"media"),
                     (b"k9s",b"1208"), (b"k9f",b"1208"), (b"usb",b"2240"), (b"usb",b"2440"), (b"sl2",b"1a"), (b"sl2",b".1a")]
        pattern = re.compile(b"|".join(a+b for a,b in fragments),re.I)
        for base,dirs,files in os.walk(ROOT):
            if Path(base)==ROOT:
                dirs[:]=[d for d in dirs if d not in (".git","official")]
            for name in files:
                path=Path(base)/name
                self.assertIsNone(pattern.search(path.read_bytes()),str(path))

    def git(self,name,*args):
        return subprocess.check_output(["git","--no-optional-locks","-C",str(OFFICIAL/name),*args],
                                       text=True).rstrip()

    def test_sync_official_check(self):
        run = subprocess.run([sys.executable, str(ROOT/"ours/scripts/sync_official.py"), "--check"],
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        report = json.loads(run.stdout)
        self.assertIs(report["ok"], True)
        self.assertEqual(len(report["repositories"]), 10)

    def test_official_heads(self):
        locks=verify.parse_lock((ROOT/"ours/official.lock").read_bytes())
        repos={p.name for p in OFFICIAL.iterdir() if (p/".git").exists()}
        self.assertEqual(len(locks),10)
        self.assertEqual(repos,set(locks))
        for name,commit in locks.items():
            with self.subTest(repository=name):
                self.assertEqual(self.git(name,"rev-parse","HEAD"),commit)

    def test_official_clean(self):
        locks=verify.parse_lock((ROOT/"ours/official.lock").read_bytes())
        for name in locks:
            with self.subTest(repository=name):
                dirty=self.git(name,"status","--porcelain")
                self.assertFalse(dirty,f"official/{name}:\n{dirty}")

    def test_all_official_subskills_referenced(self):
        locks = verify.parse_lock((ROOT / "ours/official.lock").read_bytes())
        self.assertEqual(set(locks), set(verify.OFFICIAL_SUBSKILL_ENTRIES))
        docs_text = "\n".join(
            p.read_text(encoding="utf8")
            for p in [
                ROOT / "SKILL.md",
                ROOT / "ours/ecosystem-tools.md",
                ROOT / "ours/schematic-and-lib.md",
                ROOT / "ours/layout-steps.md",
                ROOT / "ours/review.md",
                ROOT / "reuse/module-reuse.md",
            ]
        )
        ecosystem_text = (ROOT / "ours/ecosystem-tools.md").read_text(encoding="utf8")
        for repo, entry_rel in verify.OFFICIAL_SUBSKILL_ENTRIES.items():
            with self.subTest(subskill=repo):
                expected_ref = f".pcb-plus-official/{repo}/{entry_rel}"
                self.assertIn(repo, ecosystem_text)
                self.assertIn(expected_ref, docs_text)
                target = OFFICIAL / repo / entry_rel
                self.assertTrue(target.is_file(), str(target))
