from __future__ import annotations

from io import BytesIO
from datetime import date, datetime
from pathlib import Path
import time
from urllib.parse import quote

from fastapi import Body, Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .auth import clear_auth_cache, clear_session, create_session, get_current_user, hash_password, require_add_item, require_admin, verify_password
from .calc import parse_quantity
from .excel_io import export_stock_form, read_branches_from_workbook, read_items_from_workbook
from .supabase_db import chunks, insert, one, select, update, upsert

ROOT = Path(__file__).resolve().parents[1]
app = FastAPI(title="Inventory Counting")
app.mount("/static", StaticFiles(directory=ROOT / "app" / "static"), name="static")
templates = Jinja2Templates(directory=ROOT / "app" / "templates")
_CACHE_TTL = 180
_ITEMS_CACHE: tuple[float, list[dict]] | None = None
_BRANCHES_CACHE: tuple[float, list[dict]] | None = None
_SCHEMA_READY = False
_ACTIVE_SESSION_CACHE: dict[str, tuple[float, dict | None]] = {}
_ACTIVE_SESSION_CACHE_TTL = 10
_COUNT_ENTRY_IDS: dict[tuple[str, int, str], int] = {}
_COUNT_SESSIONS_LOADED: set[tuple[str, int]] = set()
_INVENTORY_ROWS_CACHE: dict[tuple[str, int | None], tuple[float, list[dict]]] = {}
_INVENTORY_ROWS_CACHE_TTL = 10


def clear_master_cache() -> None:
    global _ITEMS_CACHE, _BRANCHES_CACHE
    _ITEMS_CACHE = None
    _BRANCHES_CACHE = None


def upsert_master_data(branches: list[dict], items: list[dict]) -> None:
    for batch in chunks(branches):
        upsert("branches", batch, "branch_code")
    clean_items = [{k: item.get(k) for k in ("code", "item_name", "category", "unit", "description", "ratio")} for item in items]
    for batch in chunks(clean_items):
        upsert("items", batch, "code")
    clear_master_cache()


def page_user(request: Request):
    try:
        return get_current_user(request.cookies.get("session"))
    except HTTPException:
        return None


def branches_for(user: dict) -> list[dict]:
    branches = all_branches()
    if user["role"] == "admin":
        return branches
    branch = next((row for row in branches if row.get("branch_code") == user["branch_id"]), None)
    return [branch] if branch else []


def all_branches() -> list[dict]:
    global _BRANCHES_CACHE
    now = time.time()
    if _BRANCHES_CACHE and now - _BRANCHES_CACHE[0] < _CACHE_TTL:
        return [row.copy() for row in _BRANCHES_CACHE[1]]
    rows = sorted(select("branches", order="branch_name.asc"), key=lambda row: row.get("branch_name") or "")
    _BRANCHES_CACHE = (now, [row.copy() for row in rows])
    return rows


def enforce_branch(user: dict, branch_id: str) -> None:
    if user["role"] != "admin" and branch_id != user["branch_id"]:
        raise HTTPException(status_code=403, detail="Branch access denied")


def parse_count_date(value: str | None) -> date:
    if not value:
        return date.today()
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid count date") from exc


def cache_active_session(branch_id: str, session: dict | None) -> None:
    _ACTIVE_SESSION_CACHE[branch_id] = (time.time(), session.copy() if session else None)


def get_active_session(branch_id: str, *, refresh: bool = False) -> dict | None:
    cached = _ACTIVE_SESSION_CACHE.get(branch_id)
    if not refresh and cached and time.time() - cached[0] < _ACTIVE_SESSION_CACHE_TTL:
        return cached[1].copy() if cached[1] else None
    session = one("count_sessions", branch_id=f"eq.{branch_id}", status="eq.active", order="id.desc")
    cache_active_session(branch_id, session)
    return session


def ensure_inventory_schema() -> None:
    """Fail with an actionable message when Supabase still has the old schema."""
    global _SCHEMA_READY
    if _SCHEMA_READY:
        return
    try:
        select("inventory_count", select="session_id,quantity_expression", limit=1)
        select("count_sessions", select="id,count_date,status", limit=1)
    except HTTPException as exc:
        detail = str(exc.detail)
        if "does not exist" in detail or 'PGRST204' in detail or '42703' in detail:
            raise HTTPException(
                status_code=503,
                detail="Database update required: run fix_inventory_tables.sql in the Supabase SQL Editor, then refresh this page.",
            ) from exc
        raise
    _SCHEMA_READY = True


def session_for_save(branch_id: str, session_id: int | None = None) -> dict:
    if session_id:
        active = get_active_session(branch_id)
        if active and int(active["id"]) == int(session_id):
            return active
        session = one("count_sessions", id=f"eq.{session_id}", branch_id=f"eq.{branch_id}")
        if session:
            return session
    session = get_active_session(branch_id)
    if not session:
        raise HTTPException(status_code=400, detail="No active count session")
    return session


def all_items() -> list[dict]:
    global _ITEMS_CACHE
    now = time.time()
    if _ITEMS_CACHE and now - _ITEMS_CACHE[0] < _CACHE_TTL:
        return [row.copy() for row in _ITEMS_CACHE[1]]
    rows = select("items", select="code,item_name,category,unit,description,ratio", order="item_name.asc")
    _ITEMS_CACHE = (now, [row.copy() for row in rows])
    return rows


def inventory_rows(branch_id: str, session_id: int | None = None) -> list[dict]:
    cache_key = (branch_id, int(session_id) if session_id else None)
    cached = _INVENTORY_ROWS_CACHE.get(cache_key)
    if cached and time.time() - cached[0] < _INVENTORY_ROWS_CACHE_TTL:
        return [row.copy() for row in cached[1]]
    params = {"branch_id": f"eq.{branch_id}", "order": "id.desc"}
    if session_id:
        params["session_id"] = f"eq.{session_id}"
    rows = select("inventory_count", **params)
    _INVENTORY_ROWS_CACHE[cache_key] = (time.time(), [row.copy() for row in rows])
    if session_id:
        session_key = (branch_id, int(session_id))
        stale_keys = [key for key in _COUNT_ENTRY_IDS if key[:2] == session_key]
        for key in stale_keys:
            _COUNT_ENTRY_IDS.pop(key, None)
        for row in rows:
            if row.get("id") is not None and row.get("item_code") is not None:
                _COUNT_ENTRY_IDS[(branch_id, int(session_id), str(row["item_code"]))] = int(row["id"])
        _COUNT_SESSIONS_LOADED.add(session_key)
    return rows


def latest_by_item(rows: list[dict]) -> list[dict]:
    seen = set()
    latest = []
    for row in sorted(rows, key=lambda item: item.get("id") or 0, reverse=True):
        code = row.get("item_code")
        if code in seen:
            continue
        seen.add(code)
        latest.append(row)
    return latest


def item_map() -> dict[str, dict]:
    return {row["code"]: row for row in all_items()}


def inventory_status_payload(branch_id: str) -> dict:
    active_session = get_active_session(branch_id)
    total_items = len(all_items())
    if not active_session:
        last_closed = one("count_sessions", branch_id=f"eq.{branch_id}", status="eq.closed", order="id.desc")
        return {
            "active_session": None,
            "last_closed_session": last_closed,
            "total_items": total_items,
            "counted_total": 0,
            "uncounted_total": total_items,
            "counted": [],
            "uncounted": [],
        }
    counted_total = len({row["item_code"] for row in inventory_rows(branch_id, int(active_session["id"]))})
    return {
        "active_session": active_session,
        "last_closed_session": None,
        "total_items": total_items,
        "counted_total": counted_total,
        "uncounted_total": max(total_items - counted_total, 0),
    }


def counted_items_page(branch_id: str, session_id: int, page: int, page_size: int) -> dict:
    page = max(page, 1)
    page_size = min(max(page_size, 1), 50)
    items = item_map()
    latest = latest_by_item(inventory_rows(branch_id, session_id))
    merged = []
    for row in latest:
        item = items.get(row["item_code"], {})
        merged.append({**item, **row, "code": row["item_code"], "item_name": item.get("item_name", row["item_code"])})
    start = (page - 1) * page_size
    end = start + page_size
    return {
        "items": merged[start:end],
        "page": page,
        "page_size": page_size,
        "total": len(merged),
        "total_pages": max((len(merged) + page_size - 1) // page_size, 1),
    }


@app.get("/", include_in_schema=False)
def home() -> RedirectResponse:
    return RedirectResponse("/inventory", status_code=303)


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return templates.TemplateResponse(request, "login.html", {"error": None})


@app.post("/login")
def login(request: Request, username: str = Form(...), password: str = Form(...)):
    try:
        user = one("app_users", username=f"eq.{username.strip()}")
    except HTTPException:
        return templates.TemplateResponse(
            request,
            "login.html",
            {"error": "تعذر الاتصال بقاعدة بيانات Supabase. تأكد من رابط المشروع والمفتاح في ملف .env."},
            status_code=503,
        )
    if not user or not verify_password(password.strip(), user["password_hash"]):
        return templates.TemplateResponse(request, "login.html", {"error": "اسم المستخدم أو كلمة المرور غير صحيحة"}, status_code=401)
    response = RedirectResponse("/inventory", status_code=303)
    response.set_cookie(
        "session",
        create_session(int(user["id"])),
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        max_age=60 * 60 * 24 * 7,
    )
    return response


@app.post("/logout")
def logout(request: Request):
    token = request.cookies.get("session")
    clear_session(token)
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie("session")
    return response


@app.get("/inventory", response_class=HTMLResponse)
def inventory_page(request: Request):
    user = page_user(request)
    if not user:
        return RedirectResponse("/login", status_code=303)
    try:
        ensure_inventory_schema()
        active_session = get_active_session(user["branch_id"])
        items = all_items()
    except HTTPException as exc:
        return HTMLResponse(
            f"""
            <!doctype html>
            <html lang="ar" dir="rtl">
            <head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><link rel="stylesheet" href="/static/styles.css"><title>Setup needed</title></head>
            <body class="login-body">
              <main class="login-panel">
                <h1>Supabase Setup</h1>
                <div class="alert danger">{exc.detail}</div>
                <p>شغل ملف fix_inventory_tables.sql أو supabase_schema.sql في Supabase SQL Editor، وبعدها افتح الصفحة تاني.</p>
              </main>
            </body>
            </html>
            """,
            status_code=500,
        )
    categories = sorted({item["category"] for item in items if item.get("category")})
    units = sorted({item["unit"] for item in items if item.get("unit")})
    return templates.TemplateResponse(
        request,
        "inventory.html",
        {
            "user": user,
            "branches": branches_for(user),
            "active": "inventory",
            "active_session": active_session,
            "categories": categories,
            "units": units,
        },
    )


@app.get("/history", response_class=HTMLResponse)
def history_page(request: Request, branch_id: str | None = None, session_id: int | None = None):
    user = page_user(request)
    if not user:
        return RedirectResponse("/login", status_code=303)
    selected_branch = branch_id or user["branch_id"]
    enforce_branch(user, selected_branch)
    sessions = select("count_sessions", branch_id=f"eq.{selected_branch}", order="id.desc")
    counts = inventory_rows(selected_branch)
    for session in sessions:
        rows = [row for row in counts if row.get("session_id") == session["id"]]
        session["entries_count"] = len(rows)
        session["counted_items"] = len({row["item_code"] for row in rows})
    selected_session = session_id or (sessions[0]["id"] if sessions else None)
    selected_count = len({row["item_code"] for row in counts if selected_session and row.get("session_id") == selected_session})
    return templates.TemplateResponse(
        request,
        "history.html",
        {
            "user": user,
            "branches": branches_for(user),
            "active": "history",
            "selected_branch": selected_branch,
            "selected_session": selected_session,
            "sessions": sessions,
            "selected_count": selected_count,
        },
    )


@app.get("/add-item", response_class=HTMLResponse)
def add_item_page(request: Request):
    user = page_user(request)
    if not user:
        return RedirectResponse("/login", status_code=303)
    if not user["can_add_items"]:
        return RedirectResponse("/inventory", status_code=303)
    return templates.TemplateResponse(request, "add_item.html", {"user": user, "active": "add"})


@app.post("/add-item")
def add_item(code: str = Form(""), item_name: str = Form(...), category: str = Form(""), unit: str = Form(""), description: str = Form(""), ratio: float = Form(...), user: dict = Depends(require_add_item)):
    item = save_item({"code": code, "item_name": item_name, "category": category, "unit": unit, "description": description, "ratio": ratio})
    return RedirectResponse(f"/inventory?added={quote(item['code'])}", status_code=303)


def save_item(payload: dict) -> dict:
    code = str(payload.get("code") or "").strip()
    if not code:
        base = f"NEW-{datetime.now().strftime('%Y%m%d%H%M%S')}"
        code = base
        suffix = 1
        while one("items", code=f"eq.{code}"):
            suffix += 1
            code = f"{base}-{suffix}"
    item = {
        "code": code,
        "item_name": str(payload.get("item_name") or "").strip(),
        "category": str(payload.get("category") or "").strip(),
        "unit": str(payload.get("unit") or "").strip(),
        "description": str(payload.get("description") or "").strip(),
        "ratio": float(payload.get("ratio") or 1),
    }
    if not item["item_name"]:
        raise HTTPException(status_code=400, detail="Item name is required")
    upsert("items", item, "code")
    clear_master_cache()
    return item


@app.post("/api/items")
def api_add_item(payload: dict = Body(...), user: dict = Depends(require_add_item)):
    return {"ok": True, "item": save_item(payload)}


@app.get("/export", response_class=HTMLResponse)
def export_page(request: Request):
    user = page_user(request)
    if not user:
        return RedirectResponse("/login", status_code=303)
    return templates.TemplateResponse(request, "export.html", {"user": user, "branches": branches_for(user), "active": "export"})


@app.post("/export")
def export_submit(branch_id: str = Form(...), head_name: str = Form(""), nurse_name: str = Form(""), session_id: int | None = Form(None), user: dict = Depends(get_current_user)):
    enforce_branch(user, branch_id)
    branch = one("branches", branch_code=f"eq.{branch_id}")
    items = item_map()
    rows = []
    for count in latest_by_item(inventory_rows(branch_id, session_id)):
        item = items.get(count["item_code"], {})
        rows.append({**item, **count, "code": count["item_code"], "item_name": item.get("item_name", count["item_code"])})
    export_date = date.today()
    if session_id:
        session = one("count_sessions", id=f"eq.{session_id}", branch_id=f"eq.{branch_id}")
        if session and session.get("count_date"):
            export_date = parse_count_date(session["count_date"])
    counted_codes = {row["code"] for row in rows}
    uncounted_rows = [item for item in items.values() if session_id and item["code"] not in counted_codes]
    path = export_stock_form(rows, branch_id, (branch or {}).get("branch_name", branch_id), head_name, nurse_name, export_date, uncounted_rows=uncounted_rows)
    return FileResponse(path, filename=path.name, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.get("/admin", response_class=HTMLResponse)
def admin_page(request: Request):
    user = page_user(request)
    if not user:
        return RedirectResponse("/login", status_code=303)
    if user["role"] != "admin":
        return RedirectResponse("/inventory", status_code=303)
    users = select("app_users", order="username.asc")
    branches = branches_for(user)
    branch_names = {branch["branch_code"]: branch["branch_name"] for branch in branches}
    for row in users:
        row["branch_name"] = branch_names.get(row.get("branch_id"))
        row["can_add_items"] = bool(row.get("can_add_items"))
    return templates.TemplateResponse(
        request,
        "admin.html",
        {
            "user": user,
            "users": users,
            "branches": branches,
            "active": "admin",
            "imported": request.query_params.get("imported"),
            "import_error": request.query_params.get("import_error"),
            "user_created": request.query_params.get("user_created"),
            "user_error": request.query_params.get("user_error"),
        },
    )


@app.post("/admin/import-excel")
async def admin_import_excel(excel_file: UploadFile = File(...), user: dict = Depends(require_admin)):
    filename = excel_file.filename or ""
    if not filename.lower().endswith(".xlsx"):
        return RedirectResponse("/admin?import_error=Only%20.xlsx%20files%20are%20allowed", status_code=303)
    workbook = BytesIO(await excel_file.read())
    try:
        branches = read_branches_from_workbook(workbook)
        items = read_items_from_workbook(workbook)
    except Exception as exc:
        return RedirectResponse(f"/admin?import_error={quote(str(exc))}", status_code=303)
    upsert_master_data(branches, items)
    return RedirectResponse(f"/admin?imported={len(items)}", status_code=303)


@app.get("/admin/import-excel", include_in_schema=False)
def admin_import_excel_redirect():
    return RedirectResponse("/admin", status_code=303)


@app.post("/admin/users")
def admin_create_user(username: str = Form(...), password: str = Form(...), branch_id: str = Form(...), role: str = Form("normal"), can_add_items: str | None = Form(None), user: dict = Depends(require_admin)):
    username = username.strip()
    password = password.strip()
    if not username or not password:
        return RedirectResponse("/admin?user_error=Username%20and%20password%20are%20required", status_code=303)
    if one("app_users", username=f"eq.{username}"):
        return RedirectResponse("/admin?user_error=Username%20already%20exists", status_code=303)
    insert(
        "app_users",
        {
            "username": username,
            "password_hash": hash_password(password),
            "branch_id": branch_id,
            "role": role if role in ("admin", "normal") else "normal",
            "can_add_items": bool(can_add_items),
        },
        returning=False,
    )
    clear_auth_cache()
    return RedirectResponse(f"/admin?user_created={quote(username)}", status_code=303)


@app.get("/admin/users", include_in_schema=False)
def admin_users_redirect():
    return RedirectResponse("/admin", status_code=303)


@app.post("/admin/users/{user_id}")
def admin_update_user(user_id: int, branch_id: str = Form(...), role: str = Form(...), can_add_items: str | None = Form(None), user: dict = Depends(require_admin)):
    update("app_users", {"id": user_id}, {"branch_id": branch_id, "role": role, "can_add_items": bool(can_add_items)}, returning=False)
    clear_auth_cache()
    return RedirectResponse("/admin", status_code=303)


@app.get("/api/items/search")
def search_items(q: str = Query("", min_length=0), user: dict = Depends(get_current_user)):
    q = q.strip().lower()
    if not q:
        rows = all_items()[:12]
    else:
        rows = [
            item for item in all_items()
            if q in str(item.get("code", "")).lower()
            or q in str(item.get("item_name", "")).lower()
            or q in str(item.get("category", "")).lower()
        ][:12]
    return {"items": rows, "can_add_items": user["can_add_items"]}


@app.get("/api/items/offline")
def offline_items(user: dict = Depends(get_current_user)):
    return {"items": all_items(), "can_add_items": user["can_add_items"]}


@app.get("/api/inventory/status")
def inventory_status(branch_id: str = Query(...), user: dict = Depends(get_current_user)):
    enforce_branch(user, branch_id)
    ensure_inventory_schema()
    return inventory_status_payload(branch_id)


@app.get("/api/inventory/counted")
def inventory_counted(branch_id: str = Query(...), session_id: int = Query(...), page: int = Query(1), page_size: int = Query(20), user: dict = Depends(get_current_user)):
    enforce_branch(user, branch_id)
    return counted_items_page(branch_id, session_id, page, page_size)


@app.get("/api/inventory/item-state")
def inventory_item_state(branch_id: str = Query(...), session_id: int = Query(...), item_code: str = Query(...), user: dict = Depends(get_current_user)):
    enforce_branch(user, branch_id)
    ensure_inventory_schema()
    row = one("inventory_count", branch_id=f"eq.{branch_id}", session_id=f"eq.{session_id}", item_code=f"eq.{item_code}", order="id.desc")
    return {"counted": bool(row), "entry": row}


@app.post("/api/sessions")
def create_count_session(payload: dict = Body(...), user: dict = Depends(get_current_user)):
    branch_id = payload.get("branch_id")
    enforce_branch(user, branch_id)
    ensure_inventory_schema()
    if get_active_session(branch_id, refresh=True):
        raise HTTPException(status_code=400, detail="There is already an active count")
    session = insert(
        "count_sessions",
        {
            "branch_id": branch_id,
            "name": str(payload.get("name") or f"Count {datetime.now().strftime('%Y-%m-%d %H:%M')}").strip(),
            "count_date": parse_count_date(payload.get("count_date")).isoformat(),
            "status": "active",
        },
    )
    cache_active_session(branch_id, session)
    return {"ok": True, "session": session}


@app.post("/api/sessions/close")
def close_count_session(payload: dict = Body(...), user: dict = Depends(get_current_user)):
    branch_id = payload.get("branch_id")
    enforce_branch(user, branch_id)
    session_id = payload.get("session_id")
    rows = update("count_sessions", {"id": session_id, "branch_id": branch_id}, {"status": "closed", "closed_at": datetime.utcnow().isoformat()}, returning=True)
    if not rows:
        raise HTTPException(status_code=404, detail="Active count not found")
    cache_active_session(branch_id, None)
    return {"ok": True}


@app.post("/api/inventory")
def save_inventory(payload: dict = Body(...), user: dict = Depends(get_current_user)):
    branch_id = payload.get("branch_id")
    enforce_branch(user, branch_id)
    ensure_inventory_schema()
    item_code = str(payload.get("item_code", "")).strip()
    try:
        last_quantity = parse_quantity(payload.get("last_quantity_expression", payload.get("last_quantity")))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    count_session = session_for_save(branch_id, payload.get("session_id"))
    item = next((row for row in all_items() if str(row.get("code")) == item_code), None)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    count_session_id = int(count_session["id"])
    entry_key = (branch_id, count_session_id, item_code)
    existing_id = _COUNT_ENTRY_IDS.get(entry_key)
    existing = {"id": existing_id} if existing_id is not None else None
    if existing is None and (branch_id, count_session_id) not in _COUNT_SESSIONS_LOADED:
        existing = one("inventory_count", session_id=f"eq.{count_session_id}", branch_id=f"eq.{branch_id}", item_code=f"eq.{item_code}", order="id.desc")
        if existing and existing.get("id") is not None:
            _COUNT_ENTRY_IDS[entry_key] = int(existing["id"])
    values = {
        "session_id": count_session["id"],
        "branch_id": branch_id,
        "item_code": item_code,
        "last_quantity": last_quantity,
        "quantity_expression": str(payload.get("last_quantity_expression") or payload.get("last_quantity") or ""),
        "note": payload.get("note") or "",
        "expiration_date": payload.get("expiration_date") or None,
        "ratio_snapshot": item["ratio"],
    }
    if existing:
        update("inventory_count", {"id": existing["id"]}, values, returning=False)
    else:
        inserted = insert("inventory_count", values)
        if inserted and inserted.get("id") is not None:
            _COUNT_ENTRY_IDS[entry_key] = int(inserted["id"])
        _COUNT_SESSIONS_LOADED.add((branch_id, count_session_id))
    _INVENTORY_ROWS_CACHE.pop((branch_id, count_session_id), None)
    _INVENTORY_ROWS_CACHE.pop((branch_id, None), None)
    return JSONResponse({"ok": True})


@app.get("/api/session")
def session(user: dict = Depends(get_current_user)):
    return {"user": {key: user[key] for key in ("id", "username", "branch_id", "role", "can_add_items", "branch_name")}}
