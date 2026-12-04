-- Run this in your NEW SolvyaOne Supabase SQL Editor
CREATE TABLE IF NOT EXISTS site_settings (
  id INTEGER PRIMARY KEY,
  data JSONB NOT NULL DEFAULT '{}'::jsonb,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS solvya_users (
  username TEXT PRIMARY KEY,
  password_hash TEXT NOT NULL DEFAULT '',
  credits INTEGER NOT NULL DEFAULT 20000,
  max_credits INTEGER NOT NULL DEFAULT 20000,
  lock_until BIGINT NOT NULL DEFAULT 0,
  refs JSONB NOT NULL DEFAULT '[]'::jsonb,
  referred_by TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO site_settings (id, data)
VALUES (1, '{}'::jsonb)
ON CONFLICT (id) DO NOTHING;
