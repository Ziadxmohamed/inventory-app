# Inventory Counting App

FastAPI implementation of `inventory_app_prompt.md`.

## Run

```powershell
.\run_server.ps1
```

Open `http://127.0.0.1:8000`.

Users are stored in Supabase `app_users`. Create the first admin from the Supabase SQL Editor.

The app seeds branches and items from `جرد المقطم 6.xlsx` on startup, saves local counts in `data/inventory.db`, and exports Excel files using the original workbook as the visual template.

Quantity supports quick math in the field, for example `1+1`, `2*2`, `10/4`, or `(1+2)*3`. The computed result is what gets saved and exported.

## Supabase

`supabase_schema.sql` contains the production tables, trigram indexes, and RLS policy sketch. The local app uses SQLite so it can run immediately without Supabase credentials.

For Supabase credentials, copy `.env.example` to `.env` and fill:

```powershell
Copy-Item .env.example .env
notepad .env
```

Keep the secret key backend-only. Do not put it in frontend JavaScript.

After running `supabase_schema.sql` in Supabase, upload the Excel master data:

```powershell
python scripts\seed_supabase.py
```

That imports:

- Branches from the `Location ID` sheet.
- Items from the `Stock Form` sheet.

The FastAPI app is still using local SQLite unless it is switched to a Supabase data adapter. The Supabase seed script prepares the remote database data.

## Free cloud deployment

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/Ziadxmohamed/inventory-app)

The included `Dockerfile` can be deployed as a web service on Koyeb or Render.

Set these secrets in the hosting dashboard instead of uploading `.env`:

- `SUPABASE_URL`
- `SUPABASE_SECRET_KEY`

The container listens on the platform-provided `PORT` and starts with:

```text
uvicorn app.main:app --host 0.0.0.0 --port $PORT
```
