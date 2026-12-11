import { createHash, randomBytes, scrypt, timingSafeEqual } from "node:crypto";
import { mkdirSync } from "node:fs";
import { resolve } from "node:path";
import { DatabaseSync } from "node:sqlite";

export const SESSION_COOKIE = "whisperer_session";
export const SESSION_SECONDS = 7 * 24 * 60 * 60;
const ATTEMPT_WINDOW = 60_000;
const MAX_ATTEMPTS = 5;

type Owner = { email: string; salt: string; password_hash: string };

function withStore<T>(run: (db: DatabaseSync) => T): T {
  const directory = process.env.WHISPERER_AUTH_DIR ?? resolve(process.cwd(), "..", ".whisperer", "web-auth");
  mkdirSync(directory, { recursive: true, mode: 0o700 });
  const db = new DatabaseSync(resolve(directory, "auth.sqlite"));
  try {
    db.exec(`PRAGMA busy_timeout = 2500;
      CREATE TABLE IF NOT EXISTS owner (
        id INTEGER PRIMARY KEY CHECK (id = 1), email TEXT NOT NULL,
        salt TEXT NOT NULL, password_hash TEXT NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 0, window_start INTEGER NOT NULL DEFAULT 0
      );
      CREATE TABLE IF NOT EXISTS sessions (digest TEXT PRIMARY KEY, expires_at INTEGER NOT NULL);
    `);
    return run(db);
  } finally { db.close(); }
}

const digest = (token: string) => createHash("sha256").update(token).digest("hex");
const validToken = (token?: string): token is string => !!token && /^[a-f0-9]{64}$/.test(token);

function passwordKey(password: string, salt: string) {
  return new Promise<Buffer>((resolveKey, reject) => {
    scrypt(password, Buffer.from(salt, "hex"), 64, { N: 32768, r: 8, p: 3, maxmem: 64 * 1024 * 1024 },
      (error, key) => error ? reject(error) : resolveKey(key));
  });
}

export function hasOwner() {
  return withStore((db) => !!db.prepare("SELECT 1 FROM owner WHERE id = 1").get());
}

export async function createOwner(email: string, password: string) {
  if (hasOwner()) return false;
  const salt = randomBytes(16).toString("hex");
  const hash = await passwordKey(password, salt);
  return withStore((db) => db.prepare(
    "INSERT OR IGNORE INTO owner (id, email, salt, password_hash) VALUES (1, ?, ?, ?)"
  ).run(email, salt, hash.toString("hex")).changes === 1);
}

export async function verifyOwner(email: string, password: string) {
  const owner = withStore((db) => {
    const account = db.prepare("SELECT email, salt, password_hash FROM owner WHERE id = 1").get() as Owner | undefined;
    if (!account) return undefined;
    const now = Date.now();
    const cutoff = now - ATTEMPT_WINDOW;
    const claimed = db.prepare(`UPDATE owner
      SET attempts = CASE WHEN window_start <= ? THEN 1 ELSE attempts + 1 END,
          window_start = CASE WHEN window_start <= ? THEN ? ELSE window_start END
      WHERE id = 1 AND (window_start <= ? OR attempts < ?)`).run(cutoff, cutoff, now, cutoff, MAX_ATTEMPTS);
    return claimed.changes === 1 ? account : "limited" as const;
  });
  if (!owner) return "invalid";
  if (owner === "limited") return owner;
  const hash = await passwordKey(password, owner.salt);
  if (!timingSafeEqual(hash, Buffer.from(owner.password_hash, "hex")) || email !== owner.email) return "invalid";
  withStore((db) => db.prepare("UPDATE owner SET attempts = 0, window_start = 0 WHERE id = 1").run());
  return "verified";
}

export function createSession() {
  const token = randomBytes(32).toString("hex");
  const now = Date.now();
  withStore((db) => {
    db.prepare("DELETE FROM sessions WHERE expires_at <= ?").run(now);
    db.prepare("INSERT INTO sessions (digest, expires_at) VALUES (?, ?)").run(digest(token), now + SESSION_SECONDS * 1000);
  });
  return token;
}

export function hasSession(token?: string) {
  return validToken(token) && withStore((db) => !!db.prepare(
    "SELECT 1 FROM sessions WHERE digest = ? AND expires_at > ?"
  ).get(digest(token), Date.now()));
}

export function revokeSession(token?: string) {
  if (validToken(token)) withStore((db) => db.prepare("DELETE FROM sessions WHERE digest = ?").run(digest(token)));
}
