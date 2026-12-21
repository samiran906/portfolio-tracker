-- Shared cooldown state for dashboard-triggered quote refreshes.
-- The advisory lock itself is session-scoped and needs no table row.

BEGIN;

CREATE TABLE IF NOT EXISTS public.market_data_refresh_state (
    refresh_key TEXT PRIMARY KEY,
    last_completed_at TIMESTAMPTZ
);

GRANT SELECT, INSERT, UPDATE
ON public.market_data_refresh_state
TO portfolio_api;

COMMIT;
