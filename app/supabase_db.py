from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[1]


def load_env() -> None:
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"'))


def supabase_config() -> tuple[str, str]:
    load_env()
    url = os.environ.get("SUPABASE_URL", "").rstrip("/")
    key = os.environ.get("SUPABASE_SECRET_KEY") or os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    if not url or not key:
        raise HTTPException(
            status_code=503,
            detail="SUPABASE_URL and SUPABASE_SECRET_KEY are required in .env",
        )
    return url, key


def request_json(
    table: str,
    *,
    method: str = "GET",
    params: dict[str, str | int] | None = None,
    rows: dict | list[dict] | None = None,
    prefer: str | None = None,
) -> list[dict]:
    url, key = supabase_config()
    query = f"?{urlencode(params, doseq=False)}" if params else ""
    endpoint = f"{url}/rest/v1/{quote(table)}{query}"
    data = None if rows is None else json.dumps(rows, ensure_ascii=False).encode("utf-8")
    headers = {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }
    if prefer:
        headers["Prefer"] = prefer
    request = Request(endpoint, data=data, method=method, headers=headers)
    try:
        # A web request must fail fast enough for the UI's offline queue to take
        # over.  A minute-long socket timeout made every click look frozen.
        with urlopen(request, timeout=12) as response:
            body = response.read().decode("utf-8")
            return json.loads(body) if body else []
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        if exc.code == 404:
            raise HTTPException(
                status_code=500,
                detail=f"Supabase table or column is missing. Run supabase_schema.sql first. Details: {body}",
            ) from exc
        raise HTTPException(status_code=500, detail=f"Supabase error {exc.code}: {body}") from exc
    except URLError as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Cannot connect to Supabase: {exc.reason}",
        ) from exc


def select(table: str, **params) -> list[dict]:
    clean = {key: value for key, value in params.items() if value is not None}
    clean.setdefault("select", "*")
    return request_json(table, params=clean)


def one(table: str, **params) -> dict | None:
    rows = select(table, limit=1, **params)
    return rows[0] if rows else None


def insert(table: str, row: dict, *, returning: bool = True) -> dict | None:
    rows = request_json(
        table,
        method="POST",
        rows=row,
        prefer="return=representation" if returning else "return=minimal",
    )
    return rows[0] if rows else None


def upsert(table: str, rows: dict | list[dict], conflict_key: str, *, returning: bool = False) -> list[dict]:
    payload = rows if isinstance(rows, list) else [rows]
    if not payload:
        return []
    prefer = "resolution=merge-duplicates,return=representation" if returning else "resolution=merge-duplicates,return=minimal"
    return request_json(
        table,
        method="POST",
        params={"on_conflict": conflict_key},
        rows=payload,
        prefer=prefer,
    )


def update(table: str, filters: dict[str, str | int], values: dict, *, returning: bool = True) -> list[dict]:
    params = {key: f"eq.{value}" for key, value in filters.items()}
    return request_json(
        table,
        method="PATCH",
        params=params,
        rows=values,
        prefer="return=representation" if returning else "return=minimal",
    )


def chunks(rows: list[dict], size: int = 500):
    for index in range(0, len(rows), size):
        yield rows[index : index + size]
