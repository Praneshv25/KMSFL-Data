<script lang="ts">
    import { enhance } from "$app/forms";
    import { page } from "$app/stores";
    import { onMount } from "svelte";
    import GlassCard from "$lib/components/GlassCard.svelte";

    let { form, data } = $props();

    let submitting = $state(false);
    let password = $state("");
    let passwordInput = $state<HTMLInputElement | null>(null);

    const next = $derived($page.url.searchParams.get("next") || "/");

    onMount(() => passwordInput?.focus());
</script>

<svelte:head>
    <title>Enter the League | The Elemental League</title>
    <meta name="robots" content="noindex, nofollow" />
</svelte:head>

<div class="login-wrap">
    <div class="login-inner">
        <div class="text-center mb-8">
            <h1
                class="text-5xl md:text-6xl"
                style="font-family: 'Luckiest Guy', cursive;"
            >
                <span class="text-gradient-gold">The Elemental League</span>
            </h1>
            <p class="text-white/50 mt-3 text-sm tracking-wide uppercase">
                Members only
            </p>
        </div>

        <GlassCard variant="gold" hover={false}>
            {#if !data.configured}
                <div
                    class="mb-4 rounded-lg border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-sm text-amber-100"
                >
                    <strong>Setup needed.</strong> Add
                    <code class="font-mono text-amber-200">SITE_PASSWORD</code>
                    to <code class="font-mono text-amber-200"
                        >frontend/.env</code
                    > and restart the dev server.
                </div>
            {/if}

            <form
                method="POST"
                use:enhance={() => {
                    submitting = true;
                    return async ({ update }) => {
                        await update({ reset: false });
                        submitting = false;
                    };
                }}
                class="space-y-5"
            >
                <input type="hidden" name="next" value={next} />

                <label class="block">
                    <span
                        class="block text-xs uppercase tracking-widest text-white/60 mb-2"
                    >
                        Password
                    </span>
                    <input
                        bind:this={passwordInput}
                        type="password"
                        name="password"
                        autocomplete="current-password"
                        required
                        bind:value={password}
                        class="w-full rounded-xl border border-white/10 bg-white/5 px-4 py-3 text-white placeholder-white/30 outline-none transition focus:border-amber-400/60 focus:bg-white/10 focus:ring-2 focus:ring-amber-400/20"
                        placeholder="Enter the secret phrase"
                    />
                </label>

                {#if form?.error}
                    <div
                        class="rounded-lg border border-red-500/40 bg-red-500/10 px-4 py-2 text-sm text-red-200"
                        role="alert"
                    >
                        {form.error}
                    </div>
                {/if}

                <button
                    type="submit"
                    disabled={submitting || !password}
                    class="w-full rounded-xl bg-gradient-to-r from-amber-500 via-orange-500 to-amber-600 px-4 py-3 font-bold text-black shadow-lg shadow-amber-500/30 transition hover:shadow-amber-500/50 disabled:cursor-not-allowed disabled:opacity-50"
                    style="font-family: 'Luckiest Guy', cursive; letter-spacing: 0.05em;"
                >
                    {submitting ? "Verifying..." : "Enter"}
                </button>
            </form>
        </GlassCard>

        <p class="mt-6 text-center text-xs text-white/30">
            Session is remembered on this device for 30 days.
        </p>
    </div>
</div>

<style>
    .login-wrap {
        min-height: 100vh;
        width: 100%;
        display: flex;
        align-items: center;
        justify-content: center;
        padding: 1.5rem;
        box-sizing: border-box;
    }
    .login-inner {
        width: 100%;
        max-width: 28rem;
    }
    .text-gradient-gold {
        background: linear-gradient(135deg, #ffd700, #ffa500, #ff8c00);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        background-clip: text;
    }
</style>
