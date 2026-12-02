"""Import public Bengaluru pothole records into the Road Report API.

Usage:
  python scripts/import_bengaluru_potholes.py --limit 10
  python scripts/import_bengaluru_potholes.py --execute
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
from pathlib import Path

import requests
import yaml

SOURCE_URL = "https://gist.githubusercontent.com/warlockdn/0b7ec8ca726075c58d8423ec17cf806a/raw/bmap.yaml"
DEFAULT_API = os.getenv("ROAD_REPORT_API", "https://road-report-y1tk.onrender.com/api")


def load_records():
    response = requests.get(SOURCE_URL, timeout=30)
    response.raise_for_status()
    document = yaml.safe_load(response.text) or {}
    return document.get("data", [])


def main():
    parser = argparse.ArgumentParser(description="Import Bengaluru potholes into Road Report")
    parser.add_argument("--api", default=DEFAULT_API, help="Road Report API base URL")
    parser.add_argument("--limit", type=int, default=0, help="Only process the first N records")
    parser.add_argument("--execute", action="store_true", help="Actually upload records; otherwise dry-run")
    parser.add_argument("--report", default="temp/import_report.json", help="Output JSON report path")
    args = parser.parse_args()

    records = load_records()
    if args.limit > 0:
        records = records[: args.limit]

    print(f"Source records: {len(records)}")
    print(f"Mode: {'UPLOAD' if args.execute else 'DRY RUN'}")
    print(f"Target: {args.api}")

    results = []
    for index, record in enumerate(records, start=1):
        image_url = record.get("image") or record.get("image_thumb")
        lat = record.get("lat")
        lng = record.get("long")
        source_id = record.get("uuid") or image_url or f"record-{index}"
        item = {"source_id": source_id, "latitude": lat, "longitude": lng, "status": "skipped"}

        if not image_url or lat is None or lng is None:
            item["reason"] = "missing image or coordinates"
            results.append(item)
            continue

        if not args.execute:
            item["status"] = "ready"
            results.append(item)
            continue

        try:
            image_response = requests.get(image_url, timeout=30)
            image_response.raise_for_status()
            description = f"Imported Bengaluru pothole report | source_id={source_id} | category={record.get('category', 'unknown')} | source_created_at={record.get('created_at', '')}"
            files = {"image": ("pothole.jpg", io.BytesIO(image_response.content), "image/jpeg")}
            data = {"latitude": str(lat), "longitude": str(lng), "description": description}
            upload = requests.post(f"{args.api.rstrip('/')}/upload_pothole", data=data, files=files, timeout=60)
            upload.raise_for_status()
            item["status"] = "uploaded"
            item["response"] = upload.json()
        except Exception as exc:
            item["status"] = "failed"
            item["reason"] = str(exc)

        results.append(item)
        print(f"[{index}/{len(records)}] {item['status']}: {lat}, {lng}")

    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
    counts = {}
    for item in results:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    print(f"Summary: {counts}")
    print(f"Report: {report_path}")
    return 0 if not any(item["status"] == "failed" for item in results) else 1


if __name__ == "__main__":
    sys.exit(main())
