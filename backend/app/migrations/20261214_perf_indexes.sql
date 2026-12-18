-- Library, statistics and "Print again" join jobs over slice_id; without an index SQLite builds a temporary
-- one for every query.
CREATE INDEX IF NOT EXISTS jobs_slice ON jobs(slice_id, status);
-- History and statistics sort and filter finished prints by finished_at (saves the sort over all jobs).
CREATE INDEX IF NOT EXISTS jobs_finished ON jobs(finished_at);
