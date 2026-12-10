-- Feature 5 (model library): favourites per model
ALTER TABLE files ADD COLUMN favorite INTEGER NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS files_fav ON files(user_id, favorite);
