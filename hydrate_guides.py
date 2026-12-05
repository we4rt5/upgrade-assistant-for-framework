import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

import requests

from check_guide_updates import fetch_public_guide


DOCUMENTS_PATH = Path(__file__).with_name("documents.json")


def framework_guide_id(url):
    parsed = urlsplit(url)
    if parsed.hostname != "guides.frame.work":
        return None
    match = re.fullmatch(r"/(?:Guide/[^/]+/|GuidePDF/)(\d+)/?", parsed.path, re.IGNORECASE)
    return int(match[1]) if match else None


def download_full_guide(guide_id):
    guide = fetch_public_guide(guide_id)
    if not guide["title"] or not guide["steps"]:
        raise ValueError("The guide has no title or steps.")
    return {
        "guide_id": guide_id,
        "title": guide["title"],
        "summary": guide["summary"] or "",
        "time_required": guide["time_required"] or "",
        "difficulty": guide["difficulty"] or "",
        "introduction": guide["introduction_raw"] or "",
        "steps": [
            {
                "number": number,
                "title": step["title"] or "",
                "lines": [line["text_raw"] or "" for line in step["lines"]],
            }
            for number, step in enumerate(guide["steps"], start=1)
        ],
        "conclusion": guide["conclusion_raw"] or "",
    }


def hydrate_guides():
    original = DOCUMENTS_PATH.read_bytes()
    documents = json.loads(original)
    guide_records = {}
    for doc in documents:
        if doc.get("kind") == "guide":
            guide_id = framework_guide_id(doc["source_url"])
            if guide_id is not None:
                guide_records.setdefault(guide_id, doc)

    updated = 0
    with ThreadPoolExecutor(max_workers=6) as pool:
        jobs = {guide_id: pool.submit(download_full_guide, guide_id) for guide_id in guide_records}
        for guide_id, job in jobs.items():
            try:
                guide_records[guide_id]["full_guide"] = job.result()
            except (requests.RequestException, ValueError, KeyError, TypeError) as error:
                print(f"Guide {guide_id}: {error}", file=sys.stderr)
            else:
                updated += 1

    if updated:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=DOCUMENTS_PATH.parent, delete_on_close=False
        ) as output:
            json.dump(documents, output, ensure_ascii=False, indent=2)
            output.write("\n")
            output.close()
            if DOCUMENTS_PATH.read_bytes() != original:
                raise RuntimeError("documents.json changed during download. Run the command again.")
            temporary_path = Path(output.name)
            temporary_path.chmod(DOCUMENTS_PATH.stat().st_mode & 0o777)
            temporary_path.replace(DOCUMENTS_PATH)

    print(f"Fetched full text for {updated}/{len(guide_records)} Framework guides.")
    return 0 if guide_records and updated == len(guide_records) else 1


if __name__ == "__main__":
    raise SystemExit(hydrate_guides())
