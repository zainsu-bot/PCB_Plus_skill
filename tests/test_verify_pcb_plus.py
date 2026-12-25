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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from sync_official import official_dir
OFFICIAL = official_dir()
SCRIPT = ROOT / "scripts/verify_pcb_plus.py"


module_spec=importlib.util.spec_from_file_location("verify_pcb_plus",SCRIPT)
verify=importlib.util.module_from_spec(module_spec)
module_spec.loader.exec_module(verify)


PAGE = '{"type":"DOCHEAD"}||{"docType":"SCH_PAGE"}|\n{"type":"COMPONENT"}||{"x":1}|\n'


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

    def test_check_official_presence(self):
        # All 10 required official sub-skills exist in the workspace cache (no version/commit lock).
        full = self.cli("check-official", True)
        self.assertEqual(set(full["skills"]), set(verify.OFFICIAL_SUBSKILL_ENTRIES))
        self.assertEqual(full["missing"], [])
        fmt = full["skills"]["easyeda-format-skill"]
        self.assertEqual(fmt["entry"], "skill_zh-cn/SKILL.md")
        for script in ("validate.js", "validate-source.js"):
            self.assertTrue(Path(fmt["path"]).with_name(script).is_file())

        stage4 = self.cli("check-official", True, stage="4")
        self.assertIn("easyeda-enhanced-schematic-skill", stage4["skills"])
        stage5 = self.cli("check-official", True, stage="5")
        self.assertIn("easyeda-schematic-review-skill", stage5["skills"])

        # Missing official sub-skill directory or empty entry file fails deterministically.
        partial = self.root / "partial_official"
        partial.mkdir()
        for repo, entry_rel in verify.OFFICIAL_SUBSKILL_ENTRIES.items():
            if repo == "easyeda-enhanced-schematic-skill":
                continue
            target = partial / repo / entry_rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("# official skill stub\n", encoding="utf8")
        miss = self.cli("check-official", False, official_dir=partial, stage="4")
        self.assertEqual(miss["missing"][0]["skill"], "easyeda-enhanced-schematic-skill")

        # Populating the missing skill (even with extra untracked/node_modules files) passes.
        enh_file = partial / "easyeda-enhanced-schematic-skill/SKILL.md"
        enh_file.parent.mkdir(parents=True, exist_ok=True)
        enh_file.write_text("---\nname: easyeda-schematic-net-fanout\nversion: 9.9.9\n---\n# Custom latest\n", encoding="utf8")
        (partial / "easyeda-format-skill/node_modules_marker.txt").write_text("local ajv install", encoding="utf8")
        ok_latest = self.cli("check-official", True, official_dir=partial)
        self.assertEqual(ok_latest["skills"]["easyeda-enhanced-schematic-skill"]["version"], "9.9.9")

    def test_project_hash_file_and_eprj3_dir(self):
        single = self.data("demo.eprj2", {"board": 1})
        self.assertEqual(verify.project_hash(single), hashlib.sha256(single.read_bytes()).hexdigest())
        proj_dir = self.root / "demo.eprj3"
        proj_dir.mkdir()
        with self.assertRaisesRegex(ValueError, "empty project directory"):
            verify.project_hash(proj_dir)
        (proj_dir / "a").write_bytes(b"A")
        (proj_dir / "b").write_bytes(b"B")
        parts = [b"a", b"A", b"b", b"B"]
        expected = hashlib.sha256(b"".join(len(v).to_bytes(8, "big") + v for v in parts)).hexdigest()
        self.assertEqual(verify.project_hash(proj_dir), expected)

    def test_stage3_first_article_and_freeze(self):
        import copy
        work = self.root / "work"
        work.mkdir()
        proj_eprj2 = work / "buck_module.eprj2"
        old_proj = work / "legacy_active.eprj2"
        proj_eprj2.write_bytes(b"initial-eprj2")
        old_proj.write_bytes(b"stale-eprj2")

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
                "project_mode": "existing",
                "method": "dmt_Project.openProject",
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
        # Skipping pre-work vendor demo / oshwhub search MUST block library freeze:
        no_reuse_res = self.cli("check-library", False, project=proj_eprj2, bom=bom_path,
                                evidence=self.data("freeze_no_reuse.json", freeze_evidence), phase="freeze")
        self.assertIn("reuse_search_required", no_reuse_res["error"])

        freeze_evidence["reuse"] = {
            "blocks": [
                {
                    "block": "3V3_Buck_Power",
                    "refs": ["U1", "R1", "C1"],
                    "searches": [
                        {"source": "vendor_demo", "query": "TPS62177 EVM TI layout"},
                        *self.project_search("TPS62177DQCR", "TPS62177", "3.3V 降压"),
                    ],
                    "level": "level_1",
                    "selected_source": "https://oshwhub.com/example/reference-board",
                    "candidates": [{"url": "https://oshwhub.com/example/reference-board",
                                    "match": "high", "analysis": "Compatible package and layer stack"}],
                    "reason": "封装 DQCR 与双层功率环路兼容，直接复用原理图、相对摆位与主干铜",
                }
            ]
        }
        missing_search = json.loads(json.dumps(freeze_evidence))
        missing_search["reuse"]["blocks"][0]["searches"].pop()
        blocked = self.cli("check-library", False, project=proj_eprj2, bom=bom_path,
                           evidence=self.data("freeze_missing_search.json", missing_search), phase="freeze")
        self.assertIn("oshwhub_dual_search_required", blocked["error"])
        for mode in ("pending", "inside"):
            invalid = json.loads(json.dumps(freeze_evidence))
            block = invalid["reuse"]["blocks"][0]
            if mode == "pending":
                block["candidates"][0]["match"] = "pending"
                expected = "unverified_selected_project"
            else:
                block.update(searches=[dict(source="local_refs", query=str(proj_eprj2))],
                             selected_source=str(proj_eprj2), candidates=[])
                expected = "local reference inside target project"
            result = self.cli("check-library", False, project=proj_eprj2, bom=bom_path,
                              evidence=self.data("bad_selection.json", invalid), phase="freeze")
            self.assertIn(expected, result["error"])
        ev_freeze_path = self.data("freeze_ok.json", freeze_evidence)
        freeze_report = self.root / "library_freeze_report.json"
        freeze_res = self.cli("check-library", True, project=proj_eprj2, bom=bom_path,
                              evidence=ev_freeze_path, phase="freeze", out_report=freeze_report)
        self.assertEqual(freeze_res["frozen_refs"], ["C1", "R1", "U1"])
        self.assertEqual(freeze_res["reuse"]["block_count"], 1)
        self.assertTrue(json.loads(freeze_report.read_bytes())["ok"])

        # A separate research worker owns the plan and captures, not the EDA evidence.
        handoff = self.root / "research" / "request-1"
        handoff.mkdir(parents=True)
        evidence = json.loads(json.dumps(freeze_evidence))
        plan = evidence.pop("reuse")
        block = plan["blocks"][0]
        block.update(level="level_3", selected_source="vendor application note")
        block["candidates"][0].update(match="partial", analysis="Only the circuit topology matches")
        for row in block["searches"]:
            if "capture" in row:
                capture = handoff / row["capture"]
                capture.write_bytes((self.root / row["capture"]).read_bytes())
        plan_path = handoff / "reuse.json"
        plan_path.write_text(json.dumps(plan), encoding="utf8")
        args = dict(phase="freeze", project=proj_eprj2, bom=bom_path, reuse_plan=plan_path,
                    evidence=self.data("separate_evidence.json", evidence))
        summary = self.cli("check-reuse", plan=plan_path, bom=bom_path)
        self.assertEqual(self.cli("check-library", **args)["reuse"], summary)
        self.assertNotIn("searches", summary["blocks"][0])
        evidence["reuse_plan_sha256"] = summary["plan_sha256"]
        review = self.data("reviewed.json", evidence)
        args["evidence"] = review
        self.cli("check-library", **args)
        self.cli("check-library", False, **dict(args, evidence=ev_freeze_path))
        plan_path.write_text(json.dumps(plan, indent=2), encoding="utf8")
        self.assertIn("reviewed reuse plan changed", self.cli("check-library", False, **args)["error"])
        plan_path.write_text(json.dumps(plan), encoding="utf8")
        capture.unlink()  # A same-named file still exists beside the EDA evidence.
        self.assertIn("invalid search capture", self.cli("check-library", False, **args)["error"])

        capture.write_bytes((self.root / capture.name).read_bytes())
        local = dict(source="local_refs", query="owner.epro2")
        block.update(level="level_1", selected_source=local["query"])
        block["searches"].append(local)
        block["candidates"][0]["match"] = "high"
        with ZipFile(handoff / local["query"], "w") as archive:
            archive.writestr("sch/Sheet/P1.esch2", PAGE)
            archive.writestr("project.json", '{"title":"owner export"}')
        plan_path.write_text(json.dumps(plan), encoding="utf8")
        summary = self.cli("check-reuse", plan=plan_path, bom=bom_path)
        self.assertEqual(summary["blocks"][0]["candidate_count"], 1)
        evidence["reuse_plan_sha256"] = summary["plan_sha256"]
        args["evidence"] = self.data("reviewed.json", evidence)
        self.assertEqual(self.cli("check-library", **args)["reuse"], summary)
        local["source_url"] = "https://oshwhub.com/example/unrelated"
        plan_path.write_text(json.dumps(plan), encoding="utf8")
        self.cli("check-reuse", False, plan=plan_path, bom=bom_path)
        local["source_url"] = block["candidates"][0]["url"]
        plan_path.write_text(json.dumps(plan), encoding="utf8")
        self.cli("check-reuse", plan=plan_path, bom=bom_path)
        (handoff / local["query"]).unlink()
        self.cli("check-reuse", False, plan=plan_path, bom=bom_path)

        # Helper asserting a failure blocks BOTH trial and freeze.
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

        # 9. From-scratch .eprj3 creation via official easyeda-eprj3-skill build.js (both *.eprj3 dir and plain dir with index).
        eprj3_root = self.root / "v3work" / "power_stage"
        (eprj3_root / "sch").mkdir(parents=True)
        (eprj3_root / "pcb").mkdir(parents=True)
        eprj3_index = eprj3_root / "power_stage.eprj3"
        eprj3_index.write_bytes(b'{"v":3}')
        (eprj3_root / "sch" / "P1.esch2").write_bytes(b'{"type":"DOCHEAD"}||{"uuid":"36bd21b4fdf35d02"}|\n')
        design_file = self.data("authored_design.json", {"name": "power_stage", "parts": []})
        build_rep = self.data("build_report.json", {"ok": True, "mode": "schematic-only"})
        eprj3_trial_sha = verify.project_hash(eprj3_root)
        eprj3_ev = copy.deepcopy(freeze_evidence)
        for section in ("created", "active", "reopened", "batch"):
            eprj3_ev[section]["path"] = str(eprj3_root)
            eprj3_ev[section]["format"] = "eprj3"
            eprj3_ev[section]["project_id"] = "3cd0f2168c2f4626"
        eprj3_ev["created"].update(
            project_mode="from_scratch",
            method="easyeda-eprj3-skill/scripts/build.js",
            command=f"node scripts/build.js --design {design_file} --dir {eprj3_root} --schematic-only --report {build_rep}",
            design_path=str(design_file),
            build_report=str(build_rep),
        )
        eprj3_ev["copy"]["library"] = {"kind": "uuid", "value": "3cd0f2168c2f4626"}
        eprj3_ev["place"]["library"] = {"kind": "id", "value": "embedded_v3_lib"}
        eprj3_ev["place"]["attempts"] = 2
        eprj3_ev["place"]["reread_before_retry"] = True
        eprj3_ev["batch"]["copy"]["library"] = {"kind": "uuid", "value": "3cd0f2168c2f4626"}
        eprj3_ev["batch"]["place"]["library"] = {"kind": "id", "value": "embedded_v3_lib"}
        eprj3_ev["reopened"]["project_sha256"] = eprj3_trial_sha
        ev_v3_trial = self.data("v3_trial.json", eprj3_ev)
        self.cli("check-library", True, project=eprj3_root, bom=bom_path, evidence=ev_v3_trial, phase="trial")
        self.cli("check-library", True, project=eprj3_index, bom=bom_path, evidence=ev_v3_trial, phase="trial")
        (eprj3_root / "pcb" / "PCB1.epcb2").write_bytes(b'{"frozen":3}')
        eprj3_ev["batch"]["project_sha256"] = verify.project_hash(eprj3_root)
        ev_v3_freeze = self.data("v3_freeze.json", eprj3_ev)
        v3_res = self.cli("check-library", True, project=eprj3_root, bom=bom_path, evidence=ev_v3_freeze, phase="freeze")
        self.assertEqual((v3_res["format"], v3_res["frozen_refs"]), ("eprj3", ["C1", "R1", "U1"]))

        # 9b. From-scratch mode enforcement: missing project_mode, silent .eprj2 creation, or bypassing build.js without exception MUST fail.
        assert_blocks_freeze(lambda d: d["created"].pop("project_mode"))
        scratch_eprj2_bad = copy.deepcopy(freeze_evidence)
        scratch_eprj2_bad["created"].update(project_mode="from_scratch", method="dmt_Project.createProject")
        err_eprj2 = self.cli("check-library", False, project=proj_eprj2, bom=bom_path,
                             evidence=self.data("scratch_eprj2_bad.json", scratch_eprj2_bad), phase="trial")
        self.assertIn("from_scratch_requires_eprj3", err_eprj2["error"])

        # Explicit format_exception (either user_requested or documented official failure) is audited and allowed.
        scratch_eprj2_exc = copy.deepcopy(scratch_eprj2_bad)
        scratch_eprj2_exc["created"]["format_exception"] = {
            "user_requested": False,
            "failed_command": "node scripts/build.js --design design.json --dir work --report build.json",
            "error_output": "client bridge version check failed",
            "reason": "official eprj3 builder unavailable in current environment",
        }
        proj_eprj2.write_bytes(b"trial-saved-eprj2")
        self.cli("check-library", True, project=proj_eprj2, bom=bom_path,
                 evidence=self.data("scratch_eprj2_exc.json", scratch_eprj2_exc), phase="trial")

        # From-scratch .eprj3 bypassing build.js/init.js without official_entry_exception MUST fail.
        v3_bypass = copy.deepcopy(eprj3_ev)
        v3_bypass["created"] = {
            "project_mode": "from_scratch",
            "method": "dmt_Project.createProject",
            "path": str(eprj3_root),
            "format": "eprj3",
            "project_id": "3cd0f2168c2f4626",
        }
        err_bypass = self.cli("check-library", False, project=eprj3_root, bom=bom_path,
                              evidence=self.data("v3_bypass.json", v3_bypass), phase="freeze")
        self.assertIn("from_scratch_requires_official_eprj3_build", err_bypass["error"])

        # Missing or inside-project design_path / build_report when using build.js MUST fail.
        v3_no_rep = copy.deepcopy(eprj3_ev)
        v3_no_rep["created"].pop("build_report")
        self.cli("check-library", False, project=eprj3_root, bom=bom_path,
                 evidence=self.data("v3_no_rep.json", v3_no_rep), phase="freeze")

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

    def project_search(self, model, family, function, hit=True):
        url = "https://oshwhub.com/example/reference-board"
        rows = []
        for route, kind, query in [("internal", "model", model), ("internal", "family", family),
                                   ("site", "function", "site:oshwhub.com " + function)]:
            links = [url] if hit and kind == "model" else []
            excerpt = "Reference board" if links else "No results found"
            capture = model + "-" + kind + ".txt"
            (self.root / capture).write_text("\n".join([query, excerpt, *links]), encoding="utf8")
            rows.append(dict(source="oshwhub", route=route, kind=kind, query=query,
                             results=links, capture=capture, excerpt=excerpt))
        return rows

    def test_local_reference_content(self):
        ref = self.data("board.eprj3", {"ref": "dummy"})
        def validate():
            verify.check_local_project(str(ref), self.root / "plan.json", None)
        with self.assertRaisesRegex(ValueError, "project content"):
            validate()
        ref.write_text('{"format":"folder","name":"board","profile":{}}')
        page = ref.parent / "sch" / "P1.esch2"
        page.parent.mkdir()
        page.write_text(PAGE.splitlines()[0])
        with self.assertRaisesRegex(ValueError, "project content"):
            validate()
        page.write_text(PAGE)
        validate()
        ref = self.root / "demo.epro2"
        with ZipFile(ref, "w") as z:
            z.writestr("project.json", "{}")
        with self.assertRaisesRegex(ValueError, "project content"):
            validate()

    def test_reuse_project_evidence(self):
        url = "https://oshwhub.com/example/reference-board"
        block = dict(block="Monitor", refs=["U1"], level="level_3", selected_source="datasheet.pdf",
                     reason="Only the application circuit is compatible",
                     searches=[dict(source="vendor_demo", query="sensor EVM"),
                               dict(source="github", query="sensor pcb"),
                               dict(source="oshwhub", query="MCU123 SNS42 温湿度")])
        bom = self.data("bom.json", {"U1": {"mpn": "SNS42-AD1B-R2"}})

        def check(error=None):
            result = self.cli("check-reuse", not error, plan=self.data("plan.json", {"blocks": [block]}), bom=bom)
            if error:
                self.assertIn(error, result["error"])

        check("oshwhub_route_required")
        block["searches"].pop()
        check("oshwhub_dual_search_required")
        model, family, function = self.project_search("SNS42-AD1B-R2", "SNS42", "温湿度计")
        block["searches"].extend([model, function])
        check("oshwhub_keyword_coverage_required")
        block["searches"].append(family)
        check("candidate_review_required")
        block["candidates"] = []
        check("candidate_coverage_mismatch")
        candidate = dict(url=url, match="high", analysis="Same sensor and MCU package")
        block["candidates"].append(candidate)
        check("review_or_reuse_project_first")
        candidate["match"] = "pending"
        check("review_or_reuse_project_first")
        candidate.update(match="partial", analysis="Sensor matches but the MCU footprint differs")
        check()
        function["route"] = "internal"
        check("invalid oshwhub query")
        function["route"] = "site"
        model["status"] = "blocked"
        check("search_not_completed")
        del model["status"]
        model["results"] = []
        check("search_result_links_mismatch")
        model["results"] = ["https://oshwhub.com.invalid/user/board"]
        check("invalid oshwhub project URL")
        model["results"] = [url]
        model["excerpt"] = "unrecorded result"
        check("search_capture_mismatch")
        del model["capture"]
        check("search_capture_required")
        block.update(level="level_2", selected_source=url)
        candidate["match"] = "high"
        check()
        model["query"] = "OTHER123"
        check("bom_component_model_search_required")

    def test_reuse_search_integrity(self):
        bom = self.data("bom.json", {"U1": {"mpn": "MCU123-A"}, "U2": {"mpn": "SNS42-B"},
                                     "R1": {"mpn": "RES123"}})
        model, family, function = self.project_search("MCU123-A", "MCU123", "sensor station", False)
        sensor = self.project_search("SNS42-B", "SNS42", "temperature", False)[0]
        vendor = dict(source="vendor_demo", query="MCU123 demo board")
        block = dict(block="core", refs=["U1", "U2", "R1"], searches=[vendor, model, family, function, sensor],
                     candidates=[], reason="No available project", level="none_found")

        def check(error=None, **changes):
            plan = self.data("plan.json", {"blocks": [dict(block, **changes)]})
            result = self.cli("check-reuse", not error, plan=plan, bom=bom)
            if error:
                self.assertIn(error, result["error"])

        check()
        check("invalid refs", refs=[])
        check("uncovered critical BOM", refs=["U1", "R1"], searches=block["searches"][:-1])
        check("bom_component_model_search_required", searches=block["searches"][:-1])
        check("bom_component_model_search_required", key_refs=["R1"])
        check("search_not_completed", searches=[dict(vendor, status="blocked"), *block["searches"][1:]])
        check("duplicate_search_capture", searches=[*block["searches"], model])
        path = self.root / model["capture"]
        original = path.read_text(encoding="utf8")
        path.write_text(model["query"], encoding="utf8")
        model["excerpt"] = "MCU1"
        check("search_capture_mismatch")
        model["excerpt"] = "No results found"
        url = "https://oshwhub.com/example/reference-board"
        path.write_text(original + "\n[reference](" + url + "?ref=1)", encoding="utf8")
        check("search_result_links_mismatch")
        path.write_text(original, encoding="utf8")
        block.update(level="level_1", selected_source=url)
        model.update(query="“MCU123-A”", results=["https://www.oshwhub.com/example/reference-board/?ref=1"])
        model["excerpt"] = "Reference board"
        path.write_text("\n".join([model["query"], model["excerpt"], url]), encoding="utf8")
        c = dict(url=url, match="partial", analysis="compatible core and package")
        block["candidates"].append(c)
        check()
        for state in ("pending", "rejected"):
            c["match"] = state
            check("unverified_selected_project")
        c["match"] = "partial"
        check("unverified_selected_project", selected_source="https://oshwhub.com/example/other")
        vendor["results"] = ["https://vendor.example/reference"]
        block["candidates"].append(dict(c, url=vendor["results"][0], match="high"))
        check("select_high_match_project")
        block["selected_source"] = vendor["results"][0]
        check()
        for row, query, error in [(family, "ab", "invalid_family_search"),
                                  (function, "site:oshwhub.com MCU123 station", "function_contains_model"),
                                  (model, "MCU123-A SNS42-B", "oshwhub_keyword_required")]:
            old = row["query"]
            row.pop("capture")
            row.pop("excerpt")
            row["query"] = query
            check(error)
            row["query"] = old

    def test_reuse_search_gate(self):
        bom = self.data("bom.json", {"U1": {"mpn": "HUB_IC"}, "J1": {"mpn": "TYPEC_16P"}})
        valid_plan = {
            "blocks": [
                {
                    "block": "USB2_4Port_Core",
                    "refs": ["U1"],
                    "searches": [
                        {"source": "vendor_demo", "query": "4-port USB 2.0 hub reference schematic"},
                        *self.project_search("HUB_IC", "HUB", "四口 USB2.0 集线器 双层"),
                    ],
                    "level": "level_1",
                    "selected_source": "https://oshwhub.com/example/reference-board",
                    "candidates": [{"url": "https://oshwhub.com/example/reference-board",
                                    "match": "high", "analysis": "Compatible package and layer stack"}],
                    "reason": "双层顶层差分加底层 5V 主干分工成熟，直接迁移原理图、相对摆位与顶底分工",
                },
                {
                    "block": "Custom_Sensor_Header",
                    "candidates": [],
                    "refs": ["J1"],
                    "searches": [
                        *self.project_search("TYPEC_16P", "TYPEC", "专用四线工业接口板", False),
                        {"source": "github", "query": "custom-4pin-sensor-breakout kicad"},
                    ],
                    "level": "none_found",
                    "reason": "结构安装孔距为定制外壳尺寸，无现成工程，按手册自行摆布连接器",
                },
            ]
        }
        res = self.cli("check-reuse", True, plan=self.data("reuse_ok.json", valid_plan), bom=bom)
        self.assertEqual(res["block_count"], 2)

        # User-supplied local_refs hit passes directly without redundant external queries:
        local_hit = {
            "blocks": [{
                "block": "Provided_Demo", "refs": ["U1"],
                "searches": [{"source": "local_refs", "query": "refs/vendor_evm.epro2"}],
                "level": "level_2",
                "selected_source": "refs/vendor_evm.epro2",
                "reason": "负责人已提供原厂四层评估板，迁移原理图与相对摆位后按双层重布",
            }]
        }
        local_plan = self.data("reuse_local.json", local_hit)
        invalid = self.cli("check-reuse", False, plan=local_plan)
        self.assertIn("invalid local reference project", invalid["error"])
        (self.root / "refs").mkdir()
        with ZipFile(self.root / "refs/vendor_evm.epro2", "w") as archive:
            archive.writestr("sch/Sheet/P1.esch2", PAGE)
            archive.writestr("project.json", '{"title":"Vendor EVM"}')
        self.cli("check-reuse", True, plan=local_plan)

        # Only 1 external channel searched (skipping oshwhub/github) -> blocked!
        one_ext = {
            "blocks": [{
                "block": "Half_Searched",
                "searches": [{"source": "vendor_demo", "query": "HUB_IC datasheet"}],
                "level": "none_found",
                "reason": "只看了手册没搜开源社区就想自建",
            }]
        }
        err_one = self.cli("check-reuse", False, plan=self.data("reuse_one.json", one_ext))
        self.assertIn("external_reuse_search_insufficient", err_one["error"])

        # Missing selected_source when level != none_found -> blocked!
        no_sel = {
            "blocks": [{
                "block": "Missing_Selected",
                "searches": [
                    {"source": "vendor_demo", "query": "HUB_IC EVM"},
                    {"source": "oshwhub", "query": "HUB_IC"},
                ],
                "level": "level_1",
                "reason": "声称复用但没写采用来源",
            }]
        }
        err_sel = self.cli("check-reuse", False, plan=self.data("reuse_nosel.json", no_sel))
        self.assertIn("selected_source required", err_sel["error"])

        # Unknown BOM designator in block refs -> blocked!
        bad_ref = json.loads(json.dumps(valid_plan))
        bad_ref["blocks"][0]["refs"] = ["U99"]
        err_ref = self.cli("check-reuse", False, plan=self.data("reuse_badref.json", bad_ref), bom=bom)
        self.assertIn("unknown BOM designators", err_ref["error"])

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
        # Post-route empty copper board (0 lines, 0 vias, 0 pours, 0 fills) MUST fail check-copper when not --pre-autoroute:
        unrouted = dict(base, lines=[], vias=[], pours=[], fills=[])
        unrouted_res = self.cli("check-copper", False, board=self.data("unrouted_post.json", unrouted))
        self.assertIn(["empty_copper_evidence"], unrouted_res["constraint_issues"])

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
        script=ROOT/"scripts/export_board_evidence.js"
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
        args=["node","-e",mock,str(ROOT/"scripts/export_fab_assets.js")]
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
        self.assertEqual(inspect({}), (expected, []))
        self.assertEqual(inspect({}, **strict), (expected, []))
        invalid = [["invalid_outline_layer", "board.gko"], ["invalid_drill_file", "board.drl"]]
        self.assertEqual(inspect({"board.gko": b"", "board.drl": b""}, **strict), (invalid, []))
        with self.assertRaisesRegex(ValueError, "no_drill_reason"):
            inspect({"board.gko": profile}, allow_no_drill=True)
        exemption = dict(allow_no_drill=True, no_drill_reason="Mechanical drawing rev C")
        self.assertEqual(inspect({"board.gko": profile}, **exemption),
                         ([], [["no_drill_manual_review_required", exemption["no_drill_reason"]]]))
        self.assertIn(["no_drill_conflicts_with_drill_program", "board.drl"],
                      inspect({"board.gko": profile, "board.drl": nc_header + b"X1Y1\nM30"}, **exemption)[0])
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

    def test_library_evidence_outside_project(self):
        project = self.root / "board.eprj3"
        project.mkdir()
        inside_bom = project / "bom.json"
        inside_bom.write_text('{"U1":{}}', encoding="utf8")
        outside_ev = self.data("ev.json", {})
        res = self.cli("check-library", False, project=project, bom=inside_bom, evidence=outside_ev, phase="trial")
        self.assertIn("inside project", res["error"])

        file_project = self.data("single.eprj2", {})
        sibling_ev = file_project.with_name("evidence.json")
        sibling_ev.write_text("{}", encoding="utf8")
        outside_bom = self.root / "outside_bom" / "bom.json"
        outside_bom.parent.mkdir()
        outside_bom.write_text('{"U1":{}}', encoding="utf8")
        res = self.cli("check-library", False, project=file_project, bom=outside_bom, evidence=sibling_ev, phase="trial")
        self.assertIn("inside project", res["error"])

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
        drill = artwork.pop(".drl")
        self.assertIn(["missing_drill_file"], check(False)["issues"])
        spec.update(allow_no_drill=True, no_drill_reason="Mechanical drawing rev C")
        spec["components"]["J1"]["through_hole_pads"] = 2
        self.assertIn(["no_drill_conflicts_with_through_hole_pads", "J1"], check(False)["issues"])
        del spec["allow_no_drill"], spec["no_drill_reason"], spec["components"]["J1"]["through_hole_pads"]
        spec["require_outline_and_drill"] = False
        self.assertIn("cannot be disabled", check(False)["error"])
        del spec["require_outline_and_drill"]
        artwork[".drl"] = drill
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
        skill_md = (OFFICIAL / "easyeda-enhanced-schematic-skill/SKILL.md").resolve()
        return {
            "path": str(skill_md),
            "execution": {
                "channel": "cli-invoke",
                "fanout_offset_units": 10,
                "power_symbol": "NetFlag:Power",
                "ground_symbol": "NetFlag:Ground",
                "signal_symbol": "NetLabel:same-page;NetPort:cross-page",
            },
        }

    def test_stage4_and_stage5_subskill_gate(self):
        good_sch, _ = self._build_multiport_controller_fixture()
        sch_path = self.data("sch_gate.json", good_sch)

        # Missing official sub-skill directory on disk blocks check-schematic immediately.
        empty_official = self.root / "empty_official"
        empty_official.mkdir()
        res = self.cli("check-schematic", False, schematic=sch_path, official_dir=empty_official)
        self.assertIn("missing_official_subskill_dir", res["error"])

        # Present official sub-skill passes without requiring version/commit/sha256 lock boilerplate.
        plain_sch = dict(good_sch)
        plain_sch.pop("subskill")
        ok_plain = self.cli("check-schematic", True, schematic=self.data("plain_sch.json", plain_sch))
        self.assertEqual(ok_plain["verified_subskill"]["skill"], "easyeda-enhanced-schematic-skill")

        # If explicit execution metadata is supplied with wrong offset or old NetPort-only policy, it is rejected.
        bad_offset = dict(good_sch, subskill=dict(self._stage4_subskill_evidence(),
                          execution=dict(self._stage4_subskill_evidence()["execution"], fanout_offset_units=85)))
        res_off = self.cli("check-schematic", False, schematic=self.data("bad_off.json", bad_offset))
        self.assertEqual(res_off["issues"][0][0], "subskill_gate_failed")

        bad_sig = dict(good_sch, subskill=dict(self._stage4_subskill_evidence(),
                       execution=dict(self._stage4_subskill_evidence()["execution"], signal_symbol="NetPort")))
        res_sig = self.cli("check-schematic", False, schematic=self.data("bad_sig.json", bad_sig))
        self.assertEqual(res_sig["issues"][0][0], "subskill_gate_failed")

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

        # 4. Direction, symbol type, text collision, missing official skill, and netlist mismatch checks.
        empty_off = self.root / "missing_off"
        empty_off.mkdir()
        no_off_res = self.cli("check-schematic", False, schematic=self.data("no_off.json", good_sch), official_dir=empty_off)
        self.assertIn("missing_official_subskill_dir", no_off_res["error"])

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
        script = ROOT / "scripts/export_schematic_evidence.js"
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
        const sheet = obj({ PrimitiveId: 'sheet1', ComponentType: 'sheet', Designator: null, X: 0, Y: 0, Rotation: 0 });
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
        // Real SDK createNetLabel / addNetLabel attributes: wire-bound 'Name' at midpoint with rotation=0 + floating '_NETLABEL_'
        const nl1 = obj({ PrimitiveId: 'nl1', ParentPrimitiveId: 'w1', Key: 'Name', Value: 'SIG', ValueVisible: true, X: 545, Y: 800, Rotation: 0, FontSize: 8 });
        const nl2 = obj({ PrimitiveId: 'nl2', ParentPrimitiveId: '', Key: '_NETLABEL_', Value: 'SIG', ValueVisible: true, X: 390, Y: 800, Rotation: 0, FontSize: 8 });
        // Wire w2 has a NetFlag sg1, so a wire 'NET' attribute on w2 must NOT create a duplicate netlabel symbol:
        const w2NetAttr = obj({ PrimitiveId: 'wn2', ParentPrimitiveId: 'w2', Key: 'NET', Value: 'GND', ValueVisible: false, X: 675, Y: 800, Rotation: 0, FontSize: 8 });
        const netlist = {
          version: '2.0.0',
          components: {
            g1: { props: { Designator: 'U1' }, pinInfoMap: { '1': { number: '1', net: 'SIG' }, '2': { number: '2', net: 'GND' }, '5': { number: '5', net: '5V' } } },
            g2: { props: { Designator: 'U2' }, pinInfoMap: { '3': { number: '3', net: 'SIG' }, '4': { number: '4', net: '5V' }, '6': { number: '6', net: 'GND' } } },
            gj: { props: { Designator: 'J1' }, pinInfoMap: { '1': { number: '1', net: '5V' }, '2': { number: '2', net: 'GND' } } }
          }
        };
        const bboxes = {
          sheet1: { minX: 0, minY: 0, maxX: 1170, maxY: 850 },
          cj1: { minX: 260, minY: 770, maxX: 300, maxY: 810 },
          nl1: { minX: 526, minY: 796, maxX: 540, maxY: 804 },
        };
        const eda = {
          dmt_SelectControl: { getCurrentDocumentInfo: async () => ({ uuid: 'page1', documentType: 1 }) },
          dmt_Project: { getCurrentProjectInfo: async () => ({ uuid: 'proj1', friendlyName: 'Demo' }) },
          sch_Primitive: { getPrimitivesBBox: async ([id]) => bboxes[id] || null },
          sch_PrimitiveComponent: {
            getAll: async () => [sheet, u1, u2, j1, gnd, gnd2, gnd3, pwr, pwr2, pwr3],
            getAllPinsByPrimitiveId: async id => id === 'c1' ? [p1, p2, p5] : (id === 'c2' ? [p3, p4, p6] : [jp1, jp2])
          },
          sch_PrimitiveWire: { getAll: async () => [w1, w2, w5, w3, w4, w6, wj1, wj2] },
          sch_PrimitiveText: { getAll: async () => [] },
          sch_PrimitiveAttribute: { getAll: async () => [nl1, nl2, w2NetAttr] },
          sch_PrimitiveRectangle: { getAll: async () => [] },
          sch_Netlist: { getNetlist: async () => JSON.stringify(netlist) },
          sch_Drc: { check: async () => [{ type: 'warn', rule: 'ATTRMATCHCODE', primitives: [{ primitiveId: 'cj1' }] }] }
        };
        new AsyncFunction('eda', fs.readFileSync(process.argv[1], 'utf8'))(eda).then(v => console.log(JSON.stringify(v)));
        """
        exported = json.loads(subprocess.check_output(["node", "-e", mock, str(script)], text=True))
        self.assertEqual([p["rotation"] for p in exported["components"][0]["pins"]], [180, 0, 0])
        self.assertEqual([p["rotation"] for p in exported["components"][2]["pins"]], [0, 0])
        exported_nls = [s for s in exported["net_symbols"] if s["kind"] == "netlabel"]
        self.assertEqual([(s["id"], s["x"], s["y"], s["rotation"]) for s in exported_nls],
                         [("nl1", 540, 800, 0), ("nl2", 390, 800, 0)])
        exported["subskill"] = self._stage4_subskill_evidence()
        res = self.cli("check-schematic", True, schematic=self.data("exported_sch.json", exported))
        self.assertTrue(res["ok"])
        self.assertEqual(res["warnings"], [["native_erc_warning", "ATTRMATCHCODE", 1]])

        # Electrical ERC warning or any ERC error MUST still hard-fail check-schematic:
        elec_warn = json.loads(json.dumps(exported))
        elec_warn["erc"] = [{"type": "warn", "rule": "UNCONNECTED", "primitives": []}]
        res_ew = self.cli("check-schematic", False, schematic=self.data("erc_elec_warn.json", elec_warn))
        self.assertIn(["native_erc_failed", 1], res_ew["issues"])

        # Component placed outside sheet_bbox MUST fail check-schematic:
        out_frame = json.loads(json.dumps(exported))
        out_frame["components"][2]["bbox"] = {"min_x": 260, "min_y": -50, "max_x": 300, "max_y": -10}
        res_of = self.cli("check-schematic", False, schematic=self.data("out_frame.json", out_frame))
        self.assertIn(["component_outside_sheet_frame", "J1"], res_of["issues"])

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
        skill_md_text = (ROOT/"SKILL.md").read_text(encoding="utf8")
        self.assertNotIn("复用成熟模块时查", skill_md_text)
        self.assertIn("开工前必读", skill_md_text)
        self.assertIn("references/reuse.md", skill_md_text)
        spec=importlib.util.spec_from_file_location("verify",SCRIPT)
        mod=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(list(mod.STEPS),list("3456789"))
        for stage,(name,quote,close) in mod.STEPS.items():
            for path in [ROOT/"SKILL.md",ROOT/"references/review.md"]:
                self.assertIn(f"| {stage} | {name} | {quote} | {close} |",path.read_text(encoding="utf8"))
            details=ROOT/"references"/{"3":"library.md","4":"schematic.md","5":"schematic.md","9":"fabrication.md"}.get(stage,"layout.md")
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

    def test_no_lock_or_ledger_files(self):
        for name in ("official.lock", "approvals.json"):
            self.assertFalse(list(ROOT.rglob(name)))
        self.assertFalse((ROOT / "ours").exists())

    def test_no_sample_board_leakage(self):
        # Assemble identifiers at runtime to scan this source and its bytecode too.
        fragments = [(b"sm",b"64"), (b"sm",b"_car"), (b"smart",b"media"),
                     (b"k9s",b"1208"), (b"k9f",b"1208"), (b"usb",b"2240"), (b"usb",b"2440"),
                     (b"sl2",b"1a"), (b"sl2",b".1a"), (b"sht",b"40"), (b"stm32",b"g030"), (b"clima",b"-r1")]
        pattern = re.compile(b"|".join(a+b for a,b in fragments),re.I)
        for base,dirs,files in os.walk(ROOT):
            if Path(base)==ROOT:
                dirs[:]=[d for d in dirs if d not in (".git","official")]
            for name in files:
                path=Path(base)/name
                self.assertIsNone(pattern.search(path.read_bytes()),str(path))

    def test_sync_official_check(self):
        run = subprocess.run([sys.executable, str(ROOT/"scripts/sync_official.py"), "--check"],
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        report = json.loads(run.stdout)
        self.assertIs(report["ok"], True)
        self.assertEqual(len(report["repositories"]), 10)

    def test_all_official_subskills_referenced(self):
        self.assertEqual(len(verify.OFFICIAL_SUBSKILL_ENTRIES), 10)
        docs_text = "\n".join(
            p.read_text(encoding="utf8")
            for p in [
                ROOT / "SKILL.md",
                ROOT / "references/ecosystem.md",
                ROOT / "references/library.md",
                ROOT / "references/fabrication.md",
                ROOT / "references/schematic.md",
                ROOT / "references/layout.md",
                ROOT / "references/review.md",
                ROOT / "references/reuse.md",
            ]
        )
        ecosystem_text = (ROOT / "references/ecosystem.md").read_text(encoding="utf8")
        for repo, entry_rel in verify.OFFICIAL_SUBSKILL_ENTRIES.items():
            with self.subTest(subskill=repo):
                expected_ref = f".pcb-plus-official/{repo}/{entry_rel}"
                self.assertIn(repo, ecosystem_text)
                self.assertIn(expected_ref, docs_text)
                target = OFFICIAL / repo / entry_rel
                self.assertTrue(target.is_file() and target.stat().st_size > 0, str(target))
