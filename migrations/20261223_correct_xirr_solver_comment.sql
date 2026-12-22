BEGIN;

COMMENT ON FUNCTION public.calculate_xirr_from_cash_flows(date[], numeric[])
IS 'Newton-Raphson XIRR solver for explicitly supplied cash flows; shared by live valuation and historical account/classification XIRR calculations.';

COMMIT;
