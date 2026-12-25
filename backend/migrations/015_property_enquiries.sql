CREATE TABLE public.property_enquiries (
    id UUID PRIMARY KEY,
    property_id UUID NOT NULL REFERENCES public.properties(id) ON DELETE RESTRICT,
    customer_name VARCHAR(100) NOT NULL CHECK (char_length(btrim(customer_name)) >= 2),
    phone VARCHAR(16) NOT NULL CHECK (phone ~ '^\+[1-9][0-9]{7,14}$'),
    email VARCHAR(254),
    preferred_contact_time VARCHAR(100),
    message VARCHAR(500),
    consented_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX property_enquiries_property_recent
    ON public.property_enquiries (property_id, created_at DESC, id DESC);
CREATE INDEX property_enquiries_phone_recent
    ON public.property_enquiries (property_id, phone, created_at DESC);

DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'leia_app') THEN
        GRANT SELECT, INSERT ON public.property_enquiries TO leia_app;
    END IF;
END $$;
