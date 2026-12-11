-- Feature 2 ("print failed" help): a rating per finished print with the problems picked and the suggestions,
-- and per model the settings for its next print (files.prefs, {"next": {"basic", "advanced", "source", ...}})
CREATE TABLE print_feedback (
    id          INTEGER PRIMARY KEY,
    job_id      INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    user_id     INTEGER REFERENCES users(id) ON DELETE SET NULL,
    rating      TEXT NOT NULL CHECK (rating IN ('good', 'bad')),
    problems    TEXT NOT NULL DEFAULT '[]',
    suggestions TEXT NOT NULL DEFAULT '[]',
    applied     TEXT NOT NULL DEFAULT '[]',
    profile_id  INTEGER REFERENCES user_profiles(id) ON DELETE SET NULL,
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX print_feedback_job ON print_feedback(job_id, id);
ALTER TABLE files ADD COLUMN prefs TEXT NOT NULL DEFAULT '{}';
