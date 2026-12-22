-- Schema for Task 3/5/6: companies table
-- Adds to the Task 1 database (idempotent)

CREATE TABLE IF NOT EXISTS companies (
    id SERIAL PRIMARY KEY,
    company_name TEXT NOT NULL UNIQUE,
    language TEXT,
    country TEXT,
    postcode TEXT,
    city TEXT,
    street TEXT,
    house_no TEXT,
    web TEXT,                            -- company home page URL
    status INTEGER,                      -- NULL = not yet processed (see status codes)
    impressum_url TEXT,                  -- resolved Impressum/Imprint URL
    legal_name TEXT,                     -- extracted company name
    postal_address TEXT,                 -- extracted postal address
    handelsregister TEXT,                -- trade registry number (HRB/HRA)
    vat_number TEXT,                     -- VAT id (USt-IdNr., DE...)
    phone TEXT,
    email TEXT,
    responsible_person TEXT,             -- e.g. Geschäftsführer / responsible editor
    raw_json JSONB,                      -- full structured DeepSeek response
    link_token TEXT UNIQUE,              -- Task 6: opaque HMAC token for /watch?id=...
    video_opened INTEGER NOT NULL DEFAULT 0, -- Task 6: longest counted view time (seconds)
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Index for status filtering and unique company_name lookup
CREATE INDEX IF NOT EXISTS idx_companies_status ON companies (status);

-- Task 6 idempotent migration for pre-existing Task 3/5 databases:
-- link_token stays NULL until make_video_links.py issues a shareable link.
ALTER TABLE companies
    ADD COLUMN IF NOT EXISTS link_token TEXT UNIQUE,
    ADD COLUMN IF NOT EXISTS video_opened INTEGER NOT NULL DEFAULT 0;
