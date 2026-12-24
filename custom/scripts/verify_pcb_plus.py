"""Development compatibility entry for existing reverse-engineering integrations."""
from pathlib import Path
import runpy

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).resolve().parents[2] / "scripts/verify_pcb_plus.py"), run_name="__main__")
