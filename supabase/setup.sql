-- GradConnect SA setup for the existing opportunities table.
-- This script is idempotent; it does not delete opportunity data.

ALTER TABLE public.opportunities
  ADD COLUMN IF NOT EXISTS source_category text DEFAULT 'unclassified';

ALTER TABLE public.opportunities
  ADD COLUMN IF NOT EXISTS dedup_key text;

CREATE UNIQUE INDEX IF NOT EXISTS opportunities_dedup_key_uidx
  ON public.opportunities (dedup_key)
  WHERE dedup_key IS NOT NULL;

CREATE INDEX IF NOT EXISTS opportunities_status_idx
  ON public.opportunities (status);

CREATE INDEX IF NOT EXISTS opportunities_closing_date_idx
  ON public.opportunities (closing_date);

ALTER TABLE public.opportunities ENABLE ROW LEVEL SECURITY;

REVOKE ALL PRIVILEGES
  ON TABLE public.opportunities
  FROM PUBLIC, anon, authenticated;

GRANT USAGE ON SCHEMA public TO anon, authenticated, service_role;
GRANT SELECT ON TABLE public.opportunities TO anon, authenticated;
GRANT ALL PRIVILEGES ON TABLE public.opportunities TO service_role;

DROP POLICY IF EXISTS "Public can view approved opportunities"
  ON public.opportunities;

CREATE POLICY "Public can view approved opportunities"
  ON public.opportunities
  FOR SELECT
  TO anon, authenticated
  USING (status = 'published' AND is_active = true);

CREATE OR REPLACE FUNCTION public.update_opportunity_timestamp()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
  NEW.updated_at = now();
  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS opportunity_timestamp_trigger
  ON public.opportunities;

CREATE TRIGGER opportunity_timestamp_trigger
  BEFORE UPDATE ON public.opportunities
  FOR EACH ROW
  EXECUTE FUNCTION public.update_opportunity_timestamp();
