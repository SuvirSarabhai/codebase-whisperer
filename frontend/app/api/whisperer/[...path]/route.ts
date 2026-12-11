import { NextRequest, NextResponse } from "next/server";

const rules = {
  GET: /^(workspace|settings|indexing|git-lifecycle|repos\/repo_[a-f0-9]{16}(\/git-lifecycle)?|reports\/report_[a-f0-9]{16}|snapshots\/snap_[a-f0-9]{16}(\/(explorer|evidence|source))?)$/,
  POST: /^(settings|repos|repos\/repo_[a-f0-9]{16}\/(snapshots|fetch-compare|git-lifecycle)|snapshots\/snap_[a-f0-9]{16}\/label|reports\/report_[a-f0-9]{16}\/label|search|ask|analyze)$/,
  DELETE: /^repos\/repo_[a-f0-9]{16}$/,
};
type Context = { params: Promise<{ path: string[] }> };
const guestCookie = "__Host-whisperer_workspace";

async function readGuestBody(request: NextRequest): Promise<string | undefined> {
  const reader = request.body?.getReader();
  if (!reader) return "";
  let size = 0;
  const decoder = new TextDecoder();
  let result = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) return result + decoder.decode();
    size += value.byteLength;
    if (size > 16_384) {
      await reader.cancel();
      return undefined;
    }
    result += decoder.decode(value, { stream: true });
  }
}

async function forward(request: NextRequest, { params }: Context) {
  const path = (await params).path.join("/");
  const method = request.method as keyof typeof rules;
  if (!rules[method]?.test(path)) return NextResponse.json({ message: "Unknown API route" }, { status: 404 });
  const origin = request.headers.get("origin");
  const publicOrigin = process.env.WHISPERER_PUBLIC_ORIGIN;
  const guest = process.env.WHISPERER_PUBLIC_MODE === "1";
  if (guest && (!publicOrigin?.startsWith("https://") || request.headers.get("sec-fetch-site") === "cross-site"
      || (method !== "GET" && origin !== publicOrigin))) {
    return NextResponse.json({ message: "Open the configured public HTTPS address." }, { status: 403 });
  }
  if (method !== "GET" && origin && origin !== request.nextUrl.origin && origin !== publicOrigin
      && !["localhost", "127.0.0.1"].some((host) =>
        origin === request.nextUrl.protocol + "//" + host + ":" + request.nextUrl.port)) {
    return NextResponse.json({ message: "Cross-origin request denied" }, { status: 403 });
  }
  if (method === "POST" && !request.headers.get("content-type")?.startsWith("application/json")) {
    return NextResponse.json({ message: "Expected JSON" }, { status: 415 });
  }

  const base = process.env.WHISPERER_API_URL ?? "http://127.0.0.1:8000";
  try {
    const headers = new Headers(method === "POST" ? { "Content-Type": "application/json" } : undefined);
    if (guest) {
      headers.set("X-Whisperer-Public", "1");
      const cookie = request.cookies.get(guestCookie)?.value;
      if (cookie && /^[a-f0-9]{32}$/.test(cookie)) headers.set("Cookie", guestCookie + "=" + cookie);
    }
    const body = method === "POST" ? await (guest ? readGuestBody(request) : request.text()) : undefined;
    if (guest && method === "POST" && body === undefined) {
      return NextResponse.json({ message: "Request is too large." }, { status: 413 });
    }
    const response = await fetch(new URL("/" + path + request.nextUrl.search, base), {
      method, body, headers,
      cache: "no-store", signal: AbortSignal.timeout(/\/(snapshots|fetch-compare)$/.test(path) ? 600_000 : 120_000),
    });
    const result = new NextResponse(response.body, {
      status: response.status,
      headers: { "Content-Type": response.headers.get("Content-Type") ?? "application/json",
        "Cache-Control": "no-store" },
    });
    const cookie = response.headers.get("Set-Cookie");
    if (guest && cookie) result.headers.set("Set-Cookie", cookie);
    return result;
  } catch (error) {
    if (error instanceof Error && error.name === "TimeoutError") {
      return NextResponse.json({ message: "Whisperer took too long. Reload the workspace to check whether the snapshot finished." }, { status: 504 });
    }
    return NextResponse.json({ message: "Cannot reach FastAPI. Start the Whisperer backend on port 8000 and retry." }, { status: 503 });
  }
}

export const GET = forward;
export const POST = forward;
export const DELETE = forward;
