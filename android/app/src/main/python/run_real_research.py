"""One-command real-data acquisition + research run.

Run this on a machine with outbound internet. It refuses to synthesize data:
if a requested source is unavailable or coverage is insufficient, the report
records the failure and no performance claim is made for that source.
"""
from __future__ import annotations
import argparse, subprocess, sys
from pathlib import Path


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--start',required=True)
    p.add_argument('--end',required=True)
    p.add_argument('--resolution',default='60')
    p.add_argument('--data-dir',default='data/historical')
    p.add_argument('--report',default='reports/real_historical_report.json')
    p.add_argument('--skip-tse',action='store_true')
    p.add_argument('--skip-global',action='store_true')
    p.add_argument('--horizon',type=int,default=24)
    p.add_argument('--folds',type=int,default=5)
    p.add_argument('--min-train',type=int,default=500)
    a=p.parse_args()
    acquire=[sys.executable,'acquire_core_history.py','--start',a.start,'--end',a.end,'--resolution',a.resolution,'--output-dir',a.data_dir]
    if a.skip_tse: acquire.append('--skip-tse')
    if a.skip_global: acquire.append('--skip-global')
    rc=subprocess.run(acquire).returncode
    if rc != 0:
        raise SystemExit(rc)
    research=[sys.executable,'real_historical_research.py','--data-dir',a.data_dir,'--output',a.report,'--horizon',str(a.horizon),'--folds',str(a.folds),'--min-train',str(a.min_train)]
    raise SystemExit(subprocess.run(research).returncode)

if __name__=='__main__': main()
