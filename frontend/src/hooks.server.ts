import { redirect, type Handle } from "@sveltejs/kit";
import { env } from "$env/dynamic/private";
import { createHmac, timingSafeEqual } from "node:crypto";

export const AUTH_COOKIE = "ff_auth";

/**
 * Derive a cookie token from the current SITE_PASSWORD so:
 *   1. The client never stores the raw password.
 *   2. Rotating SITE_PASSWORD automatically invalidates all existing sessions.
 *   3. Without SITE_PASSWORD, forging the cookie is infeasible.
 */
export function expectedAuthToken(): string | null {
    const password = env.SITE_PASSWORD;
    if (!password) return null;
    return createHmac("sha256", password).update("ff-site-auth-v1").digest("hex");
}

export function isAuthenticated(token: string | undefined): boolean {
    if (!token) return false;
    const expected = expectedAuthToken();
    if (!expected) return false;
    const a = Buffer.from(token);
    const b = Buffer.from(expected);
    if (a.length !== b.length) return false;
    return timingSafeEqual(a, b);
}

const PUBLIC_PATHS = new Set<string>(["/login"]);

function isPublic(pathname: string): boolean {
    if (PUBLIC_PATHS.has(pathname)) return true;
    // SvelteKit internal assets that must always load
    if (pathname.startsWith("/_app/")) return true;
    if (pathname.startsWith("/favicon")) return true;
    return false;
}

export const handle: Handle = async ({ event, resolve }) => {
    const token = event.cookies.get(AUTH_COOKIE);
    const authed = isAuthenticated(token);
    event.locals.authed = authed;

    const { pathname, search } = event.url;

    if (!authed && !isPublic(pathname)) {
        const next = encodeURIComponent(pathname + search);
        throw redirect(303, `/login?next=${next}`);
    }

    if (authed && pathname === "/login") {
        throw redirect(303, "/");
    }

    return resolve(event);
};
