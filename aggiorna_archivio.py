"""Aggiorna in un colpo solo: scansione dell'archivio, report e lista SD."""
import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
for script in ("scan_library.py", "build_report.py", "make_sd_list.py"):
    print(f"\n=== {script} ===", flush=True)
    sys.argv = [script]
    runpy.run_path(str(ROOT / script), run_name="__main__")
print("\nArchivio aggiornato.", flush=True)
