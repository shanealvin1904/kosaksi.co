// kosaksi.co social: a small Cloudflare Worker with a D1 (SQLite) database.
// People sign in with the Discord login they already use in kosaksi.co: the app sends its Discord token once,
// the Worker asks Discord who it belongs to, and hands back its own session token (only a hash of it is kept).
// Nothing here needs a key or a paid plan. See server/README.md to deploy it.

const DAY = 86400;
const SESSION_DAYS = 30;
const NOW_FRESH = 15 * 60;        // "playing now" fades if the app hasn't confirmed it for this long
const WRITES_PER_MINUTE = 60;
const LIMITS = { bio: 160, review: 2000, name: 120, uid: 120, url: 512 };

class HttpError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

const json = (obj, status = 200) => new Response(JSON.stringify(obj), {
  status,
  headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store",
             "x-content-type-options": "nosniff" },
});

const now = () => Math.floor(Date.now() / 1000);

async function sha256(text) {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(buf)].map(b => b.toString(16).padStart(2, "0")).join("");
}

function randomToken() {
  const b = new Uint8Array(32);
  crypto.getRandomValues(b);
  return [...b].map(x => x.toString(16).padStart(2, "0")).join("");
}

// ---------------------------------------------------------------- tidy what people send
function text(v, max) {
  return String(v ?? "").replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/g, "").trim().slice(0, max);
}

function httpsUrl(v) {
  const s = String(v ?? "").trim();
  if (!s || s.length > LIMITS.url || /[\s"'<>\\]/.test(s)) return "";
  try { return new URL(s).protocol === "https:" ? s : ""; } catch { return ""; }
}

function gameRef(g) {
  if (!g || typeof g !== "object") return null;
  const uid = text(g.uid, LIMITS.uid), name = text(g.name, LIMITS.name);
  if (!uid || !name) return null;
  const main = /^[a-z0-9_-]{1,40}$/.test(String(g.main || "")) ? String(g.main) : "";
  return main ? { uid, name, poster: httpsUrl(g.poster), main } : { uid, name, poster: httpsUrl(g.poster) };
}

function steamId(v) {
  const n = Number(v);
  return Number.isInteger(n) && n > 0 && n < 1e10 ? n : 0;
}

function parse(s, fallback) {
  try { return JSON.parse(s); } catch { return fallback; }
}

function avatarUrl(u) {
  return /^(a_)?[0-9a-f]{32}$/.test(u.avatar || "")
    ? `https://cdn.discordapp.com/avatars/${u.id}/${u.avatar}.png?size=128` : "";
}

function publicUser(u) {
  const np = parse(u.now_playing, null);
  return {
    id: u.id, username: u.username, display_name: u.display_name || u.username, avatar: avatarUrl(u),
    bio: u.bio, top4: parse(u.top4, []), stats: parse(u.stats, {}),
    now_playing: np && now() - u.now_at < NOW_FRESH ? np : null,
  };
}

function publicLog(r) {
  return {
    id: r.id, user_id: r.user_id, game: { uid: r.game_uid, name: r.game_name, poster: r.poster, steam_id: r.steam_id },
    rating: r.rating, liked: !!r.liked, review: r.review, hours: r.hours, at: r.updated_at,
    likes: r.likes ?? 0, you_liked: !!r.you_liked,
  };
}

// ---------------------------------------------------------------- who's asking
async function whoIs(request, env) {
  const m = /^Bearer ([0-9a-f]{64})$/.exec(request.headers.get("authorization") || "");
  if (!m) throw new HttpError(401, "Join kosaksi.co social first.");
  const row = await env.DB.prepare("SELECT user_id, expires_at FROM sessions WHERE token_hash = ?")
    .bind(await sha256(m[1])).first();
  if (!row || row.expires_at < now()) throw new HttpError(401, "Your kosaksi.co social login ended. Join again.");
  const user = await env.DB.prepare("SELECT * FROM users WHERE id = ?").bind(row.user_id).first();
  if (!user) throw new HttpError(401, "Join kosaksi.co social first.");
  return user;
}

async function countWrite(env, user) {
  const minute = Math.floor(now() / 60);
  await env.DB.prepare("INSERT INTO hits (user_id, minute, n) VALUES (?, ?, 1) " +
    "ON CONFLICT (user_id, minute) DO UPDATE SET n = n + 1").bind(user.id, minute).run();
  const row = await env.DB.prepare("SELECT n FROM hits WHERE user_id = ? AND minute = ?").bind(user.id, minute).first();
  if (row && row.n > WRITES_PER_MINUTE) throw new HttpError(429, "Slow down a little and try again in a minute.");
  if (Math.random() < 0.02) await env.DB.prepare("DELETE FROM hits WHERE minute < ?").bind(minute - 5).run();
}

// ---------------------------------------------------------------- the routes
async function signIn(request, env) {
  const body = await request.json().catch(() => ({}));
  const token = String(body.discord_token || "");
  if (!token || token.length > 200) throw new HttpError(400, "No Discord login was sent.");
  const api = env.DISCORD_API || "https://discord.com/api/v10";
  let r;
  try {
    r = await fetch(api + "/users/@me", { headers: { authorization: "Bearer " + token } });
  } catch {
    throw new HttpError(502, "Couldn't reach Discord. Try again in a moment.");
  }
  if (r.status === 401) throw new HttpError(401, "Discord didn't accept that login. Log in to kosaksi.co again.");
  if (!r.ok) throw new HttpError(502, "Discord is busy. Try again in a moment.");
  const d = await r.json();
  if (!/^\d{5,25}$/.test(String(d.id || ""))) throw new HttpError(502, "Discord sent an odd answer.");
  const t = now();
  await env.DB.prepare(
    "INSERT INTO users (id, username, display_name, avatar, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?) " +
    "ON CONFLICT (id) DO UPDATE SET username = excluded.username, display_name = excluded.display_name, " +
    "avatar = excluded.avatar, updated_at = excluded.updated_at")
    .bind(d.id, text(d.username, 40).toLowerCase(), text(d.global_name || d.username, 40), text(d.avatar, 40), t, t).run();
  const session = randomToken();
  await env.DB.batch([
    env.DB.prepare("DELETE FROM sessions WHERE user_id = ? AND expires_at < ?").bind(d.id, t),
    env.DB.prepare("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)")
      .bind(await sha256(session), d.id, t + SESSION_DAYS * DAY),
  ]);
  const user = await env.DB.prepare("SELECT * FROM users WHERE id = ?").bind(d.id).first();
  return json({ token: session, me: publicUser(user) });
}

async function profile(env, viewer, id) {
  const u = await env.DB.prepare("SELECT * FROM users WHERE id = ?").bind(id).first();
  if (!u) throw new HttpError(404, "That player isn't on kosaksi.co social.");
  const [followers, following, rel, logs] = await Promise.all([
    env.DB.prepare("SELECT COUNT(*) AS n FROM follows WHERE followee = ?").bind(id).first(),
    env.DB.prepare("SELECT COUNT(*) AS n FROM follows WHERE follower = ?").bind(id).first(),
    env.DB.prepare("SELECT (SELECT 1 FROM follows WHERE follower = ? AND followee = ?) AS you_follow, " +
                   "(SELECT 1 FROM follows WHERE follower = ? AND followee = ?) AS follows_you")
      .bind(viewer.id, id, id, viewer.id).first(),
    env.DB.prepare("SELECT l.*, (SELECT COUNT(*) FROM likes k WHERE k.log_id = l.id) AS likes, " +
                   "(SELECT 1 FROM likes k WHERE k.log_id = l.id AND k.user_id = ?) AS you_liked " +
                   "FROM logs l WHERE l.user_id = ? ORDER BY l.updated_at DESC LIMIT 60").bind(viewer.id, id).all(),
  ]);
  return json({
    user: publicUser(u), followers: followers.n, following: following.n,
    you_follow: !!rel.you_follow, follows_you: !!rel.follows_you, me: viewer.id === id,
    logs: logs.results.map(publicLog),
  });
}

async function feed(env, me, url) {
  const before = Number(url.searchParams.get("before")) || now() + 1;
  const [logs, live] = await Promise.all([
    env.DB.prepare("SELECT l.*, (SELECT COUNT(*) FROM likes k WHERE k.log_id = l.id) AS likes, " +
                   "(SELECT 1 FROM likes k WHERE k.log_id = l.id AND k.user_id = ?) AS you_liked " +
                   "FROM logs l JOIN follows f ON f.followee = l.user_id AND f.follower = ? " +
                   "WHERE l.updated_at < ? AND (l.rating > 0 OR l.review != '' OR l.liked = 1) " +
                   "ORDER BY l.updated_at DESC LIMIT 40").bind(me.id, me.id, before).all(),
    env.DB.prepare("SELECT u.* FROM users u JOIN follows f ON f.followee = u.id AND f.follower = ? " +
                   "WHERE u.now_playing != '' AND u.now_at > ? ORDER BY u.now_at DESC LIMIT 30")
      .bind(me.id, now() - NOW_FRESH).all(),
  ]);
  const ids = [...new Set(logs.results.map(r => r.user_id))];
  const people = {};
  if (ids.length) {
    const rows = await env.DB.prepare(`SELECT * FROM users WHERE id IN (${ids.map(() => "?").join(",")})`)
      .bind(...ids).all();
    for (const u of rows.results) people[u.id] = publicUser(u);
  }
  return json({
    items: logs.results.map(r => ({ ...publicLog(r), user: people[r.user_id] })),
    playing: live.results.map(publicUser),
    next: logs.results.length === 40 ? logs.results[logs.results.length - 1].updated_at : null,
  });
}

async function search(env, me, url) {
  const q = text(url.searchParams.get("q"), 40).toLowerCase().replace(/^@/, "");
  if (q.length < 2) return json({ users: [] });
  const like = q.replace(/[\\%_]/g, c => "\\" + c);
  const rows = await env.DB.prepare(
    "SELECT u.*, (SELECT 1 FROM follows WHERE follower = ? AND followee = u.id) AS you_follow FROM users u " +
    "WHERE u.username LIKE ? ESCAPE '\\' OR LOWER(u.display_name) LIKE ? ESCAPE '\\' " +
    "ORDER BY (u.username = ?) DESC, u.updated_at DESC LIMIT 20")
    .bind(me.id, like + "%", "%" + like + "%", q).all();
  return json({ users: rows.results.map(u => ({ ...publicUser(u), you_follow: !!u.you_follow, me: u.id === me.id })) });
}

async function people(env, me, which) {
  const rows = which === "following"
    ? await env.DB.prepare("SELECT u.* FROM users u JOIN follows f ON f.followee = u.id WHERE f.follower = ? " +
                           "ORDER BY f.created_at DESC LIMIT 500").bind(me.id).all()
    : await env.DB.prepare("SELECT u.* FROM users u JOIN follows f ON f.follower = u.id WHERE f.followee = ? " +
                           "ORDER BY f.created_at DESC LIMIT 500").bind(me.id).all();
  return json({ users: rows.results.map(publicUser) });
}

async function updateMe(request, env, me) {
  const b = await request.json().catch(() => ({}));
  const sets = [], args = [];
  if ("bio" in b) { sets.push("bio = ?"); args.push(text(b.bio, LIMITS.bio)); }
  if ("top4" in b) {
    const top = (Array.isArray(b.top4) ? b.top4 : []).map(gameRef).filter(Boolean).slice(0, 4);
    sets.push("top4 = ?"); args.push(JSON.stringify(top));
  }
  if ("stats" in b) {
    const s = b.stats || {};
    const st = { hours: Math.max(0, Math.min(1e6, Math.round(Number(s.hours) || 0))),
                 games: Math.max(0, Math.min(1e5, Math.round(Number(s.games) || 0))), dna: text(s.dna, 60),
                 main: /^[a-z0-9_-]{1,40}$/.test(String(s.main || "")) ? String(s.main) : "" };
    sets.push("stats = ?"); args.push(JSON.stringify(st));
  }
  if ("now_playing" in b) {
    const g = gameRef(b.now_playing);
    sets.push("now_playing = ?", "now_at = ?"); args.push(g ? JSON.stringify({ ...g, since: now() }) : "", g ? now() : 0);
  }
  if (sets.length) {
    sets.push("updated_at = ?"); args.push(now());
    await env.DB.prepare(`UPDATE users SET ${sets.join(", ")} WHERE id = ?`).bind(...args, me.id).run();
  }
  const u = await env.DB.prepare("SELECT * FROM users WHERE id = ?").bind(me.id).first();
  return json({ me: publicUser(u) });
}

async function putLog(request, env, me, uid) {
  const b = await request.json().catch(() => ({}));
  const game = gameRef({ uid, name: b.name, poster: b.poster });
  if (!game) throw new HttpError(400, "Which game is this?");
  const rating = Math.round(Number(b.rating) || 0);
  if (rating < 0 || rating > 10) throw new HttpError(400, "Ratings go from half a star to 5 stars.");
  const t = now();
  await env.DB.prepare(
    "INSERT INTO logs (user_id, game_uid, game_name, steam_id, poster, rating, liked, review, hours, created_at, updated_at) " +
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (user_id, game_uid) DO UPDATE SET " +
    "game_name = excluded.game_name, steam_id = excluded.steam_id, poster = excluded.poster, rating = excluded.rating, " +
    "liked = excluded.liked, review = excluded.review, hours = excluded.hours, updated_at = excluded.updated_at")
    .bind(me.id, game.uid, game.name, steamId(b.steam_id), game.poster, rating, b.liked ? 1 : 0,
          text(b.review, LIMITS.review), Math.max(0, Math.min(1e5, Number(b.hours) || 0)), t, t).run();
  const row = await env.DB.prepare("SELECT * FROM logs WHERE user_id = ? AND game_uid = ?").bind(me.id, game.uid).first();
  return json({ log: publicLog(row) });
}

async function deleteLog(env, me, uid) {
  const row = await env.DB.prepare("SELECT id FROM logs WHERE user_id = ? AND game_uid = ?").bind(me.id, uid).first();
  if (row) {
    await env.DB.batch([env.DB.prepare("DELETE FROM likes WHERE log_id = ?").bind(row.id),
                        env.DB.prepare("DELETE FROM logs WHERE id = ?").bind(row.id)]);
  }
  return json({ ok: true });
}

async function follow(env, me, id, on) {
  if (id === me.id) throw new HttpError(400, "You can't follow yourself.");
  if (on) {
    const u = await env.DB.prepare("SELECT id FROM users WHERE id = ?").bind(id).first();
    if (!u) throw new HttpError(404, "That player isn't on kosaksi.co social.");
    await env.DB.prepare("INSERT OR IGNORE INTO follows (follower, followee, created_at) VALUES (?, ?, ?)")
      .bind(me.id, id, now()).run();
  } else {
    await env.DB.prepare("DELETE FROM follows WHERE follower = ? AND followee = ?").bind(me.id, id).run();
  }
  return json({ ok: true, you_follow: on });
}

async function like(env, me, logId, on) {
  const log = await env.DB.prepare("SELECT id FROM logs WHERE id = ?").bind(logId).first();
  if (!log) throw new HttpError(404, "That entry is gone.");
  await env.DB.prepare(on ? "INSERT OR IGNORE INTO likes (log_id, user_id, created_at) VALUES (?, ?, ?)"
                          : "DELETE FROM likes WHERE log_id = ? AND user_id = ?")
    .bind(...(on ? [logId, me.id, now()] : [logId, me.id])).run();
  const n = await env.DB.prepare("SELECT COUNT(*) AS n FROM likes WHERE log_id = ?").bind(logId).first();
  return json({ ok: true, likes: n.n, you_liked: on });
}

async function leave(env, me) {
  await env.DB.batch([
    env.DB.prepare("DELETE FROM likes WHERE user_id = ? OR log_id IN (SELECT id FROM logs WHERE user_id = ?)").bind(me.id, me.id),
    env.DB.prepare("DELETE FROM logs WHERE user_id = ?").bind(me.id),
    env.DB.prepare("DELETE FROM follows WHERE follower = ? OR followee = ?").bind(me.id, me.id),
    env.DB.prepare("DELETE FROM sessions WHERE user_id = ?").bind(me.id),
    env.DB.prepare("DELETE FROM hits WHERE user_id = ?").bind(me.id),
    env.DB.prepare("DELETE FROM users WHERE id = ?").bind(me.id),
  ]);
  return json({ ok: true });
}

async function route(request, env) {
  const url = new URL(request.url);
  const p = url.pathname.replace(/\/+$/, ""), m = request.method;
  const seg = p.split("/").slice(1).map(decodeURIComponent);      // ["v1", ...]
  if (p === "" || p === "/v1") return json({ service: "kosaksi.co social", ok: true });
  if (seg[0] !== "v1") throw new HttpError(404, "Not here.");
  if (p === "/v1/session" && m === "POST") return signIn(request, env);
  const me = await whoIs(request, env);
  if (m !== "GET") await countWrite(env, me);
  const [, a, b, c] = seg;
  if (a === "session" && m === "DELETE") {
    const tok = /^Bearer ([0-9a-f]{64})$/.exec(request.headers.get("authorization"))[1];
    await env.DB.prepare("DELETE FROM sessions WHERE token_hash = ?").bind(await sha256(tok)).run();
    return json({ ok: true });
  }
  if (a === "me" && !b) {
    if (m === "GET") return profile(env, me, me.id);
    if (m === "PUT") return updateMe(request, env, me);
    if (m === "DELETE") return leave(env, me);
  }
  if (a === "me" && (b === "following" || b === "followers") && m === "GET") return people(env, me, b);
  if (a === "users" && b && !c && m === "GET") return profile(env, me, b);
  if (a === "feed" && m === "GET") return feed(env, me, url);
  if (a === "search" && m === "GET") return search(env, me, url);
  if (a === "follows" && b && (m === "PUT" || m === "DELETE")) return follow(env, me, b, m === "PUT");
  if (a === "logs" && b && !c && m === "PUT") return putLog(request, env, me, b);
  if (a === "logs" && b && !c && m === "DELETE") return deleteLog(env, me, b);
  if (a === "likes" && /^\d+$/.test(b || "") && (m === "PUT" || m === "DELETE")) return like(env, me, Number(b), m === "PUT");
  throw new HttpError(404, "Not here.");
}

export default {
  async fetch(request, env) {
    try {
      return await route(request, env);
    } catch (e) {
      if (e instanceof HttpError) return json({ error: e.message }, e.status);
      console.error(e && e.stack || e);
      return json({ error: "Something went wrong on kosaksi.co's side." }, 500);
    }
  },
};
