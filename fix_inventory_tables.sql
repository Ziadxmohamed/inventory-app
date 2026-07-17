-- Run this in Supabase SQL Editor if /inventory says count_sessions is missing.
-- It creates the count session and inventory count tables used by the app.

CREATE TABLE IF NOT EXISTS count_sessions (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  local_id bigint UNIQUE,
  branch_id text REFERENCES branches(branch_code),
  name text NOT NULL,
  count_date date NOT NULL DEFAULT CURRENT_DATE,
  status text CHECK (status IN ('active','closed')) DEFAULT 'active',
  created_at timestamptz DEFAULT now(),
  closed_at timestamptz
);

CREATE TABLE IF NOT EXISTS inventory_count (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  local_id bigint UNIQUE,
  session_id bigint REFERENCES count_sessions(id),
  branch_id text REFERENCES branches(branch_code),
  item_code text REFERENCES items(code),
  last_quantity numeric,
  quantity_expression text,
  note text,
  expiration_date date,
  ratio_snapshot numeric,
  created_at timestamptz DEFAULT now()
);

ALTER TABLE count_sessions
  ADD COLUMN IF NOT EXISTS local_id bigint UNIQUE;
ALTER TABLE count_sessions
  ADD COLUMN IF NOT EXISTS count_date date NOT NULL DEFAULT CURRENT_DATE;

ALTER TABLE inventory_count
  ADD COLUMN IF NOT EXISTS local_id bigint UNIQUE;
ALTER TABLE inventory_count
  ADD COLUMN IF NOT EXISTS session_id bigint REFERENCES count_sessions(id);
ALTER TABLE inventory_count
  ADD COLUMN IF NOT EXISTS quantity_expression text;

CREATE INDEX IF NOT EXISTS inventory_count_branch_idx ON inventory_count(branch_id);
CREATE INDEX IF NOT EXISTS inventory_count_session_idx ON inventory_count(session_id);
CREATE INDEX IF NOT EXISTS count_sessions_branch_idx ON count_sessions(branch_id, status);
CREATE INDEX IF NOT EXISTS count_sessions_local_id_idx ON count_sessions(local_id);
CREATE INDEX IF NOT EXISTS inventory_count_local_id_idx ON inventory_count(local_id);

ALTER TABLE inventory_count ENABLE ROW LEVEL SECURITY;
ALTER TABLE count_sessions ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS inventory_count_service_all ON inventory_count;
CREATE POLICY inventory_count_service_all ON inventory_count
  FOR ALL
  USING (true)
  WITH CHECK (true);

DROP POLICY IF EXISTS count_sessions_service_all ON count_sessions;
CREATE POLICY count_sessions_service_all ON count_sessions
  FOR ALL
  USING (true)
  WITH CHECK (true);

NOTIFY pgrst, 'reload schema';
