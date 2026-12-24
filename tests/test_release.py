"""Check the extracted product independently of the developer directory."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from build_release import ROOT, build


class Release(unittest.TestCase):
    def test_runtime_only(self):
        with TemporaryDirectory() as tmp:
            dest = Path(tmp)
            with ZipFile(build(dest / "release.zip")) as archive:
                archive.extractall(dest)
            skill = dest / "pcb-plus-skill"
            self.assertEqual({p.name for p in skill.iterdir()},
                             {"SKILL.md", "README.md", "agents", "references", "scripts"})
            for path in skill.rglob("*"):
                self.assertFalse(set(path.parts) & {".git", "__pycache__", "tests"})
            env = dict(os.environ)
            env.setdefault("PCB_PLUS_OFFICIAL_DIR", str(ROOT.parent / ".pcb-plus-official"))
            for args in (["verify_pcb_plus.py", "check-official"], ["sync_official.py", "--check"]):
                data = subprocess.check_output([sys.executable, "-B", skill / "scripts" / args[0], *args[1:]],
                                               cwd=dest, env=env)
                self.assertTrue(json.loads(data)["ok"])
