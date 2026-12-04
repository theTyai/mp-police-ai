"""Resource monitor: samples RAM, CPU, GPU VRAM and per-process memory to a CSV until Ctrl+C.

  python -m tools.monitor                 # 1-second samples
  python -m tools.monitor --interval 0.5

Start it, run the demo or the security check in another window, then press Ctrl+C for a summary.
"""
import argparse
import csv
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import psutil

from common import config  # noqa: E402

WATCH = {"ollama": "ollama", "postgres": "postgres", "python": "python", "streamlit": "streamlit",
         "tesseract": "tesseract"}


def gpu_sample() -> dict:
    if not shutil.which("nvidia-smi"):
        return {}
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,memory.total,utilization.gpu,temperature.gpu,power.draw",
             "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5).stdout.strip()
        used, total, util, temp, power = [x.strip() for x in out.splitlines()[0].split(",")]
        return {"gpu_mem_used_mb": float(used), "gpu_mem_total_mb": float(total), "gpu_util_pct": float(util),
                "gpu_temp_c": float(temp), "gpu_power_w": float(power) if power not in ("[N/A]", "N/A") else None}
    except Exception:
        return {}


def proc_sample() -> dict:
    agg = {f"{k}_rss_mb": 0.0 for k in WATCH} | {f"{k}_cpu_pct": 0.0 for k in WATCH}
    for p in psutil.process_iter(["name", "memory_info", "cpu_percent"]):
        name = (p.info["name"] or "").lower()
        for key, needle in WATCH.items():
            if needle in name:
                agg[f"{key}_rss_mb"] += (p.info["memory_info"].rss if p.info["memory_info"] else 0) / 2**20
                agg[f"{key}_cpu_pct"] += p.info["cpu_percent"] or 0.0
    return {k: round(v, 1) for k, v in agg.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--interval", type=float, default=1.0)
    args = ap.parse_args()
    config.EVIDENCE_DIR.mkdir(exist_ok=True)
    out = config.EVIDENCE_DIR / f"resources_{datetime.now():%Y%m%d_%H%M%S}.csv"
    for p in psutil.process_iter():  # prime cpu_percent counters
        try:
            p.cpu_percent(None)
        except Exception:
            pass
    disk0 = psutil.disk_io_counters()
    rows, writer, f = [], None, open(out, "w", newline="", encoding="utf-8")
    print(f"Sampling every {args.interval}s to {out}. Press Ctrl+C to stop.")
    try:
        while True:
            vm, sw = psutil.virtual_memory(), psutil.swap_memory()
            d = psutil.disk_io_counters()
            row = {"time": datetime.now().strftime("%H:%M:%S"),
                   "ram_used_gb": round((vm.total - vm.available) / 2**30, 2),
                   "ram_available_gb": round(vm.available / 2**30, 2),
                   "pagefile_used_gb": round(sw.used / 2**30, 2),
                   "cpu_pct": psutil.cpu_percent(None),
                   "disk_read_mb": round((d.read_bytes - disk0.read_bytes) / 2**20, 1),
                   "disk_write_mb": round((d.write_bytes - disk0.write_bytes) / 2**20, 1),
                   **gpu_sample(), **proc_sample()}
            if writer is None:
                writer = csv.DictWriter(f, fieldnames=list(row))
                writer.writeheader()
            writer.writerow(row)
            f.flush()
            rows.append(row)
            print(f"\r{row['time']} RAM {row['ram_used_gb']} GB used | CPU {row['cpu_pct']}% | "
                  f"VRAM {row.get('gpu_mem_used_mb', '-')} MB | GPU {row.get('gpu_util_pct', '-')}%   ", end="")
            time.sleep(args.interval)
    except KeyboardInterrupt:
        pass
    finally:
        f.close()
    if rows:
        print("\n\nPeak values during this run:")
        for key in ["ram_used_gb", "pagefile_used_gb", "cpu_pct", "gpu_mem_used_mb", "gpu_util_pct", "gpu_temp_c",
                    "ollama_rss_mb", "postgres_rss_mb", "python_rss_mb", "streamlit_rss_mb"]:
            vals = [r[key] for r in rows if r.get(key) is not None]
            if vals:
                print(f"  {key:<18} min {min(vals):>8}   max {max(vals):>8}")
        try:
            from common import storage
            u = storage.usage()
            print(f"  original files stored: {u['objects']} files, {u['mb']} MB in {u['location']}")
        except Exception as exc:
            print(f"  original files: could not read storage usage ({exc})")
        print("  (database size is printed by ingest.py)")
        print(f"\nCSV: {out}")


if __name__ == "__main__":
    main()
