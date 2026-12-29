#!/usr/bin/env python3
"""Scheduler that runs auto_process_queue.py and schedule_queue.py daily at 05:30 Brazil time."""

import subprocess
import time
from datetime import datetime, timedelta
import zoneinfo

TZ = zoneinfo.ZoneInfo("America/Sao_Paulo")
RUN_HOUR = 5
RUN_MINUTE = 30
LINKS_PER_RUN = 3  # max links to process per execution

def next_run_until():
    """Calculate next 05:30 Brazil time."""
    now = datetime.now(TZ)
    next_run = now.replace(hour=RUN_HOUR, minute=RUN_MINUTE, second=0, microsecond=0)
    if next_run <= now:
        next_run += timedelta(days=1)
    return next_run

def run_daily():
    """Execute the daily job."""
    base_dir = "/app/youtube_uploader"
    final_dir = "/app/final"
    
    # Change to the youtube_uploader directory
    import os
    os.chdir(base_dir)
    
    # Run auto_process_queue.py with limit
    print(f"[{datetime.now(TZ)})] Starting daily job...")
    
    # Check if there are pending links
    result = subprocess.run(["python3", "auto_process_queue.py", "--run", f"--max-links={LINKS_PER_RUN}"], 
                           capture_output=True, text=True)
    print(result.stdout)
    if result.stderr:
        print("STDERR:", result.stderr)
    
    # Run schedule_queue.py
    result2 = subprocess.run(["python3", "schedule_queue.py", "--run", "--yes"], 
                            capture_output=True, text=True)
    print(result2.stdout)
    if result2.stderr:
        print("STDERR:", result2.stderr)
    
    # Cleanup old files (>7 days)
    cleanup_old(final_dir)
    cleanup_old("/app/trabalho/auto/downloads")
    cleanup_old("/app/trabalho/auto/clean")
    
    print(f"[{datetime.now(TZ)})] Job completed.")

def cleanup_old(directory):
    """Remove files older than 7 days."""
    import os
    from datetime import datetime, timedelta
    from pathlib import Path
    
    cutoff = datetime.now(TZ) - timedelta(days=7)
    p = Path(directory)
    if not p.exists():
        return
    for f in p.rglob("*"):
        if f.is_file():
            mtime = datetime.fromtimestamp(f.stat().st_mtime, tz=TZ)
            if mtime < cutoff:
                try:
                    f.unlink()
                    print(f"Removed old file: {f}")
                except Exception as e:
                    print(f"Failed to remove {f}: {e}")

if __name__ == "__main__":
    # Calculate sleep time until next run
    next_run = next_run_until()
    sleep_seconds = (next_run - datetime.now(TZ)).total_seconds()
    print(f"Next run at {next_run}. Sleeping for {sleep_seconds:.0f} seconds.")
    time.sleep(max(0, sleep_seconds))
    
    # Run continuously
    while True:
        try:
            run_daily()
        except Exception as e:
            print(f"Error: {e}")
        
        # Wait 24 hours
        time.sleep(24 * 60 * 60)
