<script lang="ts">
    import GlassCard from "$lib/components/GlassCard.svelte";
    import { ignite } from "$lib/actions";

    // Get data from load function
    let { data } = $props();

    // Manager from API
    const manager = data.manager || {
        name: "Loading...",
        all_time_record: "0-0",
        total_wins: 0,
        total_losses: 0,
        championships: 0,
        playoff_appearances: 0,
        avg_points_for: 0,
        avg_ppg_regular: 0,
        avg_ppg_playoff: 0,
        regular_games: 0,
        playoff_games: 0,
        seasons_played: 0,
        season_history: [],
    };

    // Rivalries from API
    const rivalries = data.rivalries || [];

    // Weekly results from API
    const weeklyResults = data.weeklyResults || [];

    // Calculate win percentage
    const totalGames = manager.total_wins + manager.total_losses;
    const winPct = totalGames > 0 ? manager.total_wins / totalGames : 0;

    // Group weekly results by season for heatmap display
    interface WeekResult {
        week: number;
        result: string;
        score: number;
        opponent_score: number;
    }
    const seasonGroups: Record<number, WeekResult[]> = {};
    for (const r of weeklyResults) {
        if (!seasonGroups[r.season_year]) {
            seasonGroups[r.season_year] = [];
        }
        seasonGroups[r.season_year].push(r);
    }
    // Get sorted seasons (most recent first)
    const seasons = Object.keys(seasonGroups)
        .map(Number)
        .sort((a, b) => b - a);

    // --- Rivalry detail modal ---
    interface RivalryMatchup {
        season_year: number;
        week: number;
        bracket_type: string | null;
        round: string | null;
        game_type: string;
        manager_team: string;
        opponent_team: string;
        manager_score: number;
        opponent_score: number;
        result: "W" | "L" | "T" | "N/A";
    }

    let activeRival = $state<string | null>(null);
    let rivalMatchups = $state<RivalryMatchup[]>([]);
    let rivalLoading = $state(false);
    let rivalError = $state<string | null>(null);

    // Per-matchup roster expansion
    type RosterPlayer = {
        player_name: string;
        position: string;
        points: number;
        projected?: number;
    };
    type Roster = { starters: RosterPlayer[]; bench: RosterPlayer[] };
    type RosterBundle = {
        manager: Roster;
        opponent: Roster;
        loading: boolean;
        error: string | null;
    };
    let rosterCache = $state<Record<string, RosterBundle>>({});
    let expandedKey = $state<string | null>(null);

    function matchupKey(m: RivalryMatchup): string {
        return `${m.season_year}-${m.week}-${m.manager_team}-${m.opponent_team}`;
    }

    const positionOrder: Record<string, number> = {
        QB: 1,
        RB: 2,
        WR: 3,
        TE: 4,
        FLEX: 5,
        K: 6,
        "D/ST": 7,
        DEF: 7,
        DST: 7,
    };

    function sortByPosition(players: RosterPlayer[]): RosterPlayer[] {
        return [...(players || [])].sort((a, b) => {
            const oa = positionOrder[a.position] || 99;
            const ob = positionOrder[b.position] || 99;
            if (oa !== ob) return oa - ob;
            return (b.points || 0) - (a.points || 0);
        });
    }

    async function toggleMatchup(m: RivalryMatchup) {
        const key = matchupKey(m);
        if (expandedKey === key) {
            expandedKey = null;
            return;
        }
        expandedKey = key;
        if (rosterCache[key]) return;

        rosterCache = {
            ...rosterCache,
            [key]: {
                manager: { starters: [], bench: [] },
                opponent: { starters: [], bench: [] },
                loading: true,
                error: null,
            },
        };

        try {
            const [mgrRes, oppRes] = await Promise.all([
                fetch(
                    `/api/matchup-roster?year=${m.season_year}&week=${m.week}&team=${encodeURIComponent(m.manager_team)}`,
                ),
                fetch(
                    `/api/matchup-roster?year=${m.season_year}&week=${m.week}&team=${encodeURIComponent(m.opponent_team)}`,
                ),
            ]);
            const mgr = mgrRes.ok
                ? await mgrRes.json()
                : { starters: [], bench: [] };
            const opp = oppRes.ok
                ? await oppRes.json()
                : { starters: [], bench: [] };
            rosterCache = {
                ...rosterCache,
                [key]: {
                    manager: mgr,
                    opponent: opp,
                    loading: false,
                    error: null,
                },
            };
        } catch (err) {
            console.error("Failed to load rosters", err);
            rosterCache = {
                ...rosterCache,
                [key]: {
                    manager: { starters: [], bench: [] },
                    opponent: { starters: [], bench: [] },
                    loading: false,
                    error: "Failed to load rosters",
                },
            };
        }
    }

    async function openRival(opponent: string) {
        activeRival = opponent;
        rivalMatchups = [];
        rivalError = null;
        rivalLoading = true;
        expandedKey = null;
        rosterCache = {};
        try {
            const res = await fetch(
                `/api/rivalries/${encodeURIComponent(manager.name)}/${encodeURIComponent(opponent)}/matchups`,
            );
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            const data = await res.json();
            rivalMatchups = data.matchups || [];
        } catch (err) {
            console.error("Failed to load rivalry matchups", err);
            rivalError = "Failed to load matchups";
        } finally {
            rivalLoading = false;
        }
    }

    function closeRival() {
        activeRival = null;
        rivalMatchups = [];
        rivalError = null;
        expandedKey = null;
        rosterCache = {};
    }

    function handleBackdropKey(e: KeyboardEvent) {
        if (e.key === "Escape") closeRival();
    }

    // --- Player detail modal ---
    interface PlayerWeek {
        season: number;
        week: number;
        opponent_team?: string;
        fantasy_points_ppr?: number;
        passing_yards?: number;
        passing_tds?: number;
        interceptions?: number;
        rushing_yards?: number;
        rushing_tds?: number;
        receptions?: number;
        targets?: number;
        receiving_yards?: number;
        receiving_tds?: number;
        fg_made?: number;
        fg_att?: number;
        pat_made?: number;
        pat_att?: number;
    }
    interface PlayerSeason {
        season: number;
        games: number;
        passing_yards: number;
        passing_tds: number;
        rushing_yards: number;
        rushing_tds: number;
        receiving_yards: number;
        receiving_tds: number;
        receptions: number;
        fantasy_points_ppr: number;
        weeks: PlayerWeek[];
    }
    interface PlayerStats {
        player_name: string;
        position: string | null;
        headshot_url: string | null;
        seasons: PlayerSeason[];
        career_points: number;
        career_avg: number;
        total_games: number;
        seasons_played: number;
    }

    let selectedPlayer = $state<{
        name: string;
        position?: string;
        year: number;
        week: number;
        fantasy_points: number;
        projected?: number;
    } | null>(null);
    let playerStats = $state<PlayerStats | null>(null);
    let playerLoading = $state(false);
    let playerError = $state<string | null>(null);

    async function openPlayer(
        name: string,
        position: string | undefined,
        year: number,
        week: number,
        fantasy_points: number,
        projected?: number,
    ) {
        selectedPlayer = {
            name,
            position,
            year,
            week,
            fantasy_points,
            projected,
        };
        playerStats = null;
        playerError = null;
        playerLoading = true;
        try {
            const res = await fetch(
                `/api/player-stats/${encodeURIComponent(name)}?year=${year}`,
            );
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            playerStats = await res.json();
        } catch (err) {
            console.error("Failed to load player stats", err);
            playerError = "Failed to load player stats";
        } finally {
            playerLoading = false;
        }
    }

    function closePlayer() {
        selectedPlayer = null;
        playerStats = null;
        playerError = null;
    }

    function handlePlayerKey(e: KeyboardEvent) {
        if (e.key === "Escape") closePlayer();
    }

    function findWeek(
        stats: PlayerStats | null,
        year: number,
        week: number,
    ): PlayerWeek | null {
        if (!stats) return null;
        const season = stats.seasons.find((s) => s.season === year);
        if (!season) return null;
        return season.weeks?.find((w) => w.week === week) || null;
    }

    function gameTypeStyle(game_type: string): string {
        switch (game_type) {
            case "Championship":
                return "bg-yellow-500/15 text-yellow-300 border-yellow-500/40";
            case "Consolation":
            case "Winner's Consolation":
                return "bg-amber-600/15 text-amber-300 border-amber-600/40";
            case "Toilet Bowl":
                return "bg-orange-700/20 text-orange-300 border-orange-700/40";
            default:
                return "bg-white/5 text-white/60 border-white/15";
        }
    }
</script>

<svelte:head>
    <title>{manager.name}</title>
</svelte:head>

<div class="container mx-auto px-6 pt-12">
    <!-- Profile Header -->
    <header class="mb-12">
        <div class="flex flex-col lg:flex-row items-center gap-8">
            <!-- Avatar -->
            <div class="relative">
                <div
                    class="w-32 h-32 rounded-full bg-gradient-to-br from-orange-500/30 to-amber-500/30 flex items-center justify-center text-6xl font-bold border-4 border-white/20"
                >
                    {manager.name.charAt(0)}
                </div>
                {#if manager.championships > 0}
                    <div
                        class="absolute -bottom-2 -right-2 bg-yellow-500 rounded-full w-10 h-10 flex items-center justify-center text-xl"
                    >
                        🏆
                    </div>
                {/if}
            </div>

            <!-- Info -->
            <div class="text-center lg:text-left">
                <h1
                    class="text-4xl md:text-5xl mb-2"
                    style="font-family: 'Luckiest Guy', cursive;"
                >
                    {manager.name}
                </h1>
                <p class="text-xl text-white/60 mb-4">
                    {manager.seasons_played} seasons played
                </p>

                <div
                    class="flex flex-wrap justify-center lg:justify-start gap-3"
                >
                    <span class="px-4 py-2 bg-white/10 rounded-full text-sm">
                        {manager.seasons_played > 0
                            ? `Since ${2025 - manager.seasons_played + 1}`
                            : ""}
                    </span>
                    <span
                        class="px-4 py-2 bg-green-500/20 rounded-full text-sm text-green-400"
                    >
                        {manager.all_time_record} ({(winPct * 100).toFixed(0)}%)
                    </span>
                    <span
                        class="px-4 py-2 bg-yellow-500/20 rounded-full text-sm text-yellow-400"
                    >
                        {manager.championships}× Champion
                    </span>
                </div>
            </div>
        </div>
    </header>

    <div class="grid grid-cols-1 lg:grid-cols-3 gap-6 mb-12">
        <!-- Stats -->
        <GlassCard variant="fire">
            <h3
                class="text-lg font-bold mb-4"
                style="font-family: 'Luckiest Guy', cursive;"
            >
                Career Stats
            </h3>
            <div class="space-y-4">
                <div class="flex justify-between items-center">
                    <span class="text-white/60">Playoff Appearances</span>
                    <span class="font-bold text-xl"
                        >{manager.playoff_appearances}</span
                    >
                </div>
                <div class="flex justify-between items-center">
                    <span class="text-white/60">Avg Points/Season</span>
                    <span class="font-bold text-xl" use:ignite
                        >{manager.avg_points_for}</span
                    >
                </div>
                <div class="flex justify-between items-center">
                    <div class="flex flex-col">
                        <span class="text-white/60">Avg PPG (Reg)</span>
                        <span class="text-white/30 text-xs"
                            >{manager.regular_games || 0} games</span
                        >
                    </div>
                    <span class="font-bold text-xl text-amber-300"
                        >{manager.avg_ppg_regular ?? "—"}</span
                    >
                </div>
                <div class="flex justify-between items-center">
                    <div class="flex flex-col">
                        <span class="text-white/60">Avg PPG (Playoffs)</span>
                        <span class="text-white/30 text-xs"
                            >{manager.playoff_games || 0} games</span
                        >
                    </div>
                    <span class="font-bold text-xl text-orange-400"
                        >{manager.playoff_games
                            ? manager.avg_ppg_playoff
                            : "—"}</span
                    >
                </div>
                <div class="flex justify-between items-center">
                    <span class="text-white/60">Championships</span>
                    <span class="font-bold text-xl text-yellow-400"
                        >{manager.championships} 🏆</span
                    >
                </div>
            </div>
        </GlassCard>

        <!-- Heatmap -->
        <GlassCard variant="water">
            <h3
                class="text-lg font-bold mb-4"
                style="font-family: 'Luckiest Guy', cursive;"
            >
                Win/Loss Heatmap
            </h3>
            <div class="max-h-64 overflow-y-auto space-y-3">
                {#each seasons as season}
                    <div>
                        <div class="text-xs text-white/50 mb-1">{season}</div>
                        <div class="flex flex-wrap gap-1">
                            {#each seasonGroups[season] as week}
                                <div
                                    class="w-6 h-6 rounded flex items-center justify-center text-xs font-bold cursor-default
                                    {week.result === 'W'
                                        ? 'bg-green-500/40 text-green-300'
                                        : 'bg-red-500/40 text-red-300'}"
                                    title="Week {week.week}: {week.score} - {week.opponent_score}"
                                >
                                    {week.week}
                                </div>
                            {/each}
                        </div>
                    </div>
                {/each}
            </div>
        </GlassCard>

        <!-- Rivalries -->
        <GlassCard variant="mythic">
            <h3
                class="text-lg font-bold mb-4"
                style="font-family: 'Luckiest Guy', cursive;"
            >
                Rivalries
            </h3>
            {#if rivalries.length > 0}
                <div class="space-y-3 max-h-64 overflow-y-auto">
                    {#each rivalries as rival}
                        <button
                            type="button"
                            onclick={() => openRival(rival.opponent)}
                            class="w-full text-left flex items-center gap-4 p-3 bg-white/5 rounded-lg hover:bg-white/10 transition-colors cursor-pointer"
                        >
                            <span class="text-2xl"
                                >{rival.win_pct >= 50 ? "🔥" : "⚔️"}</span
                            >
                            <div class="flex-1">
                                <div class="font-medium text-white">
                                    {rival.opponent}
                                </div>
                                <div class="text-xs text-white/50">
                                    {rival.total_games} games played
                                </div>
                            </div>
                            <div class="text-right">
                                <div
                                    class="font-mono text-sm {rival.wins >
                                    rival.losses
                                        ? 'text-green-400'
                                        : rival.wins < rival.losses
                                          ? 'text-red-400'
                                          : 'text-white/60'}"
                                >
                                    {rival.wins}-{rival.losses}
                                </div>
                                <div class="text-xs text-white/50">
                                    {rival.win_pct}%
                                </div>
                            </div>
                        </button>
                    {/each}
                </div>
            {:else}
                <div class="text-center py-8 text-white/40">
                    <p>No rivalry data available</p>
                </div>
            {/if}
            <p class="text-xs text-white/40 mt-4">
                Regular season + championship bracket only
            </p>
        </GlassCard>
    </div>

    <!-- Season History -->
    <GlassCard variant="neutral">
        <h3
            class="text-lg font-bold mb-4"
            style="font-family: 'Luckiest Guy', cursive;"
        >
            Season History
        </h3>
        <div class="overflow-x-auto">
            <table class="w-full">
                <thead>
                    <tr class="text-white/60 text-sm border-b border-white/10">
                        <th class="text-left py-3 px-4">Year</th>
                        <th class="text-center py-3 px-4">Finish</th>
                        <th class="text-center py-3 px-4">Record</th>
                        <th class="text-right py-3 px-4">Points For</th>
                    </tr>
                </thead>
                <tbody>
                    {#each manager.season_history || [] as season}
                        <tr
                            class="border-b border-white/5 hover:bg-white/5 transition-colors"
                        >
                            <td class="py-3 px-4 font-medium"
                                >{season.season_year}</td
                            >
                            <td class="py-3 px-4 text-center">
                                <span
                                    class="inline-flex items-center justify-center w-8 h-8 rounded-full
                  {season.rank === 1
                                        ? 'bg-yellow-500/30 text-yellow-300'
                                        : season.rank <= 4
                                          ? 'bg-amber-600/30 text-amber-300'
                                          : 'bg-white/10 text-white/60'}"
                                >
                                    {season.rank}
                                </span>
                            </td>
                            <td class="py-3 px-4 text-center font-mono"
                                >{season.wins}-{season.losses}</td
                            >
                            <td
                                class="py-3 px-4 text-right font-mono text-amber-300"
                                >{season.points_for}</td
                            >
                        </tr>
                    {/each}
                </tbody>
            </table>
        </div>
    </GlassCard>
</div>

{#if activeRival}
    <!-- Rivalry Detail Modal -->
    <div
        class="rivalry-modal-backdrop"
        onclick={closeRival}
        onkeydown={handleBackdropKey}
        role="presentation"
    >
        <div
            class="rivalry-modal-panel"
            onclick={(e) => e.stopPropagation()}
            onkeydown={(e) => e.stopPropagation()}
            role="dialog"
            aria-modal="true"
            aria-label="Rivalry matchups"
            tabindex="-1"
        >
            <div class="rivalry-accent"></div>
            <div
                class="flex items-center justify-between gap-4 px-5 py-4 border-b border-sky-500/20"
            >
                <div>
                    <div
                        class="text-xs uppercase tracking-wider text-white/40"
                    >
                        Head to Head
                    </div>
                    <div
                        class="text-xl md:text-2xl"
                        style="font-family: 'Luckiest Guy', cursive;"
                    >
                        {manager.name} vs {activeRival}
                    </div>
                </div>
                <button
                    type="button"
                    onclick={closeRival}
                    class="w-9 h-9 rounded-full bg-white/10 hover:bg-white/20 transition-colors text-white/80 text-lg leading-none flex-shrink-0"
                    aria-label="Close"
                >
                    ×
                </button>
            </div>

            <div class="rivalry-modal-body">
                {#if rivalLoading}
                    <div class="py-8 text-center text-white/50">Loading…</div>
                {:else if rivalError}
                    <div class="py-8 text-center text-red-400">
                        {rivalError}
                    </div>
                {:else if rivalMatchups.length === 0}
                    <div class="py-8 text-center text-white/40">
                        No matchups found.
                    </div>
                {:else}
                    <ul class="space-y-2">
                        {#each rivalMatchups as m (matchupKey(m))}
                            {@const key = matchupKey(m)}
                            {@const expanded = expandedKey === key}
                            {@const bundle = rosterCache[key]}
                            <li
                                class="rounded-lg bg-white/5 border border-white/10 hover:border-sky-400/40 transition-colors overflow-hidden"
                            >
                                <button
                                    type="button"
                                    onclick={() => toggleMatchup(m)}
                                    class="w-full text-left p-3 cursor-pointer"
                                >
                                    <div class="flex items-start gap-3">
                                        <div
                                            class="w-7 pt-0.5 text-center flex-shrink-0 {m.result ===
                                            'W'
                                                ? 'text-green-400'
                                                : m.result === 'L'
                                                  ? 'text-red-400'
                                                  : 'text-white/50'}"
                                        >
                                            <div
                                                class="font-bold text-lg leading-none"
                                            >
                                                {m.result}
                                            </div>
                                        </div>
                                        <div class="flex-1 min-w-0">
                                            <div
                                                class="flex flex-wrap items-center gap-x-2 gap-y-1"
                                            >
                                                <span
                                                    class="font-mono text-sm text-white/80"
                                                    >{m.season_year} · W{m.week}</span
                                                >
                                                <span
                                                    class="px-2 py-0.5 rounded-full text-[11px] border {gameTypeStyle(
                                                        m.game_type,
                                                    )}"
                                                >
                                                    {m.game_type}{m.round
                                                        ? ` · ${m.round}`
                                                        : ""}
                                                </span>
                                            </div>
                                            <div
                                                class="text-[11px] text-white/40 mt-1 truncate"
                                            >
                                                {m.manager_team} vs {m.opponent_team}
                                            </div>
                                            <div
                                                class="mt-1.5 font-mono text-base sm:hidden"
                                            >
                                                <span
                                                    class={m.result === "W"
                                                        ? "text-green-400 font-bold"
                                                        : "text-white/70"}
                                                >
                                                    {m.manager_score?.toFixed(
                                                        2,
                                                    ) ?? "—"}
                                                </span>
                                                <span
                                                    class="text-white/30 mx-1"
                                                    >–</span
                                                >
                                                <span
                                                    class={m.result === "L"
                                                        ? "text-red-400 font-bold"
                                                        : "text-white/70"}
                                                >
                                                    {m.opponent_score?.toFixed(
                                                        2,
                                                    ) ?? "—"}
                                                </span>
                                            </div>
                                        </div>
                                        <div
                                            class="hidden sm:block text-right font-mono text-sm whitespace-nowrap pt-0.5"
                                        >
                                            <span
                                                class={m.result === "W"
                                                    ? "text-green-400 font-bold"
                                                    : "text-white/70"}
                                            >
                                                {m.manager_score?.toFixed(2) ??
                                                    "—"}
                                            </span>
                                            <span class="text-white/30 mx-1"
                                                >–</span
                                            >
                                            <span
                                                class={m.result === "L"
                                                    ? "text-red-400 font-bold"
                                                    : "text-white/70"}
                                            >
                                                {m.opponent_score?.toFixed(
                                                    2,
                                                ) ?? "—"}
                                            </span>
                                        </div>
                                        <span
                                            class="text-white/40 text-sm pt-1 flex-shrink-0"
                                            >{expanded ? "▼" : "▶"}</span
                                        >
                                    </div>
                                </button>

                                {#if expanded}
                                    <div
                                        class="border-t border-sky-500/20 p-2 sm:p-4 bg-sky-950/30"
                                    >
                                        {#if !bundle || bundle.loading}
                                            <div
                                                class="py-6 text-center text-white/40 text-sm"
                                            >
                                                Loading rosters…
                                            </div>
                                        {:else if bundle.error}
                                            <div
                                                class="py-6 text-center text-red-400 text-sm"
                                            >
                                                {bundle.error}
                                            </div>
                                        {:else}
                                            <div
                                                class="grid grid-cols-2 gap-2 sm:gap-4"
                                            >
                                                {#each [{ label: m.manager_team, color: "text-sky-300", roster: bundle.manager }, { label: m.opponent_team, color: "text-amber-300", roster: bundle.opponent }] as side}
                                                    <div class="min-w-0">
                                                        <h4
                                                            class="font-bold text-center mb-2 text-xs sm:text-sm truncate {side.color}"
                                                        >
                                                            {side.label}
                                                        </h4>
                                                        <div class="space-y-1">
                                                            {#each sortByPosition(side.roster.starters) as player}
                                                                <button
                                                                    type="button"
                                                                    onclick={() =>
                                                                        openPlayer(
                                                                            player.player_name,
                                                                            player.position,
                                                                            m.season_year,
                                                                            m.week,
                                                                            player.points ||
                                                                                0,
                                                                            player.projected,
                                                                        )}
                                                                    class="w-full flex items-center justify-between gap-1.5 p-1.5 sm:p-2 bg-white/5 hover:bg-sky-500/10 hover:border-sky-400/40 border border-transparent rounded text-left transition-colors cursor-pointer"
                                                                >
                                                                    <div
                                                                        class="flex items-center gap-1.5 min-w-0 flex-1"
                                                                    >
                                                                        <span
                                                                            class="text-[10px] sm:text-xs px-1 sm:px-1.5 py-0.5 rounded bg-white/10 text-white/60 flex-shrink-0"
                                                                            >{player.position}</span
                                                                        >
                                                                        <span
                                                                            class="text-white text-xs sm:text-sm truncate"
                                                                            >{player.player_name}</span
                                                                        >
                                                                    </div>
                                                                    <div
                                                                        class="flex items-center gap-2 flex-shrink-0"
                                                                    >
                                                                        {#if player.projected && player.projected > 0}
                                                                            <span
                                                                                class="hidden sm:inline text-xs text-white/30"
                                                                            >
                                                                                proj:
                                                                                {player.projected.toFixed(
                                                                                    2,
                                                                                )}
                                                                            </span>
                                                                        {/if}
                                                                        <span
                                                                            class="font-mono text-xs sm:text-sm font-bold {(player.points ||
                                                                                0) >
                                                                            15
                                                                                ? 'text-green-400'
                                                                                : (player.points ||
                                                                                        0) >
                                                                                    10
                                                                                  ? 'text-sky-300'
                                                                                  : 'text-white/60'}"
                                                                        >
                                                                            {(
                                                                                player.points ||
                                                                                0
                                                                            ).toFixed(
                                                                                2,
                                                                            )}
                                                                        </span>
                                                                    </div>
                                                                </button>
                                                            {/each}
                                                            {#if side.roster.bench?.length > 0}
                                                                <div
                                                                    class="text-[10px] sm:text-xs text-white/40 mt-2 mb-1 uppercase tracking-wider"
                                                                >
                                                                    Bench
                                                                </div>
                                                                {#each side.roster.bench as player}
                                                                    <button
                                                                        type="button"
                                                                        onclick={() =>
                                                                            openPlayer(
                                                                                player.player_name,
                                                                                player.position,
                                                                                m.season_year,
                                                                                m.week,
                                                                                player.points ||
                                                                                    0,
                                                                                player.projected,
                                                                            )}
                                                                        class="w-full flex items-center justify-between gap-1.5 p-1.5 sm:p-2 bg-white/5 hover:bg-sky-500/10 hover:border-sky-400/40 border border-transparent rounded text-left opacity-60 hover:opacity-100 transition-all cursor-pointer"
                                                                    >
                                                                        <div
                                                                            class="flex items-center gap-1.5 min-w-0 flex-1"
                                                                        >
                                                                            <span
                                                                                class="text-[10px] sm:text-xs px-1 sm:px-1.5 py-0.5 rounded bg-white/10 text-white/60 flex-shrink-0"
                                                                                >{player.position}</span
                                                                            >
                                                                            <span
                                                                                class="text-white text-xs sm:text-sm truncate"
                                                                                >{player.player_name}</span
                                                                            >
                                                                        </div>
                                                                        <span
                                                                            class="font-mono text-xs sm:text-sm text-white/40 flex-shrink-0"
                                                                        >
                                                                            {(
                                                                                player.points ||
                                                                                0
                                                                            ).toFixed(
                                                                                2,
                                                                            )}
                                                                        </span>
                                                                    </button>
                                                                {/each}
                                                            {/if}
                                                        </div>
                                                    </div>
                                                {/each}
                                            </div>
                                        {/if}
                                    </div>
                                {/if}
                            </li>
                        {/each}
                    </ul>
                {/if}
            </div>
        </div>
    </div>
{/if}

{#if selectedPlayer}
    {@const week = findWeek(
        playerStats,
        selectedPlayer.year,
        selectedPlayer.week,
    )}
    {@const seasonSummary = playerStats?.seasons.find(
        (s) => s.season === selectedPlayer?.year,
    )}
    <div
        class="player-modal-backdrop"
        onclick={closePlayer}
        onkeydown={handlePlayerKey}
        role="presentation"
    >
        <div
            class="player-modal-panel"
            onclick={(e) => e.stopPropagation()}
            onkeydown={(e) => e.stopPropagation()}
            role="dialog"
            aria-modal="true"
            aria-label="Player stats"
            tabindex="-1"
        >
            <div class="rivalry-accent player-accent"></div>
            <div
                class="flex items-center gap-4 px-5 py-4 border-b border-sky-500/20"
            >
                {#if playerStats?.headshot_url}
                    <img
                        src={playerStats.headshot_url}
                        alt={selectedPlayer.name}
                        class="w-14 h-14 rounded-full object-cover border-2 border-sky-400/40 flex-shrink-0"
                    />
                {:else}
                    <div
                        class="w-14 h-14 rounded-full bg-sky-500/20 border-2 border-sky-400/40 flex items-center justify-center text-xl font-bold text-sky-200 flex-shrink-0"
                    >
                        {selectedPlayer.name.charAt(0)}
                    </div>
                {/if}
                <div class="flex-1 min-w-0">
                    <div
                        class="text-lg md:text-xl font-bold truncate"
                        style="font-family: 'Luckiest Guy', cursive;"
                    >
                        {selectedPlayer.name}
                    </div>
                    <div
                        class="flex items-center gap-2 text-xs text-white/50 mt-0.5"
                    >
                        {#if selectedPlayer.position}
                            <span
                                class="px-1.5 py-0.5 rounded bg-sky-500/20 text-sky-200 border border-sky-400/30"
                                >{selectedPlayer.position}</span
                            >
                        {/if}
                        <span
                            >{selectedPlayer.year} · Week {selectedPlayer.week}</span
                        >
                    </div>
                </div>
                <button
                    type="button"
                    onclick={closePlayer}
                    class="w-9 h-9 rounded-full bg-white/10 hover:bg-white/20 transition-colors text-white/80 text-lg leading-none flex-shrink-0"
                    aria-label="Close"
                >
                    ×
                </button>
            </div>

            <div class="player-modal-body">
                <!-- This matchup -->
                <div class="mb-5">
                    <div
                        class="text-xs uppercase tracking-wider text-sky-300/70 mb-2"
                    >
                        This Matchup
                    </div>
                    <div
                        class="grid grid-cols-3 gap-2 bg-sky-500/10 border border-sky-500/20 rounded-lg p-3"
                    >
                        <div>
                            <div class="text-xs text-white/50">Fantasy Pts</div>
                            <div
                                class="font-mono font-bold text-lg text-sky-200"
                            >
                                {selectedPlayer.fantasy_points.toFixed(2)}
                            </div>
                        </div>
                        {#if selectedPlayer.projected && selectedPlayer.projected > 0}
                            <div>
                                <div class="text-xs text-white/50">
                                    Projected
                                </div>
                                <div
                                    class="font-mono font-bold text-lg text-white/70"
                                >
                                    {selectedPlayer.projected.toFixed(2)}
                                </div>
                            </div>
                            <div>
                                <div class="text-xs text-white/50">
                                    vs Proj
                                </div>
                                <div
                                    class="font-mono font-bold text-lg {selectedPlayer.fantasy_points -
                                        selectedPlayer.projected >=
                                    0
                                        ? 'text-green-400'
                                        : 'text-red-400'}"
                                >
                                    {selectedPlayer.fantasy_points -
                                        selectedPlayer.projected >=
                                    0
                                        ? "+"
                                        : ""}{(
                                        selectedPlayer.fantasy_points -
                                        selectedPlayer.projected
                                    ).toFixed(2)}
                                </div>
                            </div>
                        {/if}
                    </div>

                    {#if playerLoading}
                        <div
                            class="text-center py-4 text-white/40 text-sm mt-2"
                        >
                            Loading NFL stats…
                        </div>
                    {:else if week}
                        <div class="mt-3 grid grid-cols-2 md:grid-cols-4 gap-2">
                            {#if (week.passing_yards || 0) > 0 || (week.passing_tds || 0) > 0}
                                <div
                                    class="bg-white/5 rounded p-2 border border-white/10"
                                >
                                    <div class="text-xs text-white/50">
                                        Pass Yds
                                    </div>
                                    <div class="font-mono font-bold">
                                        {week.passing_yards || 0}
                                    </div>
                                </div>
                                <div
                                    class="bg-white/5 rounded p-2 border border-white/10"
                                >
                                    <div class="text-xs text-white/50">
                                        Pass TD
                                    </div>
                                    <div class="font-mono font-bold">
                                        {week.passing_tds || 0}
                                    </div>
                                </div>
                                <div
                                    class="bg-white/5 rounded p-2 border border-white/10"
                                >
                                    <div class="text-xs text-white/50">INT</div>
                                    <div class="font-mono font-bold">
                                        {week.interceptions || 0}
                                    </div>
                                </div>
                            {/if}
                            {#if (week.rushing_yards || 0) > 0 || (week.rushing_tds || 0) > 0}
                                <div
                                    class="bg-white/5 rounded p-2 border border-white/10"
                                >
                                    <div class="text-xs text-white/50">
                                        Rush Yds
                                    </div>
                                    <div class="font-mono font-bold">
                                        {week.rushing_yards || 0}
                                    </div>
                                </div>
                                <div
                                    class="bg-white/5 rounded p-2 border border-white/10"
                                >
                                    <div class="text-xs text-white/50">
                                        Rush TD
                                    </div>
                                    <div class="font-mono font-bold">
                                        {week.rushing_tds || 0}
                                    </div>
                                </div>
                            {/if}
                            {#if (week.receptions || 0) > 0 || (week.receiving_yards || 0) > 0}
                                <div
                                    class="bg-white/5 rounded p-2 border border-white/10"
                                >
                                    <div class="text-xs text-white/50">Rec</div>
                                    <div class="font-mono font-bold">
                                        {week.receptions || 0}
                                        {#if week.targets}<span
                                                class="text-white/40 text-xs"
                                                >/{week.targets}</span
                                            >{/if}
                                    </div>
                                </div>
                                <div
                                    class="bg-white/5 rounded p-2 border border-white/10"
                                >
                                    <div class="text-xs text-white/50">
                                        Rec Yds
                                    </div>
                                    <div class="font-mono font-bold">
                                        {week.receiving_yards || 0}
                                    </div>
                                </div>
                                <div
                                    class="bg-white/5 rounded p-2 border border-white/10"
                                >
                                    <div class="text-xs text-white/50">
                                        Rec TD
                                    </div>
                                    <div class="font-mono font-bold">
                                        {week.receiving_tds || 0}
                                    </div>
                                </div>
                            {/if}
                            {#if (week.fg_made || 0) > 0 || (week.fg_att || 0) > 0}
                                <div
                                    class="bg-white/5 rounded p-2 border border-white/10"
                                >
                                    <div class="text-xs text-white/50">FG</div>
                                    <div class="font-mono font-bold">
                                        {week.fg_made || 0}/{week.fg_att || 0}
                                    </div>
                                </div>
                                <div
                                    class="bg-white/5 rounded p-2 border border-white/10"
                                >
                                    <div class="text-xs text-white/50">XP</div>
                                    <div class="font-mono font-bold">
                                        {week.pat_made || 0}/{week.pat_att || 0}
                                    </div>
                                </div>
                            {/if}
                        </div>
                    {/if}
                </div>

                <!-- Season + Career -->
                {#if playerError}
                    <div class="text-sm text-red-400 text-center py-3">
                        {playerError}
                    </div>
                {:else if playerStats && !playerLoading}
                    {#if seasonSummary}
                        <div class="mb-4">
                            <div
                                class="text-xs uppercase tracking-wider text-sky-300/70 mb-2"
                            >
                                {selectedPlayer.year} Season
                            </div>
                            <div
                                class="grid grid-cols-3 md:grid-cols-4 gap-2 bg-white/5 border border-white/10 rounded-lg p-3"
                            >
                                <div>
                                    <div class="text-xs text-white/50">
                                        Games
                                    </div>
                                    <div class="font-mono font-bold">
                                        {seasonSummary.games}
                                    </div>
                                </div>
                                <div>
                                    <div class="text-xs text-white/50">
                                        PPR Pts
                                    </div>
                                    <div class="font-mono font-bold text-sky-200">
                                        {seasonSummary.fantasy_points_ppr.toFixed(
                                            1,
                                        )}
                                    </div>
                                </div>
                                <div>
                                    <div class="text-xs text-white/50">
                                        PPG
                                    </div>
                                    <div class="font-mono font-bold">
                                        {seasonSummary.games
                                            ? (
                                                  seasonSummary.fantasy_points_ppr /
                                                  seasonSummary.games
                                              ).toFixed(1)
                                            : "—"}
                                    </div>
                                </div>
                            </div>
                        </div>
                    {/if}

                    <div>
                        <div
                            class="text-xs uppercase tracking-wider text-sky-300/70 mb-2"
                        >
                            Career
                        </div>
                        <div
                            class="grid grid-cols-3 gap-2 bg-white/5 border border-white/10 rounded-lg p-3"
                        >
                            <div>
                                <div class="text-xs text-white/50">Seasons</div>
                                <div class="font-mono font-bold">
                                    {playerStats.seasons_played}
                                </div>
                            </div>
                            <div>
                                <div class="text-xs text-white/50">Games</div>
                                <div class="font-mono font-bold">
                                    {playerStats.total_games}
                                </div>
                            </div>
                            <div>
                                <div class="text-xs text-white/50">
                                    Career PPG
                                </div>
                                <div class="font-mono font-bold text-sky-200">
                                    {playerStats.career_avg.toFixed(1)}
                                </div>
                            </div>
                        </div>
                    </div>
                {/if}
            </div>
        </div>
    </div>
{/if}

<style>
    .rivalry-modal-backdrop,
    .player-modal-backdrop {
        position: fixed;
        inset: 0;
        display: grid;
        place-items: center;
        /* Extra bottom padding so the modal clears the floating navbar.
           Using dvh so mobile browsers correctly account for the URL bar
           showing/hiding while scrolling. */
        padding: 1rem 1rem 7rem 1rem;
        /* Fall back to vh for older browsers, override with dvh. */
        height: 100vh;
        height: 100dvh;
        background: rgba(4, 12, 28, 0.45);
        backdrop-filter: blur(16px) saturate(140%);
        -webkit-backdrop-filter: blur(16px) saturate(140%);
        overflow-y: auto;
    }
    .rivalry-modal-backdrop {
        z-index: 60;
    }
    .player-modal-backdrop {
        z-index: 70;
    }

    .rivalry-modal-panel,
    .player-modal-panel {
        position: relative;
        width: 100%;
        max-width: 42rem;
        max-height: calc(100vh - 8rem);
        max-height: calc(100dvh - 8rem);
        display: flex;
        flex-direction: column;
        overflow: hidden;
        border-radius: 1.25rem;
        /* Glassy water theme: translucent navy with sky glow + inner highlight */
        border: 1px solid rgba(125, 211, 252, 0.25); /* sky-300/25 */
        background: linear-gradient(
            180deg,
            rgba(30, 64, 110, 0.35) 0%,
            rgba(12, 28, 56, 0.5) 100%
        );
        backdrop-filter: blur(40px) saturate(170%);
        -webkit-backdrop-filter: blur(40px) saturate(170%);
        box-shadow:
            0 25px 50px -12px rgba(0, 0, 0, 0.6),
            0 0 60px rgba(56, 189, 248, 0.2),
            inset 0 1px 0 rgba(255, 255, 255, 0.12),
            inset 0 0 40px rgba(56, 189, 248, 0.05);
    }

    .player-modal-panel {
        max-width: 36rem;
    }

    .rivalry-accent {
        position: absolute;
        left: 0;
        right: 0;
        top: 0;
        height: 1px;
        background: linear-gradient(
            to right,
            transparent,
            rgb(56, 189, 248),
            transparent
        );
        opacity: 0.7;
        pointer-events: none;
    }

    .player-accent {
        background: linear-gradient(
            to right,
            transparent,
            rgb(125, 211, 252),
            transparent
        );
    }

    .rivalry-modal-body,
    .player-modal-body {
        flex: 1;
        min-height: 0;
        overflow-y: auto;
        padding: 0.75rem 0.75rem 1rem 0.75rem;
    }
    @media (min-width: 640px) {
        .rivalry-modal-body,
        .player-modal-body {
            padding: 1rem 1.25rem 1.25rem 1.25rem;
        }
    }
</style>
