import { fail, redirect, type Actions } from "@sveltejs/kit";
import { env } from "$env/dynamic/private";
import { AUTH_COOKIE, expectedAuthToken } from "../../hooks.server";
import type { PageServerLoad } from "./$types";

const COOKIE_MAX_AGE_DAYS = 30;

export const load: PageServerLoad = async ({ url, locals }) => {
    if (locals.authed) {
        throw redirect(303, url.searchParams.get("next") || "/");
    }
    return { configured: Boolean(env.SITE_PASSWORD) };
};

export const actions: Actions = {
    default: async ({ request, cookies, url }) => {
        const form = await request.formData();
        const password = (form.get("password") ?? "").toString();
        const nextRaw = (form.get("next") ?? "").toString();

        if (!env.SITE_PASSWORD) {
            return fail(500, {
                error:
                    "Site password is not configured. Set SITE_PASSWORD in frontend/.env and restart the dev server.",
            });
        }

        if (!password) {
            return fail(400, { error: "Password is required." });
        }

        // Timing-safe compare against the configured password
        const a = Buffer.from(password);
        const b = Buffer.from(env.SITE_PASSWORD);
        const same = a.length === b.length &&
            a.every((byte, i) => byte === b[i]);
        if (!same) {
            return fail(401, { error: "Incorrect password." });
        }

        const token = expectedAuthToken();
        if (!token) {
            return fail(500, { error: "Unable to generate auth token." });
        }

        cookies.set(AUTH_COOKIE, token, {
            path: "/",
            httpOnly: true,
            sameSite: "lax",
            secure: url.protocol === "https:",
            maxAge: 60 * 60 * 24 * COOKIE_MAX_AGE_DAYS,
        });

        const next = nextRaw && nextRaw.startsWith("/") && !nextRaw.startsWith("//")
            ? nextRaw
            : "/";
        throw redirect(303, next);
    },
};
