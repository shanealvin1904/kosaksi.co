-- kosaksi.co social: who's on it, who follows whom, and everyone's game diary.
-- Apply with: npx wrangler d1 execute kosaksi-social --remote --file=server/schema.sql

CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY,                 -- Discord user id
  username TEXT NOT NULL,              -- Discord username, lower case, for search
  display_name TEXT NOT NULL DEFAULT '',
  avatar TEXT NOT NULL DEFAULT '',     -- Discord avatar hash
  bio TEXT NOT NULL DEFAULT '',
  top4 TEXT NOT NULL DEFAULT '[]',     -- JSON: up to 4 {uid, name, poster}
  stats TEXT NOT NULL DEFAULT '{}',    -- JSON: {hours, games, dna}
  now_playing TEXT NOT NULL DEFAULT '',-- JSON {uid, name, poster, since} or ''
  now_at INTEGER NOT NULL DEFAULT 0,   -- when now_playing was last confirmed (it fades after a while)
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS users_username ON users (username);

CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,         -- SHA-256 of the session token; the token itself is never stored
  user_id TEXT NOT NULL,
  expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_user ON sessions (user_id);

CREATE TABLE IF NOT EXISTS follows (
  follower TEXT NOT NULL,
  followee TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  PRIMARY KEY (follower, followee)
);
CREATE INDEX IF NOT EXISTS follows_followee ON follows (followee);

CREATE TABLE IF NOT EXISTS logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id TEXT NOT NULL,
  game_uid TEXT NOT NULL,
  game_name TEXT NOT NULL,
  steam_id INTEGER NOT NULL DEFAULT 0,
  poster TEXT NOT NULL DEFAULT '',
  rating INTEGER NOT NULL DEFAULT 0,   -- 0 = not rated, 1..10 = half stars
  liked INTEGER NOT NULL DEFAULT 0,
  review TEXT NOT NULL DEFAULT '',
  hours REAL NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  UNIQUE (user_id, game_uid)
);
CREATE INDEX IF NOT EXISTS logs_user_updated ON logs (user_id, updated_at);

CREATE TABLE IF NOT EXISTS likes (
  log_id INTEGER NOT NULL,
  user_id TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  PRIMARY KEY (log_id, user_id)
);

CREATE TABLE IF NOT EXISTS hits (
  user_id TEXT NOT NULL,
  minute INTEGER NOT NULL,
  n INTEGER NOT NULL,
  PRIMARY KEY (user_id, minute)
);
