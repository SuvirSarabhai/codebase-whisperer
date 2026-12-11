import type { NextRequest } from "next/server";

export function isLoopbackOrigin(origin: string) {
  try {
    const url = new URL(origin);
    return url.protocol === "http:" && ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
  } catch { return false; }
}

export function acceptsOrigin(request: NextRequest, origin: string) {
  const received = request.nextUrl.origin;
  return origin === received || origin === process.env.WHISPERER_PUBLIC_ORIGIN ||
    (isLoopbackOrigin(origin) && isLoopbackOrigin(received) && new URL(origin).port === new URL(received).port);
}
