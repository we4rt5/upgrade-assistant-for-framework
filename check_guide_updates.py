import argparse
import json
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

import requests


GUIDE_ID = 774
GUIDE_API_URL = "https://guides.frame.work/api/2.0/guides"
DEFAULT_SNAPSHOT = Path(__file__).with_name(".guide-snapshots") / f"{GUIDE_ID}.json"


def fetch_public_guide(guide_id):
    response = requests.get(
        f"{GUIDE_API_URL}/{guide_id}", headers={"Accept": "application/json"}, timeout=30
    )
    response.raise_for_status()
    guide = response.json()
    if guide.get("guideid") != guide_id or guide.get("public") is not True:
        raise ValueError(f"Framework did not return public guide {guide_id}.")
    return guide


def fetch_guide_text():
    guide = fetch_public_guide(GUIDE_ID)

    def normalize(text):
        if not isinstance(text, str):
            raise ValueError("Expected text in the Framework guide response.")
        return " ".join(text.split())

    try:
        title = normalize(guide["title"])
        if not title or not guide["steps"]:
            raise ValueError("The Framework API returned the wrong guide or an empty guide.")

        return {
            "title": title,
            "summary": normalize(guide["summary"] or ""),
            "introduction": normalize(guide["introduction_raw"] or ""),
            "steps": [
                {
                    "title": normalize(step["title"] or ""),
                    "lines": [normalize(line["text_raw"]) for line in step["lines"]],
                }
                for step in guide["steps"]
            ],
            "conclusion": normalize(guide["conclusion_raw"] or ""),
        }
    except (KeyError, TypeError) as error:
        raise ValueError("Unexpected Framework guide response format.") from error


def check_for_update(snapshot_path):
    current = fetch_guide_text()
    try:
        previous = json.loads(snapshot_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        previous = None

    if current == previous:
        return "UNCHANGED"

    snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=snapshot_path.parent, delete_on_close=False
    ) as snapshot:
        json.dump(current, snapshot, ensure_ascii=False, indent=2)
        snapshot.write("\n")
        snapshot.close()
        Path(snapshot.name).replace(snapshot_path)

    return "INITIALIZED" if previous is None else "CHANGED"


def main():
    parser = argparse.ArgumentParser(description="Check a Framework guide for text changes.")
    parser.add_argument("--snapshot", type=Path, default=DEFAULT_SNAPSHOT)
    args = parser.parse_args()

    try:
        status = check_for_update(args.snapshot)
    except (requests.RequestException, OSError, ValueError) as error:
        print(f"Guide {GUIDE_ID}: {error}", file=sys.stderr)
        return 1

    print(f"{status}: guide {GUIDE_ID}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
