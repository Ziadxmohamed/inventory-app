CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS branches (
  branch_code text PRIMARY KEY,
  branch_name text NOT NULL
);

CREATE TABLE IF NOT EXISTS items (
  code text PRIMARY KEY,
  item_name text NOT NULL,
  category text,
  unit text,
  description text,
  ratio numeric NOT NULL,
  created_by uuid REFERENCES auth.users,
  created_at timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS profiles (
  id uuid PRIMARY KEY REFERENCES auth.users,
  username text UNIQUE NOT NULL,
  branch_id text REFERENCES branches(branch_code),
  role text CHECK (role IN ('admin','normal')) DEFAULT 'normal',
  can_add_items boolean DEFAULT false
);

CREATE TABLE IF NOT EXISTS app_users (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  username text UNIQUE NOT NULL,
  password_hash text NOT NULL,
  branch_id text REFERENCES branches(branch_code),
  role text CHECK (role IN ('admin','normal')) DEFAULT 'normal',
  can_add_items boolean DEFAULT false,
  created_at timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS inventory_count (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  local_id bigint UNIQUE,
  session_id bigint,
  branch_id text REFERENCES branches(branch_code),
  item_code text REFERENCES items(code),
  last_quantity numeric,
  quantity_expression text,
  note text,
  expiration_date date,
  ratio_snapshot numeric,
  user_id uuid REFERENCES auth.users,
  created_at timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS count_sessions (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  local_id bigint UNIQUE,
  branch_id text REFERENCES branches(branch_code),
  name text NOT NULL,
  count_date date NOT NULL DEFAULT CURRENT_DATE,
  status text CHECK (status IN ('active','closed')) DEFAULT 'active',
  created_by uuid REFERENCES auth.users,
  created_at timestamptz DEFAULT now(),
  closed_at timestamptz
);

ALTER TABLE inventory_count
  ADD COLUMN IF NOT EXISTS session_id bigint REFERENCES count_sessions(id);
ALTER TABLE inventory_count
  ADD COLUMN IF NOT EXISTS quantity_expression text;
ALTER TABLE inventory_count
  ADD COLUMN IF NOT EXISTS local_id bigint UNIQUE;
ALTER TABLE count_sessions
  ADD COLUMN IF NOT EXISTS count_date date NOT NULL DEFAULT CURRENT_DATE;
ALTER TABLE count_sessions
  ADD COLUMN IF NOT EXISTS local_id bigint UNIQUE;

CREATE INDEX IF NOT EXISTS items_code_trgm ON items USING gin (code gin_trgm_ops);
CREATE INDEX IF NOT EXISTS items_name_trgm ON items USING gin (item_name gin_trgm_ops);
CREATE INDEX IF NOT EXISTS inventory_count_branch_idx ON inventory_count(branch_id);
CREATE INDEX IF NOT EXISTS inventory_count_session_idx ON inventory_count(session_id);
CREATE INDEX IF NOT EXISTS count_sessions_branch_idx ON count_sessions(branch_id, status);
CREATE INDEX IF NOT EXISTS count_sessions_local_id_idx ON count_sessions(local_id);
CREATE INDEX IF NOT EXISTS inventory_count_local_id_idx ON inventory_count(local_id);

ALTER TABLE inventory_count ENABLE ROW LEVEL SECURITY;
ALTER TABLE items ENABLE ROW LEVEL SECURITY;
ALTER TABLE profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE branches ENABLE ROW LEVEL SECURITY;
ALTER TABLE count_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE app_users ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS branch_isolation ON inventory_count;
CREATE POLICY branch_isolation ON inventory_count
  FOR ALL
  USING (
    branch_id = (SELECT branch_id FROM profiles WHERE id = auth.uid())
    OR (SELECT role FROM profiles WHERE id = auth.uid()) = 'admin'
  )
  WITH CHECK (
    branch_id = (SELECT branch_id FROM profiles WHERE id = auth.uid())
    OR (SELECT role FROM profiles WHERE id = auth.uid()) = 'admin'
  );

DROP POLICY IF EXISTS items_read_all ON items;
CREATE POLICY items_read_all ON items FOR SELECT USING (true);

DROP POLICY IF EXISTS items_insert_trusted ON items;
CREATE POLICY items_insert_trusted ON items
  FOR INSERT
  WITH CHECK ((SELECT can_add_items FROM profiles WHERE id = auth.uid()) = true);

DROP POLICY IF EXISTS profiles_self_or_admin ON profiles;
CREATE POLICY profiles_self_or_admin ON profiles
  FOR SELECT
  USING (id = auth.uid() OR (SELECT role FROM profiles WHERE id = auth.uid()) = 'admin');

DROP POLICY IF EXISTS branches_read_all ON branches;
CREATE POLICY branches_read_all ON branches FOR SELECT USING (true);

DROP POLICY IF EXISTS count_sessions_branch_isolation ON count_sessions;
CREATE POLICY count_sessions_branch_isolation ON count_sessions
  FOR ALL
  USING (
    branch_id = (SELECT branch_id FROM profiles WHERE id = auth.uid())
    OR (SELECT role FROM profiles WHERE id = auth.uid()) = 'admin'
  )
  WITH CHECK (
    branch_id = (SELECT branch_id FROM profiles WHERE id = auth.uid())
    OR (SELECT role FROM profiles WHERE id = auth.uid()) = 'admin'
  );

DROP POLICY IF EXISTS app_users_service_only ON app_users;
CREATE POLICY app_users_service_only ON app_users
  FOR ALL
  USING (true)
  WITH CHECK (true);

NOTIFY pgrst, 'reload schema';
