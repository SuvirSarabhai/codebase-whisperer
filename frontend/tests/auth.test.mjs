import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout } from "node:timers/promises";
import test from "node:test";

test("local owner enrollment, access gate, sign-in and session revocation", { timeout: 90_000 }, async () => {
  const directory = await mkdtemp(join(tmpdir(), "whisperer-auth-test-"));
  const backend = createServer((_request, response) => {
    response.writeHead(200, { "Content-Type": "application/json" });
    response.end('{"repositories":[]}');
  }).listen(0, "127.0.0.1");
  await once(backend, "listening");
  const reservation = createServer().listen(0, "127.0.0.1");
  await once(reservation, "listening");
  const port = reservation.address().port;
  await new Promise((resolve) => reservation.close(resolve));
  const origin = "http://127.0.0.1:" + port;
  const frontend = spawn(process.execPath, [
    "node_modules/next/dist/bin/next", "start", "--hostname", "127.0.0.1", "--port", String(port),
  ], {
    env: {
      ...process.env, WHISPERER_AUTH_DIR: directory, WHISPERER_PUBLIC_ORIGIN: "",
      WHISPERER_API_URL: "http://127.0.0.1:" + backend.address().port,
    },
    stdio: ["ignore", "ignore", "pipe"],
  });
  let logs = "";
  frontend.stderr.on("data", (data) => { logs += data; });
  const credentials = { email: "owner@example.test", password: "fixture-only-strong-pass" };
  const status = (cookie) => fetch(origin + "/api/auth/session", { headers: cookie ? { Cookie: cookie } : {} });
  const workspace = (cookie) => fetch(origin + "/api/whisperer/workspace", { headers: cookie ? { Cookie: cookie } : {} });
  const post = (action, body, cookie, site = origin) => fetch(origin + "/api/auth/" + action, {
    method: "POST", headers: { Origin: site, "Content-Type": "application/json", ...(cookie ? { Cookie: cookie } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  try {
    let initial;
    for (let i = 0; i < 120 && !initial && frontend.exitCode === null; i++) {
      initial = await status().catch(() => null);
      if (!initial) await setTimeout(250);
    }
    assert.ok(initial, "Next.js did not start. " + logs);
    assert.equal(initial.status, 200);
    assert.deepEqual(await initial.json(), { authenticated: false, accountExists: false, setupAllowed: true });
    assert.equal((await workspace()).status, 401);
    assert.equal((await workspace("whisperer_session=" + "a".repeat(64))).status, 401);
    assert.equal((await post("sign-up", credentials, undefined, "https://foreign.example")).status, 403);
    assert.equal((await post("sign-up", { ...credentials, password: "short" })).status, 400);

    const created = await post("sign-up", credentials);
    assert.equal(created.status, 201);
    const header = created.headers.get("set-cookie");
    assert.match(header, /HttpOnly/i);
    assert.match(header, /SameSite=strict/i);
    const cookie = header.split(";")[0];
    assert.equal((await workspace(cookie)).status, 200);
    assert.equal((await post("sign-up", { ...credentials, email: "other@example.test" })).status, 409);
    const contents = await readFile(join(directory, "auth.sqlite"));
    assert.equal(contents.includes(credentials.password), false);
    assert.equal(contents.includes(cookie.split("=")[1]), false);

    const signedOut = await post("sign-out", undefined, cookie);
    assert.equal(signedOut.status, 200);
    assert.match(signedOut.headers.get("set-cookie"), /Max-Age=0/i);
    assert.equal((await workspace(cookie)).status, 401);
    assert.equal((await (await status(cookie)).json()).authenticated, false);
    assert.equal((await post("sign-in", { ...credentials, password: "incorrect-password" })).status, 401);
    const signedIn = await post("sign-in", { ...credentials, email: credentials.email.toUpperCase() });
    assert.equal(signedIn.status, 200);
    const renewed = signedIn.headers.get("set-cookie").split(";")[0];
    assert.notEqual(cookie, renewed);
    assert.equal((await workspace(renewed)).status, 200);
    for (let i = 0; i < 5; i++) {
      assert.equal((await post("sign-in", { ...credentials, password: "incorrect-password" })).status, 401);
    }
    assert.equal((await post("sign-in", credentials)).status, 429);
  } finally {
    if (frontend.exitCode === null && frontend.signalCode === null) {
      const stopped = once(frontend, "exit");
      frontend.kill();
      await stopped;
    }
    await new Promise((resolve) => backend.close(resolve));
    await rm(directory, { recursive: true, force: true });
  }
});
