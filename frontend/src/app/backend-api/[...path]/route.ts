/**
 * Same-origin development proxy for the FastAPI backend.
 *
 * The frontend calls /backend-api/* (same origin, no CORS). This route handler
 * forwards the request server-side to the backend (http://127.0.0.1:8010/api/*)
 * so the browser never makes a cross-origin request and the frontend doesn't
 * depend on the backend emitting CORS headers. Production calls the backend
 * directly via apiFetch (base URL from runtime settings).
 */

import { NextResponse } from "next/server";
import { env } from "@/lib/env";

const BACKEND_API = `${env.apiBaseUrl}/api`;

async function proxy(request: Request, pathSegments: string[]): Promise<Response> {
  const url = `${BACKEND_API}/${pathSegments.join("/")}${new URL(request.url).search}`;
  const init: RequestInit = {
    method: request.method,
    headers: Object.fromEntries(request.headers.entries()),
  };
  if (request.method !== "GET" && request.method !== "HEAD") {
    init.body = await request.arrayBuffer();
  }

  const backendRes = await fetch(url, init);
  const body = await backendRes.arrayBuffer();
  const headers = new Headers(backendRes.headers);
  headers.delete("content-length");
  headers.delete("transfer-encoding");

  // 204/205/304 (and HEAD) must not carry a body. Passing one made Next throw,
  // which surfaced a 500 for a DELETE that had actually succeeded.
  const nullBody =
    request.method === "HEAD" || [204, 205, 304].includes(backendRes.status);

  return new NextResponse(nullBody ? null : body, {
    status: backendRes.status,
    statusText: backendRes.statusText,
    headers,
  });
}

export const dynamic = "force-dynamic";

export async function GET(
  request: Request,
  { params }: { params: Promise<{ path: string[] }> },
) {
  return proxy(request, (await params).path);
}
export async function POST(
  request: Request,
  { params }: { params: Promise<{ path: string[] }> },
) {
  return proxy(request, (await params).path);
}
export async function PUT(
  request: Request,
  { params }: { params: Promise<{ path: string[] }> },
) {
  return proxy(request, (await params).path);
}
export async function PATCH(
  request: Request,
  { params }: { params: Promise<{ path: string[] }> },
) {
  return proxy(request, (await params).path);
}
export async function DELETE(
  request: Request,
  { params }: { params: Promise<{ path: string[] }> },
) {
  return proxy(request, (await params).path);
}
export async function HEAD(
  request: Request,
  { params }: { params: Promise<{ path: string[] }> },
) {
  return proxy(request, (await params).path);
}
export async function OPTIONS() {
  return new NextResponse(null, { status: 204 });
}
