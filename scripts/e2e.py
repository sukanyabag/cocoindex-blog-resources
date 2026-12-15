"""End to end on a scratch copy: ingest 2023, add 2024, edit one row, re-ingest.
Checks each run's summary against row counts. Never touches data/."""

import csv, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def ingest(files, env):
    p = subprocess.run([sys.executable, str(ROOT / "src" / "main.py"), *map(str, files)],
                       capture_output=True, text=True, env=env, cwd=ROOT / "src")
    line = next((l for l in p.stdout.splitlines() if l.startswith("RESULT ")), None)
    if not line:
        sys.exit(p.stdout[-1500:] + p.stderr[-1500:])
    r = json.loads(line[7:])
    return {k: r[k] for k in ("added", "updated", "unchanged", "deleted", "failed")}


def rows(p):
    return sum(1 for _ in csv.reader(open(p, encoding="utf-8-sig"))) - 1


tmp = Path(tempfile.mkdtemp(prefix="srlc_e2e_"))
data = tmp / "data"; data.mkdir()
for f in (ROOT / "data" / "drug_safety").glob("*.csv"):
    if "2023" in f.name or "2024" in f.name:
        shutil.copy(f, data)
env = {**os.environ, "SRLC_STATE_DIR": str(tmp / "state"), "HF_HUB_DISABLE_SYMLINKS_WARNING": "1"}
f23 = sorted(data.glob("*2023.csv")); f24 = sorted(data.glob("*2024.csv"))
n23, n24 = sum(map(rows, f23)), sum(map(rows, f24))
ok = True
def check(name, got, want):
    global ok
    good = all(got[k] == v for k, v in want.items()); ok &= good
    print("PASS" if good else "FAIL", name, got, "expected", want)

check("ingest 2023", ingest(f23, env), dict(added=n23, updated=0, unchanged=0, deleted=0, failed=0))
check("add 2024", ingest(f23 + f24, env), dict(added=n24, updated=0, unchanged=n23, deleted=0, failed=0))
target = f23[3]
with open(target, newline="", encoding="utf-8-sig") as f:
    data_rows = list(csv.reader(f))
data_rows[1][6] += "&edited=1"
with open(target, "w", newline="", encoding="utf-8") as f:
    csv.writer(f, quoting=csv.QUOTE_ALL).writerows(data_rows)
check("edit one row, re-ingest", ingest(f23 + f24, env), dict(added=0, updated=1, unchanged=n23 + n24 - 1, deleted=0, failed=0))
shutil.rmtree(tmp, ignore_errors=True)
print("ALL PASS" if ok else "SOME FAILED"); sys.exit(0 if ok else 1)
