-- Agent CRM: admin availability changes (available, sold, withdrawn) in the
-- lifecycle audit trail from 017. Additive: two nullable columns, a wider
-- action check and one partial unique index. Existing 'reopened' rows are
-- unaffected.

ALTER TABLE public.property_lifecycle_events
    ADD COLUMN IF NOT EXISTS from_availability TEXT,
    ADD COLUMN IF NOT EXISTS to_availability TEXT;

DO $$ BEGIN
    ALTER TABLE public.property_lifecycle_events
        DROP CONSTRAINT IF EXISTS property_lifecycle_events_action_check;
    ALTER TABLE public.property_lifecycle_events
        ADD CONSTRAINT property_lifecycle_events_action_check
        CHECK (action IN ('reopened', 'availability_changed'));
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                   WHERE conname = 'property_lifecycle_events_availability_values') THEN
        ALTER TABLE public.property_lifecycle_events
            ADD CONSTRAINT property_lifecycle_events_availability_values CHECK (
                action <> 'availability_changed' OR (
                    from_availability IN ('available', 'sold', 'withdrawn')
                    AND to_availability IN ('available', 'sold', 'withdrawn')
                    AND from_availability <> to_availability));
    END IF;
END $$;

-- One availability change per listing version: makes a repeated request detectable.
CREATE UNIQUE INDEX IF NOT EXISTS property_lifecycle_events_availability_once
    ON public.property_lifecycle_events (property_id, from_version)
    WHERE action = 'availability_changed';
