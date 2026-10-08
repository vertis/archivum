#!/usr/bin/env python3
"""Print the current T9 swap phase, copy progress, and Pi import service states."""
import json
from pathlib import Path
import shutil
import shlex
import subprocess

root = Path(__file__).resolve().parents[1]
operations = root / "mirror/operations/t9-swap-2026-10-07"
for name in ["DeepSeek-R1-Zero", "mirror-elmo", "DeepSeek-R1"]:
    path = operations / (name + "-status.json")
    if path.exists():
        state = json.loads(path.read_text())
        print(f"{name}: {state['phase']}")
        if state.get("verified_bytes"):
            print(f"  SHA-256 checked: {state['verified_bytes'] / 1024**3:.1f} GiB")
        if state.get("error"):
            print("  Error:", state["error"])
    else:
        print(f"{name}: queued")

for name in ["r1-zero-rsync.log", "DeepSeek-R1-Zero-resume.log",
             "mirror-elmo-rsync.log", "DeepSeek-R1-resume.log"]:
    path = operations / name
    if path.exists() and path.stat().st_size:
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - 8192))
            lines = stream.read().decode(errors="replace").replace("\r", "\n").splitlines()
        progress = [line.strip() for line in lines if "%" in line and "B/s" in line]
        if progress:
            print(f"{name}: {progress[-1]}")

if Path("/Volumes/T9").is_mount():
    print(f"T9 free: {shutil.disk_usage('/Volumes/T9').free / 1024**3:.1f} GiB")
remote = '''import collections,json,pathlib,subprocess
base=pathlib.Path('/home/vertis/.local/share/archivum')
for name in ['storytold/archive-report.json','mirror-elmo-import.json']:
 path=base/name
 if path.exists():
  report=json.loads(path.read_text())
  print(name,dict(collections.Counter(r.get('status') for r in report['repositories'].values())))
recovery=base/'storytold/recovery'
for name in ['import-recovery.json','final-status.json']:
 path=recovery/name
 if path.exists():
  report=json.loads(path.read_text())
  if 'repositories' in report:
   print(name,{k:v.get('phase') for k,v in report['repositories'].items()})
  else: print(name,report)
path=recovery/'release-recovery.json'
if path.exists():
 report=json.loads(path.read_text())
 print('Verified release files:',len(report['assets']),'/',report['expected_assets'],
       'GiB:',round(sum(a['bytes'] for a in report['assets'].values())/1024**3,1),
       'errors:',len(report['errors']))
subprocess.run(['systemctl','show','archivum-storytold-recovery.service',
 'archivum-release-recovery.service','archivum-storytold-finalize.service',
 '-p','Id','-p','ActiveState','-p','Result'])
'''
subprocess.run([str(root / "scripts/pi.sh"), "python3 -c " + shlex.quote(remote)], check=False)
