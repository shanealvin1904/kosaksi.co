// Runs the social Worker on this computer (for the app's tests, or to try it out):
//   node server/dev.mjs [port]        then set KOSAKSI_SOCIAL_URL=http://127.0.0.1:<port>
// DISCORD_API points it at a stand-in for Discord; leave it unset to ask the real Discord.
import http from "node:http";
import worker from "./worker.js";
import { localD1 } from "./d1.mjs";

const port = Number(process.argv[2] || process.env.PORT || 8787);
const env = { DB: localD1(process.env.SOCIAL_DB || ":memory:"), DISCORD_API: process.env.DISCORD_API };

http.createServer(async (req, res) => {
  const chunks = [];
  for await (const c of req) chunks.push(c);
  const body = chunks.length ? Buffer.concat(chunks) : undefined;
  const request = new Request(`http://127.0.0.1:${port}${req.url}`, {
    method: req.method, headers: req.headers, body: ["GET", "HEAD"].includes(req.method) ? undefined : body,
  });
  const r = await worker.fetch(request, env);
  res.writeHead(r.status, Object.fromEntries(r.headers));
  res.end(Buffer.from(await r.arrayBuffer()));
}).listen(port, "127.0.0.1", () => console.log(`kosaksi.co social on http://127.0.0.1:${port}`));
