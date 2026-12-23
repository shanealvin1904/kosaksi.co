# kosaksi.co social server

The small server behind **Friends** in kosaksi.co: who follows whom, everyone's diary (ratings, reviews, likes), the
friends feed and what friends are playing now. It's a Cloudflare Worker with a D1 database, and it fits in Cloudflare's
**free plan** (100,000 requests a day). There's no key to buy and nothing for players to set up: they join with the
Discord login they already use in kosaksi.co.

## Put it online (once, about 5 minutes)

You need a free Cloudflare account (https://dash.cloudflare.com/sign-up) and Node.js 22 or newer.

```sh
cd server
npx wrangler login                                   # opens Cloudflare in your browser: click Allow
npx wrangler d1 create kosaksi-social                # prints a database_id
#   paste that id into wrangler.toml (database_id = "...")
npx wrangler d1 execute kosaksi-social --remote --file=schema.sql
npx wrangler deploy                                  # prints https://kosaksi-social.<you>.workers.dev
```

Put the address that `wrangler deploy` printed into `SOCIAL_URL` in `app.py`. The address isn't secret. kosaksi.co
uses that address from the next update on. Until then, Friends says it's coming soon and the diary works on each
computer by itself.

Changes to `worker.js` later go live with `npx wrangler deploy` again. A change to `schema.sql` also needs the
`d1 execute` line again (every statement in it is safe to run twice).

## What it keeps

- From Discord: the user's id, username, display name and avatar (Discord's `identify` login; never e-mail or friends).
- What players choose to share: diary entries (game, rating, like, review, hours), their top 4, a short bio, totals
  (hours, games, Character DNA) and the game they're playing now (it fades 15 minutes after the app stops confirming it).
- Who follows whom, and likes.
- Session tokens are stored only as SHA-256 hashes. Discord tokens are used once to check who someone is, and never stored.

**Leave** in the app (Friends → your profile → Leave) deletes everything about that player from the database straight away.

## Try it on your computer

```sh
cd server
npm test                       # the Worker's tests (Node 22's built-in SQLite stands in for D1)
node dev.mjs 8787              # a local copy; start kosaksi.co with KOSAKSI_SOCIAL_URL=http://127.0.0.1:8787
```
