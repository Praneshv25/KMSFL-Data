<script lang="ts">
    import GlassCard from "$lib/components/GlassCard.svelte";
    import { ignite } from "$lib/actions";
    import { spring } from "svelte/motion";

    const API_BASE = "/api";

    // Get data from load function
    let { data } = $props();

    // Champions from API
    const champions = data.champions || [];

    let selectedYear = $state<number | null>(null);
    let bracketData = $state<any>(null);
    let loadingBracket = $state(false);

    // Spring physics for card expansion
    const cardScale = spring(1, { stiffness: 0.1, damping: 0.3 });

    async function selectYear(year: number) {
        if (selectedYear === year) {
            selectedYear = null;
            bracketData = null;
            cardScale.set(1);
        } else {
            selectedYear = year;
            cardScale.set(1.05);

            // Fetch bracket data
            loadingBracket = true;
            try {
                const res = await fetch(`${API_BASE}/playoff-bracket/${year}`);
                const data = await res.json();
                bracketData = data.brackets;
            } catch (err) {
                console.error("Failed to load bracket:", err);
                bracketData = null;
            }
            loadingBracket = false;
        }
    }

    // Get Championship bracket rounds in order
    function getChampionshipRounds(brackets: any) {
        if (!brackets?.Championship) return [];
        const roundOrder = ["Round 1", "Round 2", "Championship"];
        return roundOrder.filter((r) => brackets.Championship[r]);
    }
</script>

<svelte:head>
    <title>Hall of Champions</title>
    <meta
        name="description"
        content="Trophy wall - Every champion from 2019 to present"
    />
</svelte:head>

<div class="container mx-auto px-3 md:px-6 pt-6">
    <!-- Header -->
    <header class="text-center mb-8">
        <h1
            class="text-5xl md:text-6xl"
            style="font-family: 'Luckiest Guy', cursive;"
        >
            <span class="text-4xl mr-2">🏆</span>
            <span class="text-gradient-gold">Hall of Champions</span>
        </h1>
    </header>

    <!-- Trophy Grid -->
    <section class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6 mb-16">
        {#each champions as champ}
            {@const isSelected = selectedYear === champ.year}
            <button
                onclick={() => selectYear(champ.year)}
                class="text-left w-full transition-transform duration-300 {isSelected
                    ? 'scale-105 z-10'
                    : ''}"
            >
                <GlassCard variant="gold" hover={true}>
                    <div class="relative">
                        <!-- Year Badge - glassy orb behind team name -->
                        <div
                            class="year-orb absolute -top-4 left-1 md:-top-5 md:-left-4 w-20 h-20 md:w-24 md:h-24 rounded-full flex items-center justify-center z-0 pointer-events-none"
                        >
                            <span
                                class="text-2xl md:text-3xl tracking-wide text-amber-100/85"
                                style="font-family: 'Luckiest Guy', cursive; text-shadow: 0 2px 10px rgba(0,0,0,0.55), 0 0 18px rgba(251,146,60,0.4);"
                            >
                                {champ.year}
                            </span>
                        </div>

                        <div class="pt-8 md:pt-10 relative z-10">
                            <!-- Team Name with Ember Effect -->
                            <h2
                                class="text-2xl font-bold text-white mb-2"
                                style="font-family: 'Luckiest Guy', cursive;"
                                use:ignite
                            >
                                {champ.team}
                            </h2>

                            <!-- Owner & Record -->
                            <div
                                class="flex items-center justify-between text-white/70"
                            >
                                <span class="flex items-center gap-2">
                                    <span class="text-xl">👑</span>
                                    {champ.owner}
                                </span>
                                <span
                                    class="font-mono text-sm bg-white/10 px-3 py-1 rounded-full"
                                >
                                    {champ.record}
                                </span>
                            </div>
                        </div>

                        <!-- Expanded Details -->
                        {#if isSelected}
                            <div class="mt-6 pt-4 border-t border-white/10">
                                <div class="grid grid-cols-2 gap-4 text-sm">
                                    <div class="text-center">
                                        <div
                                            class="text-2xl font-bold text-water"
                                        >
                                            {champ.avg_points}
                                        </div>
                                        <div class="text-white/50">Avg PPG</div>
                                    </div>
                                    <div class="text-center">
                                        <div
                                            class="text-2xl font-bold text-fire"
                                        >
                                            {champ.avg_playoff_points || "N/A"}
                                        </div>
                                        <div class="text-white/50">
                                            Playoff Avg
                                        </div>
                                    </div>
                                </div>
                                <p
                                    class="mt-4 text-white/50 text-sm text-center"
                                >
                                    ↓ Scroll to view playoff bracket
                                </p>
                            </div>
                        {/if}
                    </div>
                </GlassCard>
            </button>
        {/each}
    </section>

    <!-- Playoff Bracket Section -->
    <section class="mb-16">
        <h2
            class="text-3xl text-center mb-8"
            style="font-family: 'Luckiest Guy', cursive;"
        >
            {selectedYear ? `${selectedYear} Playoff Bracket` : "Select a Year"}
        </h2>

        <div class="max-w-5xl mx-auto">
            {#if !selectedYear}
                <GlassCard variant="neutral">
                    <div class="text-center py-12 text-white/40">
                        <p class="text-lg">
                            Click a championship card above to view the playoff
                            bracket
                        </p>
                    </div>
                </GlassCard>
            {:else if loadingBracket}
                <GlassCard variant="neutral">
                    <div class="text-center py-12 text-white/40">
                        <p class="text-lg">Loading bracket...</p>
                    </div>
                </GlassCard>
            {:else if bracketData?.Championship}
                <!-- Championship Bracket -->
                <GlassCard variant="gold">
                    <h3
                        class="text-xl font-bold text-center mb-6 text-yellow-400"
                    >
                        🏆 Championship Bracket
                    </h3>
                    <div class="bracket-container">
                        {#each getChampionshipRounds(bracketData) as roundName, idx}
                            <div class="bracket-round">
                                <div class="round-header">{roundName}</div>
                                {#each bracketData.Championship[roundName] as matchup}
                                    <div
                                        class="matchup-card"
                                        class:two-week={matchup.is_two_week}
                                    >
                                        {#if matchup.is_two_week}
                                            <!-- Two-week matchup -->
                                            <div class="weeks-label">
                                                Weeks {matchup.weeks?.join("-")}
                                            </div>
                                            <div
                                                class="team-row {matchup.winner ===
                                                matchup.home_team
                                                    ? 'winner'
                                                    : ''}"
                                            >
                                                <span class="team-name"
                                                    >{matchup.home_team}</span
                                                >
                                                <span class="score total"
                                                    >{matchup.home_total?.toFixed(2) ??
                                                        matchup.home_total}</span
                                                >
                                            </div>
                                            <div class="week-breakdown">
                                                {#each matchup.week_scores as ws}
                                                    <span
                                                        >W{ws.week}: {ws.home_score?.toFixed(2) ??
                                                            ws.home_score}</span
                                                    >
                                                {/each}
                                            </div>
                                            <div
                                                class="team-row {matchup.winner ===
                                                matchup.away_team
                                                    ? 'winner'
                                                    : ''}"
                                            >
                                                <span class="team-name"
                                                    >{matchup.away_team}</span
                                                >
                                                <span class="score total"
                                                    >{matchup.away_total?.toFixed(2) ??
                                                        matchup.away_total}</span
                                                >
                                            </div>
                                            <div class="week-breakdown">
                                                {#each matchup.week_scores as ws}
                                                    <span
                                                        >W{ws.week}: {ws.away_score?.toFixed(2) ??
                                                            ws.away_score}</span
                                                    >
                                                {/each}
                                            </div>
                                        {:else}
                                            <!-- Single-week matchup -->
                                            <div
                                                class="team-row {matchup.winner ===
                                                matchup.home_team
                                                    ? 'winner'
                                                    : ''}"
                                            >
                                                <span class="team-name"
                                                    >{matchup.home_team}</span
                                                >
                                                <span class="score"
                                                    >{matchup.home_score?.toFixed(2) ??
                                                        matchup.home_score}</span
                                                >
                                            </div>
                                            <div
                                                class="team-row {matchup.winner ===
                                                matchup.away_team
                                                    ? 'winner'
                                                    : ''}"
                                            >
                                                <span class="team-name"
                                                    >{matchup.away_team}</span
                                                >
                                                <span class="score"
                                                    >{matchup.away_score?.toFixed(2) ??
                                                        matchup.away_score}</span
                                                >
                                            </div>
                                        {/if}
                                    </div>
                                {/each}
                            </div>
                            {#if idx < getChampionshipRounds(bracketData).length - 1}
                                <div class="bracket-connector">→</div>
                            {/if}
                        {/each}
                    </div>
                </GlassCard>
            {:else}
                <GlassCard variant="neutral">
                    <div class="text-center py-12 text-white/40">
                        <p class="text-lg">
                            No bracket data available for {selectedYear}
                        </p>
                    </div>
                </GlassCard>
            {/if}
        </div>
    </section>
</div>

<style>
    .text-gradient-gold {
        background: linear-gradient(135deg, #ffd700, #ffa500, #ff8c00);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        background-clip: text;
    }

    .year-orb {
        background:
            radial-gradient(
                circle at 30% 25%,
                rgba(255, 255, 255, 0.35) 0%,
                rgba(253, 224, 71, 0.25) 25%,
                rgba(251, 146, 60, 0.28) 60%,
                rgba(194, 65, 12, 0.2) 85%,
                rgba(120, 53, 15, 0.12) 100%
            );
        backdrop-filter: blur(10px) saturate(170%);
        -webkit-backdrop-filter: blur(10px) saturate(170%);
        border: 1px solid rgba(251, 146, 60, 0.4);
        box-shadow:
            inset 0 1px 0 rgba(255, 255, 255, 0.45),
            inset 0 -10px 20px rgba(194, 65, 12, 0.3),
            0 8px 28px rgba(251, 146, 60, 0.3),
            0 0 0 1px rgba(255, 255, 255, 0.05);
        transition:
            transform 0.3s ease,
            box-shadow 0.3s ease;
    }

    .year-orb::after {
        content: "";
        position: absolute;
        top: 8%;
        left: 18%;
        width: 38%;
        height: 22%;
        border-radius: 50%;
        background: radial-gradient(
            ellipse,
            rgba(255, 255, 255, 0.55) 0%,
            rgba(255, 255, 255, 0) 70%
        );
        pointer-events: none;
    }

    :global(button:hover) .year-orb {
        transform: translateY(-2px) scale(1.04);
        box-shadow:
            inset 0 1px 0 rgba(255, 255, 255, 0.55),
            inset 0 -10px 20px rgba(194, 65, 12, 0.35),
            0 10px 36px rgba(251, 146, 60, 0.5),
            0 0 0 1px rgba(255, 255, 255, 0.08);
    }

    .text-fire {
        background: linear-gradient(135deg, #ff5a00, #ffd200);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        background-clip: text;
    }

    .text-water {
        background: linear-gradient(135deg, #4facfe, #00f2fe);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        background-clip: text;
    }

    .bracket-container {
        display: flex;
        align-items: flex-start;
        justify-content: center;
        gap: 0.5rem;
        overflow-x: auto;
        padding: 1rem 0;
    }

    .bracket-round {
        display: flex;
        flex-direction: column;
        gap: 1rem;
        min-width: 200px;
    }

    .round-header {
        text-align: center;
        font-weight: bold;
        color: rgba(255, 255, 255, 0.7);
        padding-bottom: 0.5rem;
        border-bottom: 1px solid rgba(255, 255, 255, 0.2);
        margin-bottom: 0.5rem;
    }

    .matchup-card {
        background: rgba(0, 0, 0, 0.3);
        border-radius: 8px;
        padding: 0.5rem;
        border: 1px solid rgba(255, 255, 255, 0.1);
    }

    .team-row {
        display: flex;
        justify-content: space-between;
        padding: 0.4rem 0.6rem;
        border-radius: 4px;
        font-size: 0.85rem;
        transition: background 0.2s;
    }

    .team-row.winner {
        background: rgba(34, 197, 94, 0.3);
        font-weight: bold;
    }

    .team-name {
        flex: 1;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        margin-right: 0.5rem;
    }

    .score {
        font-family: monospace;
        font-weight: bold;
    }

    .bracket-connector {
        display: flex;
        align-items: center;
        color: rgba(255, 255, 255, 0.4);
        font-size: 1.5rem;
        padding-top: 2rem;
    }

    /* Two-week playoff styles */
    .matchup-card.two-week {
        padding: 0.75rem;
    }

    .weeks-label {
        text-align: center;
        font-size: 0.7rem;
        color: rgba(255, 215, 0, 0.8);
        margin-bottom: 0.5rem;
        font-weight: bold;
        text-transform: uppercase;
        letter-spacing: 0.05em;
    }

    .week-breakdown {
        display: flex;
        gap: 0.75rem;
        padding: 0.2rem 0.6rem;
        font-size: 0.7rem;
        color: rgba(255, 255, 255, 0.5);
        font-family: monospace;
    }

    .score.total {
        color: #ffd700;
        font-size: 0.95rem;
    }
</style>
