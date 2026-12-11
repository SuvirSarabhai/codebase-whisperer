import { NextRequest, NextResponse } from "next/server";
import {
  createOwner, createSession, hasOwner, hasSession, revokeSession, SESSION_COOKIE, SESSION_SECONDS, verifyOwner,
} from "@/lib/auth-store";
import { acceptsOrigin, isLoopbackOrigin } from "@/lib/request-origin";

export const runtime = "nodejs";
type Context = { params: Promise<{ action: string }> };

function reply(value: object, status = 200) {
  return NextResponse.json(value, { status, headers: { "Cache-Control": "no-store" } });
}

function localSetup(request: NextRequest, origin = request.nextUrl.origin) {
  return !process.env.WHISPERER_PUBLIC_ORIGIN && isLoopbackOrigin(request.nextUrl.origin) && isLoopbackOrigin(origin);
}

function cookie(request: NextRequest, origin: string, maxAge: number) {
  return {
    httpOnly: true, sameSite: "strict" as const, path: "/", maxAge,
    secure: request.nextUrl.protocol === "https:" || origin.startsWith("https://"),
  };
}

async function readCredentials(request: NextRequest): Promise<unknown> {
  const body = request.body?.getReader();
  if (!body) return null;
  const decoder = new TextDecoder();
  let size = 0;
  let text = "";
  try {
    while (true) {
      const { done, value } = await body.read();
      if (done) return JSON.parse(text + decoder.decode());
      size += value.byteLength;
      if (size > 4096) {
        await body.cancel();
        return null;
      }
      text += decoder.decode(value, { stream: true });
    }
  } catch { return null; }
  finally { body.releaseLock(); }
}

export async function GET(request: NextRequest, { params }: Context) {
  if ((await params).action !== "session") return reply({ message: "Unknown auth action." }, 404);
  const accountExists = hasOwner();
  return reply({
    authenticated: hasSession(request.cookies.get(SESSION_COOKIE)?.value), accountExists,
    setupAllowed: !accountExists && localSetup(request),
  });
}

export async function POST(request: NextRequest, { params }: Context) {
  const { action } = await params;
  const origin = request.headers.get("origin");
  if (!origin || !acceptsOrigin(request, origin)) return reply({ message: "Cross-origin request denied." }, 403);
  const previous = request.cookies.get(SESSION_COOKIE)?.value;
  if (action === "sign-out") {
    revokeSession(previous);
    const response = reply({ authenticated: false });
    response.cookies.set(SESSION_COOKIE, "", cookie(request, origin, 0));
    return response;
  }
  if (action !== "sign-up" && action !== "sign-in") return reply({ message: "Unknown auth action." }, 404);
  if (action === "sign-up" && !localSetup(request, origin)) {
    return reply({ message: "Create the owner account directly on the local workspace first." }, 403);
  }
  if (request.headers.get("content-type")?.split(";")[0] !== "application/json") {
    return reply({ message: "Expected JSON." }, 415);
  }
  const input: unknown = await readCredentials(request);
  if (!input || typeof input !== "object" || !("email" in input) || !("password" in input) ||
      typeof input.email !== "string" || typeof input.password !== "string") {
    return reply({ message: "Enter an email address and password." }, 400);
  }
  const email = input.email.trim().toLowerCase();
  const password = input.password;
  if (email.length > 254 || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) ||
      password.length < 12 || password.length > 128) {
    return reply({ message: "Enter a valid email and a password of 12–128 characters." }, 400);
  }
  if (action === "sign-up") {
    if (!(await createOwner(email, password))) return reply({ message: "An owner account already exists. Sign in instead." }, 409);
  } else {
    const result = await verifyOwner(email, password);
    if (result === "limited") return reply({ message: "Too many attempts. Try again in a minute." }, 429);
    if (result !== "verified") return reply({ message: "Email or password is incorrect." }, 401);
  }
  const token = createSession();
  revokeSession(previous);
  const response = reply({ authenticated: true }, action === "sign-up" ? 201 : 200);
  response.cookies.set(SESSION_COOKIE, token, cookie(request, origin, SESSION_SECONDS));
  return response;
}
