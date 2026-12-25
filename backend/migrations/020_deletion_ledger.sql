CREATE TABLE public.customer_deletion_checkpoint (
    singleton BOOLEAN PRIMARY KEY CHECK (singleton),
    sequence BIGINT NOT NULL CHECK (sequence >= 0),
    digest TEXT NOT NULL CHECK (digest ~ '^[0-9a-f]{64}$'),
    legacy_unverified BOOLEAN NOT NULL
);

INSERT INTO public.customer_deletion_checkpoint VALUES (
    TRUE, 0, repeat('0', 64), EXISTS (SELECT 1 FROM public.customer_deletion_audit)
);

DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'leia_app') THEN
        GRANT SELECT, UPDATE (sequence, digest) ON public.customer_deletion_checkpoint TO leia_app;
    END IF;
END $$;
