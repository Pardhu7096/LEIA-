ALTER TABLE public.users ADD COLUMN account_deleted_at TIMESTAMPTZ;

CREATE TABLE public.customer_deletion_audit (
    receipt_hash TEXT PRIMARY KEY CHECK (receipt_hash ~ '^[0-9a-f]{64}$'),
    account_id UUID NOT NULL,
    completed_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX customer_deletion_completed_idx ON public.customer_deletion_audit (completed_at);

-- Requests authorized immediately before erasure must not create new data
-- for a retained, anonymized business reference after the deletion commits.
CREATE FUNCTION public.require_active_account_owner()
RETURNS TRIGGER LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    PERFORM 1 FROM public.users WHERE id = NEW.user_id AND account_deleted_at IS NULL FOR KEY SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Account is unavailable' USING ERRCODE = '23503';
    END IF;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.require_active_account_owner() FROM PUBLIC;
CREATE TRIGGER enforce_active_conversation_owner BEFORE INSERT OR UPDATE OF user_id ON public.conversations
FOR EACH ROW EXECUTE FUNCTION public.require_active_account_owner();

-- The API verifies the password before invoking this function. Recheck the
-- observed credential and role under the same lock that protects erasure.
CREATE FUNCTION public.erase_customer_account(target UUID, expected_hash TEXT, receipt TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    preserved_constraint TEXT;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended('leia-account:' || target::text, 0));
    PERFORM 1 FROM public.users
    WHERE id = target AND role = 'customer' AND account_deleted_at IS NULL
      AND password_hash = expected_hash
    FOR UPDATE;
    IF NOT FOUND THEN RETURN FALSE; END IF;

    INSERT INTO public.customer_deletion_audit (receipt_hash, account_id)
    VALUES (receipt, target) ON CONFLICT DO NOTHING;
    IF NOT FOUND THEN RETURN FALSE; END IF;

    DELETE FROM public.auth_sessions WHERE user_id = target;
    DELETE FROM public.conversations WHERE user_id = target;

    BEGIN
        DELETE FROM public.users WHERE id = target;
    EXCEPTION WHEN foreign_key_violation THEN
        GET STACKED DIAGNOSTICS preserved_constraint = CONSTRAINT_NAME;
        IF preserved_constraint NOT IN (
            'properties_created_by_fkey', 'properties_reviewed_by_fkey',
            'properties_rera_verified_by_fkey', 'builders_created_by_fkey',
            'studio_walkthroughs_uploaded_by_fkey', 'users_studio_phone_verified_by_fkey'
        ) THEN
            RAISE;
        END IF;
        -- Keep only the attribution required by existing business records.
        UPDATE public.users
        SET name = 'Deleted customer', email = 'deleted+' || target || '@example.invalid',
            password_hash = '', account_deleted_at = CURRENT_TIMESTAMP,
            studio_phone = NULL, studio_phone_verified_at = NULL, studio_phone_verified_by = NULL
        WHERE id = target;
    END;

    RETURN TRUE;
END;
$$;

REVOKE ALL ON FUNCTION public.erase_customer_account(UUID, TEXT, TEXT) FROM PUBLIC;
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'leia_app') THEN
        GRANT EXECUTE ON FUNCTION public.erase_customer_account(UUID, TEXT, TEXT) TO leia_app;
        GRANT SELECT (receipt_hash, completed_at) ON public.customer_deletion_audit TO leia_app;
    END IF;
END $$;
