"""Run the weekly lean refresh (Phase 5.4). The container's start button in Azure.

Usage (inside the image):  python scripts/weekly_job.py
Needs AZURE_STORAGE_ACCOUNT and AZURE_CLIENT_ID (the job's managed identity); dates from REPLAY_UNTIL
and EVAL_CUTOFF, defaulting to the GitHub pipeline's. All logic lives in kaizen.cloud.weekly.
"""

from kaizen.cloud.weekly import main

if __name__ == "__main__":
    main()
