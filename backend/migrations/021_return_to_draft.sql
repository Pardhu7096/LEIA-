-- Agent CRM: an admin returns a submitted listing to its agent for corrections.
-- Extends the lifecycle audit trail from 017 and 018. Additive: a wider action
-- check and one partial unique index. Existing rows are unaffected.

ALTER TABLE public.property_lifecycle_events
    DROP CONSTRAINT IF EXISTS property_lifecycle_events_action_check;
ALTER TABLE public.property_lifecycle_events
    ADD CONSTRAINT property_lifecycle_events_action_check
    CHECK (action IN ('reopened', 'availability_changed', 'returned'));

-- One return per submitted version: makes a repeated request detectable.
CREATE UNIQUE INDEX IF NOT EXISTS property_lifecycle_events_return_once
    ON public.property_lifecycle_events (property_id, from_version)
    WHERE action = 'returned';
