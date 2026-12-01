import { createFileRoute } from "@tanstack/react-router";

async function proxyToPi(request: Request, splat: string | undefined) {
  const piBaseUrl = process.env.PI_API_URL?.replace(/\/+$/, "");
  const piSecret = process.env.PI_API_SECRET ?? "";

  if (!piBaseUrl) {
    return Response.json(
      { detail: "PI_API_URL is not configured." },
      { status: 500 },
    );
  }

  const incomingUrl = new URL(request.url);
  const targetUrl = `${piBaseUrl}/api/${splat ?? ""}${incomingUrl.search}`;

  const headers = new Headers();
  headers.set("x-api-key", piSecret);
  headers.set("ngrok-skip-browser-warning", "true");

  const contentType = request.headers.get("content-type");
  if (contentType) {
    headers.set("content-type", contentType);
  }

  const init: RequestInit = {
    method: request.method,
    headers,
  };

  if (request.method !== "GET" && request.method !== "HEAD") {
    init.body = await request.text();
  }

  try {
    const upstream = await fetch(targetUrl, init);
    const body = await upstream.text();

    return new Response(body, {
      status: upstream.status,
      headers: {
        "content-type": upstream.headers.get("content-type") ?? "application/json",
      },
    });
  } catch (err) {
    return Response.json(
      { detail: `Could not reach Raspberry Pi backend: ${String(err)}` },
      { status: 502 },
    );
  }
}

export const Route = createFileRoute("/api/$")({
  server: {
    handlers: {
      GET: ({ request, params }) => proxyToPi(request, params._splat),
      POST: ({ request, params }) => proxyToPi(request, params._splat),
    },
  },
});