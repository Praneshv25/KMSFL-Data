import type { RequestHandler } from "./$types";
import { env } from "$env/dynamic/private";
import { GoogleAuth, type IdTokenClient } from "google-auth-library";

/**
 * Server-side proxy: /api/* -> $BACKEND_URL/api/*
 *
 * In production (Cloud Run), BACKEND_URL points at the private backend service
 * and BACKEND_AUDIENCE is set to the same URL. We mint a short-lived ID token
 * via the Cloud Run metadata server and forward it as a Bearer header, which
 * satisfies the backend service's IAM "Cloud Run Invoker" check.
 *
 * For local dev, leave BACKEND_AUDIENCE unset and point BACKEND_URL at
 * http://localhost:8000 — requests go through unauthenticated.
 */

const BACKEND_URL = (env.BACKEND_URL ?? "http://localhost:8000").replace(/\/$/, "");
const BACKEND_AUDIENCE = env.BACKEND_AUDIENCE ?? "";

let cachedClient: IdTokenClient | null = null;

async function getIdTokenClient(): Promise<IdTokenClient | null> {
    if (!BACKEND_AUDIENCE) return null;
    if (cachedClient) return cachedClient;
    const auth = new GoogleAuth();
    cachedClient = await auth.getIdTokenClient(BACKEND_AUDIENCE);
    return cachedClient;
}

const HOP_BY_HOP = new Set([
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "host",
    "content-length",
]);

function filterHeaders(headers: Headers): Record<string, string> {
    const out: Record<string, string> = {};
    for (const [k, v] of headers) {
        if (!HOP_BY_HOP.has(k.toLowerCase())) out[k] = v;
    }
    return out;
}

async function proxy(event: Parameters<RequestHandler>[0]): Promise<Response> {
    const { request, params, url, fetch } = event;
    const path = params.path ?? "";
    const target = `${BACKEND_URL}/api/${path}${url.search}`;

    const forwardedHeaders = filterHeaders(request.headers);

    // Inject Google-signed ID token when running in GCP.
    const client = await getIdTokenClient();
    if (client) {
        // google-auth-library v10 returns a web Headers object; older versions
        // returned a plain record. Normalize both shapes.
        const headers = await client.getRequestHeaders(target);
        if (headers instanceof Headers) {
            headers.forEach((value, key) => {
                forwardedHeaders[key] = value;
            });
        } else {
            for (const [k, v] of Object.entries(headers as Record<string, string>)) {
                if (typeof v === "string") forwardedHeaders[k] = v;
            }
        }
    }

    const init: RequestInit = {
        method: request.method,
        headers: forwardedHeaders,
    };

    if (request.method !== "GET" && request.method !== "HEAD") {
        init.body = await request.arrayBuffer();
    }

    const upstream = await fetch(target, init);

    // Stream the response body back to the caller.
    const respHeaders = new Headers();
    upstream.headers.forEach((value, key) => {
        if (!HOP_BY_HOP.has(key.toLowerCase())) respHeaders.set(key, value);
    });

    return new Response(upstream.body, {
        status: upstream.status,
        statusText: upstream.statusText,
        headers: respHeaders,
    });
}

export const GET: RequestHandler = (event) => proxy(event);
export const POST: RequestHandler = (event) => proxy(event);
export const PUT: RequestHandler = (event) => proxy(event);
export const PATCH: RequestHandler = (event) => proxy(event);
export const DELETE: RequestHandler = (event) => proxy(event);
export const OPTIONS: RequestHandler = (event) => proxy(event);
