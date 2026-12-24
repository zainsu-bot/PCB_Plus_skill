"""Build a standalone runtime archive without relying on Git staging state."""
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile
import re

ROOT = Path(__file__).resolve().parents[1]
FILES = (
    "SKILL.md", "README.md", "agents/research.md",
    "references/library.md", "references/schematic.md", "references/layout.md",
    "references/fabrication.md", "references/review.md", "references/ecosystem.md",
    "references/pitfalls.md", "references/reuse.md",
    "scripts/sync_official.py", "scripts/verify_pcb_plus.py",
    "scripts/export_board_evidence.js", "scripts/export_schematic_evidence.js",
    "scripts/export_fab_assets.js",
)


def build(output):
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        folder = Path(tmp) / "pcb-plus-skill"
        archive = Path(tmp) / "release.zip"
        with ZipFile(archive, "w", ZIP_DEFLATED) as package:
            for name in FILES:
                source = ROOT / name
                if not source.is_file() or source.resolve() != source:
                    raise ValueError(f"Missing or redirected release file: {name}")
                package.write(source, f"pcb-plus-skill/{name}")
        with ZipFile(archive) as package:
            package.extractall(tmp)
        for doc in folder.rglob("*.md"):
            for href in re.findall(r"\]\(([^)]+)\)", doc.read_text(encoding="utf8")):
                if "://" in href:
                    continue
                target = (doc.parent / href.split("#")[0]).resolve()
                if not target.is_relative_to(folder.resolve()) or not target.exists():
                    raise ValueError(f"Broken release link in {doc.name}: {href}")
        archive.replace(output)
    return output


if __name__ == "__main__":
    print(build(ROOT.parent / "dist" / "pcb-plus-skill.zip"))
