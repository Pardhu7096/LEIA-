-- Agent CRM: audit trail for admin lifecycle actions on listings. Additive only.
--
-- First action: an admin reopens an approved listing as a draft for edits
-- (new photos, walkthrough, facts or price). One row per reopen, with actor,
-- reason and the version change. The partial unique index allows one reopen
-- per approved version, which also makes a repeated request detectable.

CREATE TABLE IF NOT EXISTS public.property_lifecycle_events (
    id UUID PRIMARY KEY,
    property_id UUID NOT NULL REFERENCES public.properties(id) ON DELETE CASCADE,
    action TEXT NOT NULL CHECK (action IN ('reopened')),
    from_status TEXT NOT NULL,
    to_status TEXT NOT NULL,
    from_version INTEGER NOT NULL CHECK (from_version >= 1),
    to_version INTEGER NOT NULL,
    actor_id UUID REFERENCES public.users(id) ON DELETE SET NULL,
    reason TEXT NOT NULL CHECK (char_length(btrim(reason)) BETWEEN 3 AND 500),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT property_lifecycle_events_version_forward CHECK (to_version > from_version)
);

CREATE UNIQUE INDEX IF NOT EXISTS property_lifecycle_events_reopen_once
    ON public.property_lifecycle_events (property_id, from_version)
    WHERE action = 'reopened';
CREATE INDEX IF NOT EXISTS property_lifecycle_events_property_recent
    ON public.property_lifecycle_events (property_id, created_at DESC);

DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'leia_app') THEN
        GRANT SELECT, INSERT ON public.property_lifecycle_events TO leia_app;
    END IF;
END $$;
