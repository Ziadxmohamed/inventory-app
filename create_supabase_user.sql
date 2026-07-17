-- Run this in Supabase SQL Editor after running supabase_schema.sql.
-- Change the three values in the params CTE, then press Run.

WITH params AS (
  SELECT
    'CHANGE_USERNAME'::text AS username,
    'CHANGE_PASSWORD'::text AS plain_password,
    'MOK/Stock'::text AS branch_id,
    'admin'::text AS role,
    true::boolean AS can_add_items
)
INSERT INTO app_users (username, password_hash, branch_id, role, can_add_items)
SELECT
  username,
  crypt(plain_password, gen_salt('bf')),
  branch_id,
  role,
  can_add_items
FROM params
ON CONFLICT (username) DO UPDATE SET
  password_hash = EXCLUDED.password_hash,
  branch_id = EXCLUDED.branch_id,
  role = EXCLUDED.role,
  can_add_items = EXCLUDED.can_add_items;
