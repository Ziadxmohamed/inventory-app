from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.excel_io import read_template_branches, read_template_items


ROOT = Path(__file__).resolve().parents[1]


def load_env() -> None:
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        os.environ.setdefault(name.strip(), value.strip().strip('"'))


def supabase_request(table: str, rows: list[dict], conflict_key: str) -> None:
    if not rows:
        return
    url = os.environ.get("SUPABASE_URL", "").rstrip("/")
    key = os.environ.get("SUPABASE_SECRET_KEY") or os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    if not url or not key:
        raise RuntimeError("Set SUPABASE_URL and SUPABASE_SECRET_KEY in .env first.")

    endpoint = f"{url}/rest/v1/{quote(table)}?on_conflict={quote(conflict_key)}"
    data = json.dumps(rows, ensure_ascii=False).encode("utf-8")
    request = Request(
        endpoint,
        data=data,
        method="POST",
        headers={
            "apikey": key,
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "Prefer": "resolution=merge-duplicates,return=minimal",
        },
    )
    try:
        with urlopen(request, timeout=60) as response:
            if response.status not in (200, 201, 204):
                raise RuntimeError(f"Supabase returned HTTP {response.status}")
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Supabase error {exc.code}: {body}") from exc


def chunks(rows: list[dict], size: int = 500):
    for index in range(0, len(rows), size):
        yield rows[index : index + size]


def main() -> None:
    load_env()
    branches = read_template_branches()
    items = read_template_items()

    for batch in chunks(branches):
        supabase_request("branches", batch, "branch_code")
    print(f"Uploaded {len(branches)} branches.")

    for batch in chunks(items):
        supabase_request("items", batch, "code")
    print(f"Uploaded {len(items)} items.")


if __name__ == "__main__":
    main()
