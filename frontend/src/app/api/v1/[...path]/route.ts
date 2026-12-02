import { NextRequest } from "next/server";

export const dynamic = "force-dynamic";

function getBackendBaseUrl(): string {
  const raw =
    process.env.BACKEND_URL ||
    process.env.NEXT_PUBLIC_API_BASE_URL ||
    "http://localhost:8000";
  const trimmed = raw.trim().replace(/\/+$/, "");
  if (!/^https?:\/\//i.test(trimmed)) {
    return `https://${trimmed}`;
  }
  return trimmed;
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

  const init: RequestInit = {
    method: request.method,
    headers,
    cache: "no-store",
  };

  if (request.method !== "GET" && request.method !== "HEAD") {
    init.body = await request.arrayBuffer();
  }

  try {
    const upstream = await fetch(targetUrl, {
      ...init,
      signal: AbortSignal.timeout(95000),
    });
    const resHeaders = new Headers();
    const upContentType = upstream.headers.get("content-type");
    if (upContentType) resHeaders.set("content-type", upContentType);
    const disposition = upstream.headers.get("content-disposition");
    if (disposition) resHeaders.set("content-disposition", disposition);

    const buffer = await upstream.arrayBuffer();
    return new Response(buffer, {
      status: upstream.status,
      headers: resHeaders,
    });
  } catch (err) {
    const isTimeout = err instanceof Error && (err.name === "TimeoutError" || err.name === "AbortError");
    const msg = err instanceof Error ? err.message : "Error de conexión";
    return Response.json(
      {
        detail: isTimeout
          ? "La operación tardó más de 95 segundos en responder desde el Backend. Intenta nuevamente o sube un documento más liviano."
          : `No se pudo conectar con el Backend (${backendBase}). Si está en plan gratuito de Render puede estar despertando (espera 30s y recarga), o revisa NEXT_PUBLIC_API_BASE_URL en el Frontend. (${msg})`,
      },
      { status: isTimeout ? 504 : 502 }
    );
  }
}

export const GET = proxyRequest;
export const POST = proxyRequest;
export const PATCH = proxyRequest;
export const PUT = proxyRequest;
export const DELETE = proxyRequest;
