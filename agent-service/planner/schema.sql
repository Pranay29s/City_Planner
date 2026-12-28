-- Every data table carries `source` and `is_synthetic`, so sample data can never pass as real data.
CREATE TABLE IF NOT EXISTS places (
  place_id text PRIMARY KEY, name text NOT NULL, kind text NOT NULL, county text NOT NULL, state text NOT NULL,
  zip_codes text NOT NULL, has_data boolean NOT NULL, source text NOT NULL, is_synthetic boolean NOT NULL);
CREATE TABLE IF NOT EXISTS population (
  place_id text REFERENCES places, year int, sex text, age_group text, count int NOT NULL,
  source text NOT NULL, is_synthetic boolean NOT NULL, PRIMARY KEY (place_id, year, sex, age_group));
CREATE TABLE IF NOT EXISTS vital_events (
  place_id text REFERENCES places, year int, event text, sex text, age_group text, count int NOT NULL,
  source text NOT NULL, is_synthetic boolean NOT NULL, PRIMARY KEY (place_id, year, event, sex, age_group));
CREATE TABLE IF NOT EXISTS migration (
  place_id text REFERENCES places, year int, age_group text, net_moves numeric(8,2) NOT NULL,
  source text NOT NULL, is_synthetic boolean NOT NULL, PRIMARY KEY (place_id, year, age_group));
CREATE TABLE IF NOT EXISTS community_metrics (
  place_id text REFERENCES places, year int, metric text, value numeric NOT NULL, unit text NOT NULL,
  source text NOT NULL, is_synthetic boolean NOT NULL, PRIMARY KEY (place_id, year, metric));
CREATE TABLE IF NOT EXISTS school_enrollment (
  place_id text REFERENCES places, year int, grade int, students int NOT NULL,
  source text NOT NULL, is_synthetic boolean NOT NULL, PRIMARY KEY (place_id, year, grade));
CREATE TABLE IF NOT EXISTS assets (
  place_id text REFERENCES places, asset_id text PRIMARY KEY, asset_type text NOT NULL, name text NOT NULL, zone text NOT NULL,
  install_year int NOT NULL, expected_life int NOT NULL, condition numeric, condition_year int,
  quantity numeric NOT NULL, unit text NOT NULL, capacity numeric, replacement_cost numeric NOT NULL,
  people_served int NOT NULL, responsible_body text NOT NULL, source text NOT NULL, is_synthetic boolean NOT NULL);
CREATE TABLE IF NOT EXISTS service_usage (
  place_id text REFERENCES places, month date, metric text, value numeric NOT NULL, unit text NOT NULL,
  source text NOT NULL, is_synthetic boolean NOT NULL, PRIMARY KEY (place_id, month, metric));
CREATE TABLE IF NOT EXISTS hazard_events (
  place_id text REFERENCES places, event_id text PRIMARY KEY, event_date date NOT NULL, kind text NOT NULL, zone text NOT NULL,
  damage_cost numeric NOT NULL, homes_affected int NOT NULL, source text NOT NULL, is_synthetic boolean NOT NULL);
CREATE TABLE IF NOT EXISTS budget (
  place_id text REFERENCES places, year int, category text, flow text NOT NULL, amount numeric NOT NULL,
  source text NOT NULL, is_synthetic boolean NOT NULL, PRIMARY KEY (place_id, year, category));
CREATE TABLE IF NOT EXISTS planning_standards (
  standard text PRIMARY KEY, value numeric NOT NULL, unit text NOT NULL, note text NOT NULL,
  source text NOT NULL, is_synthetic boolean NOT NULL);

CREATE TABLE IF NOT EXISTS reports (
  report_id uuid PRIMARY KEY, place_id text NOT NULL REFERENCES places, status text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz, body jsonb, error text);
-- The report with the person's changes applied. Empty when there are none.
ALTER TABLE reports ADD COLUMN IF NOT EXISTS revised jsonb;
CREATE TABLE IF NOT EXISTS report_events (
  id bigserial PRIMARY KEY, report_id uuid NOT NULL REFERENCES reports, step text NOT NULL, detail text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now());
