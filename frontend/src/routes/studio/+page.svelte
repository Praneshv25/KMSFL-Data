<script lang="ts">
    import GlassCard from "$lib/components/GlassCard.svelte";
    import { ripple } from "$lib/actions";

    const API_BASE = "/api";

    let query = $state("");
    let isLoading = $state(false);
    let result = $state<{
        answer: string;
        data?: Record<string, unknown>[] | null;
        query_type?: string;
        sql_query?: string;
    } | null>(null);
    let error = $state<string | null>(null);

    // Example queries for inspiration
    const exampleQueries = [
        "Average PPG by manager per season",
        "Who has the most all-time wins?",
        "What's each manager's playoff record?",
        "Which draft position produces the most championships?",
    ];

    async function submitQuery() {
        if (!query.trim()) return;

        isLoading = true;
        error = null;
        result = null;

        try {
            const response = await fetch(`${API_BASE}/studio/generate`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ query }),
            });

            if (!response.ok) {
                const errorData = await response.json();
                throw new Error(
                    errorData.detail || "Failed to generate response",
                );
            }

            result = await response.json();
        } catch (e) {
            error =
                e instanceof Error
                    ? e.message
                    : "Failed to process query. Please try again.";
        } finally {
            isLoading = false;
        }
    }

    function setExampleQuery(q: string) {
        query = q;
    }

    // Get column headers from data
    function getColumns(data: Record<string, unknown>[]): string[] {
        if (!data || data.length === 0) return [];
        return Object.keys(data[0]);
    }

    // Format cell value for display
    function formatValue(value: unknown): string {
        if (value === null || value === undefined) return "-";
        if (typeof value === "number") {
            return Number.isInteger(value)
                ? value.toString()
                : value.toFixed(2);
        }
        return String(value);
    }

    // Auto-grow the textarea so long questions wrap instead of truncating.
    // Respects the 72px min-height set in the class so the placeholder has
    // room to breathe on mobile.
    function autoGrow(event: Event) {
        const el = event.currentTarget as HTMLTextAreaElement;
        el.style.height = "auto";
        const h = Math.max(72, Math.min(el.scrollHeight, 240));
        el.style.height = `${h}px`;
    }
</script>

<svelte:head>
    <title>Ask Madden</title>
</svelte:head>

<div class="container mx-auto px-3 md:px-6 pt-6 max-w-4xl">
    <header class="text-center mb-8">
        <h1
            class="text-5xl md:text-6xl"
            style="font-family: 'Luckiest Guy', cursive;"
        >
            <span class="text-4xl mr-2">✨</span>
            <span class="text-gradient-mythic">Ask Madden</span>
        </h1>
    </header>

    <!-- Query Input -->
    <GlassCard variant="mythic" class="mb-8">
        <form
            onsubmit={(e) => {
                e.preventDefault();
                submitQuery();
            }}
        >
            <label for="query" class="block text-white/70 mb-2 text-sm"
                >Ask a question about your league:</label
            >
            <div class="flex flex-col sm:flex-row gap-3 sm:gap-4 sm:items-start">
                <textarea
                    id="query"
                    bind:value={query}
                    oninput={autoGrow}
                    onkeydown={(e) => {
                        if (e.key === "Enter" && !e.shiftKey) {
                            e.preventDefault();
                            submitQuery();
                        }
                    }}
                    rows="2"
                    placeholder="e.g., Who has the worst luck in fantasy football?"
                    class="flex-1 w-full min-h-[72px] px-4 py-3 bg-white/5 border border-white/10 rounded-xl
            text-white placeholder:text-white/30
            focus:outline-none focus:border-orange-500/50 focus:ring-2 focus:ring-orange-500/20
            transition-all resize-none overflow-hidden leading-relaxed"
                ></textarea>
                <button
                    type="submit"
                    disabled={isLoading || !query.trim()}
                    use:ripple
                    class="w-full sm:w-auto shrink-0 px-5 py-3 bg-orange-600/40 hover:bg-orange-600/60 disabled:opacity-50
            disabled:cursor-not-allowed rounded-xl font-medium transition-all whitespace-nowrap"
                >
                    {isLoading ? "🎧 Consulting..." : "🎧 Ask Madden"}
                </button>
            </div>
        </form>

        <!-- Example Queries -->
        <div class="mt-4">
            <p class="text-white/40 text-xs mb-2">Try these:</p>
            <div class="flex flex-wrap gap-2">
                {#each exampleQueries as example}
                    <button
                        onclick={() => setExampleQuery(example)}
                        class="px-3 py-1 bg-white/5 hover:bg-white/10 rounded-full text-xs text-white/60 hover:text-white transition-all"
                    >
                        {example}
                    </button>
                {/each}
            </div>
        </div>
    </GlassCard>

    <!-- Results -->
    {#if isLoading}
        <GlassCard variant="neutral">
            <div class="text-center py-12">
                <div class="text-4xl mb-4 animate-bounce">🎧</div>
                <p class="text-white/60">
                    Madden is reviewing the game film...
                </p>
                <p class="text-white/40 text-sm mt-2">
                    This can take a minute or two, longest on the first
                    question after a quiet spell.
                </p>
            </div>
        </GlassCard>
    {:else if error}
        <GlassCard variant="fire">
            <div class="text-center py-8">
                <div class="text-4xl mb-4">❌</div>
                <p class="text-red-400">{error}</p>
            </div>
        </GlassCard>
    {:else if result}
        <!-- Madden's Commentary -->
        <GlassCard variant="mythic" class="mb-6">
            <div class="flex items-start gap-4">
                <div class="text-4xl">🎧</div>
                <div class="flex-1">
                    <h3 class="text-lg font-bold text-orange-300 mb-3">
                        Madden's Take
                    </h3>
                    <p class="text-white/80 whitespace-pre-line">
                        {result.answer}
                    </p>
                </div>
            </div>
        </GlassCard>

        <!-- Data Table -->
        {#if result.data && result.data.length > 0}
            <GlassCard variant="neutral">
                <h3
                    class="text-lg font-bold text-white/80 mb-4 flex items-center gap-2"
                >
                    📊 The Numbers
                    <span class="text-xs font-normal text-white/40">
                        ({result.data.length} rows)
                    </span>
                </h3>
                <div class="overflow-x-auto">
                    <table class="w-full">
                        <thead>
                            <tr
                                class="text-white/60 text-sm border-b border-white/10"
                            >
                                {#each getColumns(result.data) as column}
                                    <th class="text-left py-3 px-4 capitalize">
                                        {column.replace(/_/g, " ")}
                                    </th>
                                {/each}
                            </tr>
                        </thead>
                        <tbody>
                            {#each result.data as row, i}
                                <tr
                                    class="border-b border-white/5 hover:bg-white/5 transition-colors {i ===
                                    0
                                        ? 'bg-yellow-500/10'
                                        : ''}"
                                >
                                    {#each getColumns(result.data) as column}
                                        <td
                                            class="py-3 px-4 font-mono text-sm {i ===
                                                0 && column === 'owner'
                                                ? 'font-bold text-yellow-400'
                                                : ''}"
                                        >
                                            {formatValue(row[column])}
                                        </td>
                                    {/each}
                                </tr>
                            {/each}
                        </tbody>
                    </table>
                </div>
            </GlassCard>
        {/if}
    {:else}
        <GlassCard variant="neutral">
            <div class="text-center py-12 text-white/40">
                <div class="text-4xl mb-4">🌟</div>
                <p>
                    Ask a question to unlock insights from seven years of
                    fantasy football history
                </p>
            </div>
        </GlassCard>
    {/if}

    <!-- API Notice -->
    <div class="mt-8 text-center">
        <p class="text-white/30 text-xs">
            Results may be slightly inaccurate.
        </p>
    </div>
</div>

<style>
    .text-gradient-mythic {
        background: linear-gradient(135deg, #9b59b6, #e74c3c, #f39c12);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        background-clip: text;
    }
</style>
