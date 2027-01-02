-- Digital Studio: an admin confirms that one approved listing version is a real
-- property with authentic footage and checked facts. Without an active row no
-- reel of that version is publishable. Additive only.
--
-- A new listing version needs a new confirmation. If the admin's account is
-- deleted the confirmation goes with it, so the listing is unverified again.

CREATE TABLE IF NOT EXISTS public.studio_listing_verifications (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    property_id UUID NOT NULL REFERENCES public.properties(id) ON DELETE CASCADE,
    property_version INTEGER NOT NULL CHECK (property_version >= 1),
    evidence TEXT NOT NULL CHECK (evidence IN ('site_visit', 'owner_documents', 'site_visit_and_documents')),
    verified_by UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    verified_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    revoked_at TIMESTAMPTZ,
    revoked_by UUID REFERENCES public.users(id) ON DELETE SET NULL
);

-- One active confirmation per listing version. Withdrawn ones stay as history.
CREATE UNIQUE INDEX IF NOT EXISTS studio_listing_verifications_active
    ON public.studio_listing_verifications (property_id, property_version)
    WHERE revoked_at IS NULL;

DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'leia_app') THEN
        GRANT SELECT, INSERT, UPDATE ON public.studio_listing_verifications TO leia_app;
    END IF;
END $$;
