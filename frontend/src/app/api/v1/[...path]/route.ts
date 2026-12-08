import { NextRequest } from "next/server";

export const dynamic = "force-dynamic";

function getBackendBaseUrl(): string {
  const raw =
    process.env.BACKEND_URL ||
    process.env.NEXT_PUBLIC_API_BASE_URL ||
    (process.env.RENDER === "true"
      ? "https://app-abogado-ecuador-backend.onrender.com"
      : "http://localhost:8000");
  const trimmed = raw.trim().replace(/\/+$/, "");
  if (!/^https?:\/\//i.test(trimmed)) {
    return `https://${trimmed}`;
  }
  return trimmed;
}

const TRANSIENT_GATEWAY_STATUSES = new Set([502, 503, 504]);
const RETRY_DELAYS_MS = [2500, 4000, 6000, 8000, 10000];

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function proxyRequest(
  request: NextRequest,
  context: { params: { path: string[] } }
) {
  const backendBase = getBackendBaseUrl();
  const path = context.params.path.join("/");
  const search = request.nextUrl.search || "";
  const targetUrl = `${backendBase}/api/v1/${path}${search}`;

  const headers = new Headers();
  const contentType = request.headers.get("content-type");
  if (contentType) headers.set("content-type", contentType);
  const appPin = request.headers.get("x-app-pin");
  if (appPin) headers.set("x-app-pin", appPin);
  const accept = request.headers.get("accept");
  if (accept) headers.set("accept", accept);

  const isIdempotent = request.method === "GET" || request.method === "HEAD";
  const bodyBuffer =
    !isIdempotent ? await request.arrayBuffer() : undefined;

  const maxAttempts = isIdempotent ? RETRY_DELAYS_MS.length + 1 : 1;
  let lastErr: unknown = null;

  for (let attempt = 0; attempt < maxAttempts; attempt++) {
    const init: RequestInit = {
      method: request.method,
      headers,
      cache: "no-store",
      signal: AbortSignal.timeout(isIdempotent ? 30000 : 145000),
    };
    if (bodyBuffer !== undefined) {
      init.body = bodyBuffer;
    }

    try {
      const upstream = await fetch(targetUrl, init);
      const upContentType = upstream.headers.get("content-type") || "";

      if (
        isIdempotent &&
        TRANSIENT_GATEWAY_STATUSES.has(upstream.status) &&
        attempt < maxAttempts - 1
      ) {
        await sleep(RETRY_DELAYS_MS[attempt]);
        continue;
      }

      if (upstream.status >= 500 && upContentType.includes("text/html")) {
        return Response.json(
          {
            detail: `El servicio Backend respondió HTTP ${upstream.status} mientras despertaba o reiniciaba (${backendBase}). Intenta recargar en unos segundos.`,
          },
          { status: upstream.status }
        );
      }

      const resHeaders = new Headers();
      if (upContentType) resHeaders.set("content-type", upContentType);
      const disposition = upstream.headers.get("content-disposition");
      if (disposition) resHeaders.set("content-disposition", disposition);
      const cacheControl = upstream.headers.get("cache-control");
      if (cacheControl) resHeaders.set("cache-control", cacheControl);

      const buffer = await upstream.arrayBuffer();
      return new Response(buffer, {
        status: upstream.status,
        headers: resHeaders,
      });
    } catch (err) {
      lastErr = err;
      if (isIdempotent && attempt < maxAttempts - 1) {
        await sleep(RETRY_DELAYS_MS[attempt]);
        continue;
      }
    }
  }

  const isTimeout =
    lastErr instanceof Error &&
    (lastErr.name === "TimeoutError" || lastErr.name === "AbortError");
  const msg = lastErr instanceof Error ? lastErr.message : "Error de conexión";
  return Response.json(
    {
      detail: isTimeout
        ? "La operación tardó demasiado en responder desde el Backend. Intenta nuevamente."
        : `No se pudo conectar con el Backend (${backendBase}). Si está en plan gratuito de Render puede estar despertando (espera 30s y reintenta), o revisa NEXT_PUBLIC_API_BASE_URL en el Frontend. (${msg})`,
    },
    { status: isTimeout ? 504 : 502 }
  );
}

export const GET = proxyRequest;
export const POST = proxyRequest;
export const PATCH = proxyRequest;
export const PUT = proxyRequest;
export const DELETE = proxyRequest;
