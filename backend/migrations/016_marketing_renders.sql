-- Digital Studio: render attempts, review and private outputs. Additive only.
--
-- Each worker claim creates one marketing_renders row. Its id is the attempt id
-- and the fence: heartbeat and completion only succeed while
-- marketing_jobs.current_attempt_id equals it and the lease is unexpired.
-- A render's object key is unique per attempt, so retries never overwrite.
-- At most one render is the current approved output per listing version.

ALTER TABLE public.marketing_jobs ADD COLUMN IF NOT EXISTS current_attempt_id UUID;

CREATE TABLE IF NOT EXISTS public.marketing_renders (
    id UUID PRIMARY KEY,
    job_id UUID NOT NULL REFERENCES public.marketing_jobs(id) ON DELETE CASCADE,
    property_id UUID NOT NULL REFERENCES public.properties(id) ON DELETE CASCADE,
    property_version INTEGER NOT NULL CHECK (property_version >= 1),
    attempt_no INTEGER NOT NULL CHECK (attempt_no >= 1),
    worker_id TEXT NOT NULL CHECK (char_length(worker_id) BETWEEN 1 AND 100),
    status TEXT NOT NULL DEFAULT 'running'
        CHECK (status IN ('running', 'succeeded', 'failed', 'abandoned')),
    review_status TEXT
        CHECK (review_status IN ('pending_review', 'approved', 'rejected', 'superseded')),
    object_key TEXT UNIQUE CHECK (char_length(object_key) <= 300),
    captions_key TEXT CHECK (char_length(captions_key) <= 300),
    bytes BIGINT CHECK (bytes > 0),
    sha256 TEXT CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    input_fingerprint TEXT CHECK (input_fingerprint ~ '^[0-9a-f]{64}$'),
    qc JSONB,
    script JSONB,
    voice_provider TEXT CHECK (char_length(voice_provider) <= 40),
    narration_chars INTEGER CHECK (narration_chars >= 0),
    narration_cost_micro_inr BIGINT NOT NULL DEFAULT 0 CHECK (narration_cost_micro_inr >= 0),
    duration_ms INTEGER CHECK (duration_ms >= 0),
    error TEXT CHECK (char_length(error) <= 500),
    started_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    heartbeat_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    reviewed_by UUID REFERENCES public.users(id) ON DELETE SET NULL,
    reviewed_at TIMESTAMPTZ,
    review_note TEXT CHECK (char_length(review_note) <= 500),
    purged_at TIMESTAMPTZ,
    CONSTRAINT marketing_renders_attempt_once UNIQUE (job_id, attempt_no),
    -- Only a finished render can be reviewed, and only reviewed renders carry a reviewer.
    CONSTRAINT marketing_renders_review_needs_success CHECK (
        review_status IS NULL OR (status = 'succeeded' AND object_key IS NOT NULL
                                  AND sha256 IS NOT NULL AND bytes IS NOT NULL)
    )
);

-- At most one current approved output per listing version.
CREATE UNIQUE INDEX IF NOT EXISTS marketing_renders_one_approved
    ON public.marketing_renders (property_id, property_version)
    WHERE review_status = 'approved';
CREATE INDEX IF NOT EXISTS marketing_renders_job_idx
    ON public.marketing_renders (job_id, started_at DESC);
CREATE INDEX IF NOT EXISTS marketing_renders_cleanup_idx
    ON public.marketing_renders (status, finished_at) WHERE purged_at IS NULL;

DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'leia_app') THEN
        GRANT SELECT, INSERT, UPDATE ON public.marketing_renders TO leia_app;
    END IF;
END $$;
