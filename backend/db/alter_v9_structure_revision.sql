-- v9: per-structure content revision for offline export change detection.
-- Bumped by every editor mutation that affects /mobile/offline/export
-- (see app/services/structure_revision.py). Idempotent; ensure_schema() runs the same statement.
ALTER TABLE structure ADD COLUMN IF NOT EXISTS content_revision INTEGER NOT NULL DEFAULT 0;
