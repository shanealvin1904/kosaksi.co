// Tests for the social Worker:  cd server && node --test test/*.test.mjs
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import worker from "../worker.js";
import { localD1 } from "../d1.mjs";

const DISCORD = {
  "tok-shane": { id: "100000000000000001", username: "Shane", global_name: "Shane A", avatar: "0123456789abcdef0123456789abcdef" },
  "tok-shiva": { id: "100000000000000002", username: "shiva", global_name: null, avatar: null },
  "tok-anto": { id: "100000000000000003", username: "anto_", global_name: "Anto", avatar: "<script>" },
};
globalThis.fetch = async (url, init) => {
  assert.equal(url, "https://discord.test/api/users/@me");
  const tok = (init.headers.authorization || "").replace("Bearer ", "");
  const u = DISCORD[tok];
  return u ? new Response(JSON.stringify(u), { status: 200 }) : new Response("{}", { status: 401 });
};

let env;
beforeEach(() => { env = { DB: localD1(), DISCORD_API: "https://discord.test/api" }; });

async function call(method, path, { token, body } = {}) {
  const headers = { "content-type": "application/json" };
  if (token) headers.authorization = "Bearer " + token;
  const r = await worker.fetch(new Request("https://social.test" + path, {
    method, headers, body: body === undefined ? undefined : JSON.stringify(body) }), env);
  return { status: r.status, body: await r.json() };
}
const join = async who => (await call("POST", "/v1/session", { body: { discord_token: "tok-" + who } })).body;

test("joining with the Discord login gives a session; only its hash is stored", async () => {
  const r = await join("shane");
  assert.match(r.token, /^[0-9a-f]{64}$/);
  assert.equal(r.me.username, "shane");
  assert.equal(r.me.display_name, "Shane A");
  assert.equal(r.me.avatar, "https://cdn.discordapp.com/avatars/100000000000000001/0123456789abcdef0123456789abcdef.png?size=128");
  const rows = env.DB.raw.prepare("SELECT token_hash FROM sessions").all();
  assert.equal(rows.length, 1);
  assert.notEqual(rows[0].token_hash, r.token);
  assert.equal((await call("GET", "/v1/me", { token: r.token })).status, 200);
});

test("a wrong Discord login or no session is turned away", async () => {
  assert.equal((await call("POST", "/v1/session", { body: { discord_token: "nope" } })).status, 401);
  assert.equal((await call("GET", "/v1/feed")).status, 401);
  assert.equal((await call("GET", "/v1/feed", { token: "a".repeat(64) })).status, 401);
});

test("an odd avatar from Discord never becomes a link", async () => {
  assert.equal((await join("anto")).me.avatar, "");
});

test("diary: rate, like and review a game; it shows on your profile", async () => {
  const { token } = await join("shane");
  const r = await call("PUT", "/v1/logs/steam%3A1145360", { token,
    body: { name: "Hades", poster: "https://cdn/hades.jpg", steam_id: 1145360, rating: 9, liked: true, review: "  One more run. ", hours: 42.5 } });
  assert.equal(r.status, 200);
  assert.deepEqual([r.body.log.rating, r.body.log.liked, r.body.log.review, r.body.log.game.uid], [9, true, "One more run.", "steam:1145360"]);
  await call("PUT", "/v1/logs/steam%3A1145360", { token, body: { name: "Hades", rating: 10 } });   // changed, not doubled
  const p = (await call("GET", "/v1/me", { token })).body;
  assert.equal(p.logs.length, 1);
  assert.equal(p.logs[0].rating, 10);
  assert.equal((await call("PUT", "/v1/logs/x", { token, body: { name: "X", rating: 11 } })).status, 400);
  assert.equal((await call("PUT", "/v1/logs/x", { token, body: { rating: 3 } })).status, 400);
  const bad = (await call("PUT", "/v1/logs/x", { token, body: { name: "X", poster: "javascript:alert(1)", review: "r".repeat(5000) } })).body.log;
  assert.equal(bad.game.poster, "");
  assert.equal(bad.review.length, 2000);
  await call("DELETE", "/v1/logs/x", { token });
  assert.equal((await call("GET", "/v1/me", { token })).body.logs.length, 1);
});

test("follow someone, see their ratings and what they're playing in your feed", async () => {
  const shane = await join("shane"), shiva = await join("shiva");
  assert.equal((await call("PUT", "/v1/follows/100000000000000002", { token: shane.token })).status, 200);
  await call("PUT", "/v1/logs/hades", { token: shiva.token, body: { name: "Hades", rating: 8, review: "Great" } });
  await call("PUT", "/v1/logs/quiet", { token: shiva.token, body: { name: "Quiet", rating: 0 } });   // no rating: not news
  await call("PUT", "/v1/me", { token: shiva.token, body: { now_playing: { uid: "er", name: "Elden Ring", poster: "https://p" } } });
  const f = (await call("GET", "/v1/feed", { token: shane.token })).body;
  assert.deepEqual(f.items.map(i => [i.user.username, i.game.name, i.rating]), [["shiva", "Hades", 8]]);
  assert.deepEqual(f.playing.map(u => u.now_playing.name), ["Elden Ring"]);
  // Shiva doesn't follow Shane, so Shane's ratings stay out of her feed
  await call("PUT", "/v1/logs/x", { token: shane.token, body: { name: "X", rating: 5 } });
  assert.equal((await call("GET", "/v1/feed", { token: shiva.token })).body.items.length, 0);
  const p = (await call("GET", "/v1/users/100000000000000001", { token: shiva.token })).body;
  assert.deepEqual([p.followers, p.following, p.you_follow, p.follows_you], [0, 1, false, true]);
  await call("DELETE", "/v1/follows/100000000000000002", { token: shane.token });
  assert.equal((await call("GET", "/v1/feed", { token: shane.token })).body.items.length, 0);
  assert.equal((await call("PUT", "/v1/follows/100000000000000001", { token: shane.token })).status, 400);
  assert.equal((await call("PUT", "/v1/follows/999", { token: shane.token })).status, 404);
});

test("likes on a diary entry", async () => {
  const shane = await join("shane"), shiva = await join("shiva");
  const log = (await call("PUT", "/v1/logs/hades", { token: shiva.token, body: { name: "Hades", rating: 8 } })).body.log;
  assert.deepEqual((await call("PUT", "/v1/likes/" + log.id, { token: shane.token })).body, { ok: true, likes: 1, you_liked: true });
  await call("PUT", "/v1/likes/" + log.id, { token: shane.token });
  const p = (await call("GET", "/v1/users/100000000000000002", { token: shane.token })).body;
  assert.deepEqual([p.logs[0].likes, p.logs[0].you_liked], [1, true]);
  assert.equal((await call("DELETE", "/v1/likes/" + log.id, { token: shane.token })).body.likes, 0);
  assert.equal((await call("PUT", "/v1/likes/99999", { token: shane.token })).status, 404);
});

test("find people by name; % and _ are just letters", async () => {
  const shane = await join("shane"); await join("shiva"); await join("anto");
  const names = async q => (await call("GET", "/v1/search?q=" + encodeURIComponent(q), { token: shane.token })).body.users.map(u => u.username);
  assert.deepEqual((await names("sh")).sort(), ["shane", "shiva"]);
  assert.deepEqual(await names("@shiva"), ["shiva"]);
  assert.deepEqual(await names("anto"), ["anto_"]);
  assert.deepEqual(await names("%"), []);
  assert.deepEqual(await names("_"), []);
  assert.deepEqual(await names("anto_"), ["anto_"]);
  assert.deepEqual(await names("a_"), []);                                    // _ isn't "any letter" here
  assert.deepEqual(await names("%a"), []);                                    // nor is % "anything"
});

test("profile: bio, top 4 and stats are tidied", async () => {
  const { token } = await join("shane");
  const me = (await call("PUT", "/v1/me", { token, body: {
    bio: "b".repeat(500), stats: { hours: 1234.6, games: 12, dna: "Ezio" },
    top4: [{ uid: "a", name: "A", poster: "https://a" }, { uid: "", name: "no id" }, { uid: "b", name: "B", poster: "http://insecure" },
           { uid: "c", name: "C" }, { uid: "d", name: "D" }, { uid: "e", name: "E" }] } })).body.me;
  assert.equal(me.bio.length, 160);
  assert.deepEqual(me.top4.map(g => g.uid), ["a", "b", "c", "d"]);
  assert.equal(me.top4[1].poster, "");
  assert.deepEqual(me.stats, { hours: 1235, games: 12, dna: "Ezio", main: "" });
  const m2 = (await call("PUT", "/v1/me", { token, body: { stats: { main: "kratos" }, now_playing: { uid: "gow", name: "God of War", main: "<b>" } } })).body.me;
  assert.equal(m2.stats.main, "kratos");
  assert.equal(m2.now_playing.main, undefined);                              // not a character id: dropped
});

test("leaving deletes everything about you", async () => {
  const shane = await join("shane"), shiva = await join("shiva");
  await call("PUT", "/v1/follows/100000000000000002", { token: shane.token });
  await call("PUT", "/v1/follows/100000000000000001", { token: shiva.token });
  const log = (await call("PUT", "/v1/logs/a", { token: shane.token, body: { name: "A", rating: 4 } })).body.log;
  await call("PUT", "/v1/likes/" + log.id, { token: shiva.token });
  assert.equal((await call("DELETE", "/v1/me", { token: shane.token })).status, 200);
  for (const t of ["users WHERE id = '100000000000000001'", "logs", "likes", "follows", "sessions WHERE user_id = '100000000000000001'"])
    assert.equal(env.DB.raw.prepare("SELECT COUNT(*) AS n FROM " + t).get().n, 0, t);
  assert.equal((await call("GET", "/v1/me", { token: shane.token })).status, 401);
});

test("too many changes in a minute are slowed down", async () => {
  const { token } = await join("shane");
  let last;
  for (let i = 0; i < 61; i++) last = await call("PUT", "/v1/me", { token, body: { bio: "x" + i } });
  assert.equal(last.status, 429);
  assert.equal((await call("GET", "/v1/me", { token })).status, 200);        // reading still works
});

test("logging out ends that session only", async () => {
  const a = await join("shane"), b = await join("shane");
  await call("DELETE", "/v1/session", { token: a.token });
  assert.equal((await call("GET", "/v1/me", { token: a.token })).status, 401);
  assert.equal((await call("GET", "/v1/me", { token: b.token })).status, 200);
});
