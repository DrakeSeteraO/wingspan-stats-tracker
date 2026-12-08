import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useEffect, useMemo, useState } from "react";
import { ArrowLeft, Trophy } from "lucide-react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { MetricSelect } from "../components/MetricSelect";
import { playerColors, players } from "../data/mockData";
import { getApiUrl } from "@/lib/api-config";

export const Route = createFileRoute("/records/$metric")({
  validateSearch: (search: Record<string, unknown>): { player?: string } => ({
    player: typeof search.player === "string" && search.player.trim() ? search.player : undefined,
  }),
  head: () => ({
    meta: [{ title: "Record Progression — Wingspan Field Notes" }],
  }),
  component: RecordHistoryPage,
});

interface RecordPoint {
  label: string;
  exactDate: string;
  exactTimestamp?: string;
  score: number;
  previousScore: number | null;
  player: string;
  detail?: string | null;
}

interface RecordHistoryResponse {
  metric: string;
  label: string;
  unit: string;
  direction: "higher" | "lower";
  description?: string | null;
  history: RecordPoint[];
}

const recordOptions = [
  { value: "personal", label: "Personal Best (By Player)" },
  // Global Records
  { value: "total", label: "Global — Total Points" },
  { value: "bird", label: "Global — Bird Points" },
  { value: "bonus_card", label: "Global — Bonus Cards" },
  { value: "end_of_round_goals", label: "Global — End of Round Goals" },
  { value: "eggs", label: "Global — Eggs" },
  { value: "food_on_cards", label: "Global — Food on Cards" },
  { value: "tucked_cards", label: "Global — Tucked Cards" },
  { value: "nectar", label: "Global — Nectar" },
  // Flock Superlatives
  { value: "heartbreak", label: "Superlative — The Heartbreak" },
  { value: "biggest_blowout", label: "Superlative — Biggest Blowout" },
  { value: "pacifist_victory", label: "Superlative — Pacifist Victory" },
  { value: "hyper_specialist", label: "Superlative — Hyper-Specialist" },
  { value: "all_rounder", label: "Superlative — The All-Rounder" },
  { value: "skin_of_their_beak", label: "Superlative — Skin of Their Beak" },
  { value: "traditionalist", label: "Superlative — The Traditionalist" },
  { value: "egg_carton", label: "Superlative — The Egg Carton" },
  { value: "elo", label: "Global — Highest EVO" },
];

const intervalOptions = [
  { value: "game", label: "Individual Game" },
  { value: "day", label: "Day" },
  { value: "week", label: "Week" },
  { value: "month", label: "Month" },
  { value: "year", label: "Year" },
  { value: "all", label: "All Time" },
];

const recordCache = new Map<string, RecordHistoryResponse>();

function formatFullDate(iso: string) {
  return new Date(`${iso}T00:00:00`).toLocaleDateString("en-US", {
    month: "long",
    day: "numeric",
    year: "numeric",
  });
}

function formatAxisTick(ts: number, spanDays: number, crossYear: boolean) {
  const d = new Date(ts);
  if (spanDays === 0) {
    return d.toLocaleDateString("en-US", {
      month: "short",
      day: "numeric",
      year: "numeric",
    });
  }
  if (spanDays <= 2) {
    return d.toLocaleDateString("en-US", {
      month: "short",
      day: "numeric",
      hour: "numeric",
    });
  }
  if (spanDays <= 300) {
    return d.toLocaleDateString("en-US", {
      month: "short",
      day: "numeric",
      ...(crossYear ? { year: "2-digit" } : {}),
    });
  }
  if (spanDays <= 1460) {
    return d.toLocaleDateString("en-US", {
      month: "short",
      year: "2-digit",
    });
  }
  return d.toLocaleDateString("en-US", { year: "numeric" });
}

function getHolderColor(player: string) {
  const firstPlayer = player.split(",")[0].trim();
  return playerColors[firstPlayer] || "var(--chart-1)";
}

function formatScoreWithUnit(score: number, unit: string) {
  if (unit === "% of total") return `${score}% of total`;
  if (unit === "variance") return `${score} variance`;
  return `${score} ${unit}`;
}

interface CustomTooltipProps {
  active?: boolean;
  payload?: Array<{ payload: RecordPoint }>;
  unit: string;
}

function RecordTooltip({ active, payload, unit }: CustomTooltipProps) {
  if (!active || !payload || !payload.length) return null;

  const point = payload[0].payload;
  const color = getHolderColor(point.player);
  const rawDelta =
    point.previousScore !== null
      ? Math.round((point.score - point.previousScore) * 100) / 100
      : null;
  const deltaText =
    rawDelta !== null && rawDelta !== 0 ? `${rawDelta > 0 ? "+" : ""}${rawDelta}` : null;

  return (
    <div className="rounded-xl border border-border bg-popover p-3.5 text-sm text-popover-foreground shadow-md">
      <p className="text-xs font-bold uppercase tracking-wider text-muted-foreground">
        {formatFullDate(point.exactDate)}
      </p>
      <div className="mt-2 flex items-baseline gap-2">
        <span className="font-serif text-2xl font-semibold">{point.score}</span>
        <span className="text-xs text-muted-foreground">{unit}</span>
        {deltaText && (
          <span className="rounded-full bg-primary/15 px-2 py-0.5 text-xs font-bold text-primary">
            {deltaText}
          </span>
        )}
      </div>
      {point.detail && (
        <p className="mt-1 text-xs italic text-muted-foreground">Category: {point.detail}</p>
      )}
      <div className="mt-2 flex items-center gap-2 border-t border-border/60 pt-2 font-semibold">
        <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ backgroundColor: color }} />
        <span>{point.player}</span>
      </div>
    </div>
  );
}

interface CustomDotProps {
  cx?: number;
  cy?: number;
  payload?: RecordPoint;
}

function RecordDot({ cx, cy, payload }: CustomDotProps) {
  if (cx == null || cy == null || !payload) return null;
  const color = getHolderColor(payload.player);
  return <circle cx={cx} cy={cy} r={5} fill="var(--card)" stroke={color} strokeWidth={2.5} />;
}

function RecordHistoryPage() {
  const { metric } = Route.useParams();
  const { player } = Route.useSearch();
  const navigate = useNavigate();

  const isPersonal = metric === "personal";
  const activePlayer = player || players[0] || "";

  const [interval, setInterval] = useState<string>("game");
  const [data, setData] = useState<RecordHistoryResponse | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const playerOptions = useMemo(() => {
    const names = new Set(players);
    if (player) names.add(player);
    return Array.from(names).map((p) => ({ value: p, label: p }));
  }, [player]);

  useEffect(() => {
    let isActive = true;
    const payload = isPersonal ? { metric, interval, player: activePlayer } : { metric, interval };
    const cacheKey = JSON.stringify(payload);

    if (recordCache.has(cacheKey)) {
      setData(recordCache.get(cacheKey)!);
      setIsLoading(false);
      setError(null);
      return;
    }

    const fetchRecordHistory = async () => {
      setIsLoading(true);
      setError(null);
      try {
        const res = await fetch(getApiUrl("/api/record-history"), {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: cacheKey,
        });

        if (!res.ok) {
          const errData = await res.json().catch(() => ({}));
          throw new Error(errData.detail || "Failed to load record history");
        }

        const json: RecordHistoryResponse = await res.json();
        if (isActive) {
          recordCache.set(cacheKey, json);
          setData(json);
        }
      } catch (err) {
        if (isActive) {
          setError(err instanceof Error ? err.message : "An unknown error occurred.");
        }
      } finally {
        if (isActive) setIsLoading(false);
      }
    };

    fetchRecordHistory();
    return () => {
      isActive = false;
    };
  }, [metric, interval, isPersonal, activePlayer]);

  const chartData = useMemo(() => {
    if (!data?.history.length) return [];
    let lastTs = -Infinity;

    return data.history.map((point) => {
      const raw = point.exactTimestamp || point.exactDate;
      let ts = new Date(raw.includes("T") ? raw : `${raw}T00:00:00`).getTime();
      // Keep timestamps strictly increasing if two records share the exact same date/time
      if (ts <= lastTs) {
        ts = lastTs + 60_000;
      }
      lastTs = ts;
      return { ...point, timestamp: ts };
    });
  }, [data]);

  const { xDomain, xTicks, spanDays, crossYear } = useMemo(() => {
    if (!chartData.length) {
      return {
        xDomain: [0, 1] as [number, number],
        xTicks: undefined,
        spanDays: 0,
        crossYear: false,
      };
    }

    const minTs = chartData[0].timestamp;
    const maxTs = chartData[chartData.length - 1].timestamp;
    const oneDay = 86_400_000;

    if (minTs === maxTs) {
      return {
        xDomain: [minTs - oneDay, maxTs + oneDay] as [number, number],
        xTicks: [minTs],
        spanDays: 0,
        crossYear: false,
      };
    }

    return {
      xDomain: [minTs, maxTs] as [number, number],
      xTicks: undefined,
      spanDays: (maxTs - minTs) / oneDay,
      crossYear: new Date(minTs).getFullYear() !== new Date(maxTs).getFullYear(),
    };
  }, [chartData]);

  const metricLabel =
    data?.label ??
    (isPersonal
      ? `${activePlayer} — Personal Best`
      : (recordOptions.find((o) => o.value === metric)?.label ?? metric));

  const unit = data?.unit ?? "pts";
  const latestRecord = data?.history[data.history.length - 1];
  const lineStroke = isPersonal ? getHolderColor(activePlayer) : "var(--primary)";

  return (
    <div className="mx-auto max-w-6xl px-4 py-10 sm:px-6">
      <Link
        to="/ledger"
        className="inline-flex items-center gap-2 text-xs font-bold uppercase tracking-widest text-muted-foreground transition-colors hover:text-primary"
      >
        <ArrowLeft className="h-3.5 w-3.5" />
        Back to The Ledger
      </Link>

      <div className="mt-4 flex flex-col gap-6 lg:flex-row lg:items-end lg:justify-between">
        <div>
          <p className="text-xs font-bold uppercase tracking-widest text-primary">
            Record Progression
          </p>
          <h1 className="mt-2 text-4xl font-semibold sm:text-5xl">{metricLabel}</h1>
          <p className="mt-3 max-w-xl text-muted-foreground">
            {data?.description ||
              "Every milestone where a new record was set. Hover over any point to see the date, score, and record holder."}
          </p>
        </div>

        {latestRecord && (
          <div className="field-card flex items-center gap-4 px-5 py-3.5">
            <Trophy className="h-5 w-5 shrink-0 text-nectar" />
            <div>
              <p className="text-xs font-bold uppercase tracking-wider text-muted-foreground">
                Current Record
              </p>
              <p className="font-serif text-xl font-semibold">
                {formatScoreWithUnit(latestRecord.score, unit)} — {latestRecord.player}
              </p>
            </div>
          </div>
        )}
      </div>

      {/* Control panel */}
      <div className="field-card mt-8 p-4 sm:p-6 lg:p-8">
        <div className={`grid gap-6 lg:gap-8 ${isPersonal ? "sm:grid-cols-3" : "sm:grid-cols-2"}`}>
          <MetricSelect
            label="Record"
            value={metric}
            options={recordOptions}
            onChange={(nextMetric) =>
              navigate({
                to: "/records/$metric",
                params: { metric: nextMetric },
                search: nextMetric === "personal" ? { player: activePlayer } : {},
              })
            }
          />
          {isPersonal && (
            <MetricSelect
              label="Player"
              value={activePlayer}
              options={playerOptions}
              onChange={(nextPlayer) =>
                navigate({
                  to: "/records/$metric",
                  params: { metric: "personal" },
                  search: { player: nextPlayer },
                })
              }
            />
          )}
          <MetricSelect
            label="Interval"
            value={interval}
            options={intervalOptions}
            onChange={setInterval}
          />
        </div>
      </div>

      {/* Large Curvy Progression Chart */}
      <div className="field-card mt-8 p-4 sm:p-8">
        <div className="h-[420px] w-full min-h-[320px]">
          {isLoading ? (
            <div className="flex h-full items-center justify-center text-muted-foreground">
              Tracing record history...
            </div>
          ) : error ? (
            <div className="flex h-full items-center justify-center text-destructive">
              Error: {error}
            </div>
          ) : !data || data.history.length === 0 ? (
            <div className="flex h-full items-center justify-center text-muted-foreground">
              No record milestones found for this metric yet.
            </div>
          ) : (
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={chartData} margin={{ top: 12, right: 16, left: -8, bottom: 8 }}>
                <CartesianGrid strokeDasharray="4 6" stroke="var(--border)" />
                <XAxis
                  dataKey="timestamp"
                  type="number"
                  scale="time"
                  domain={xDomain}
                  ticks={xTicks}
                  padding={{ left: 20, right: 20 }}
                  tickFormatter={(ts) => formatAxisTick(Number(ts), spanDays, crossYear)}
                  stroke="var(--muted-foreground)"
                  tick={{ fontSize: 12, fontFamily: "Nunito Sans, sans-serif" }}
                  tickLine={false}
                />
                <YAxis
                  stroke="var(--muted-foreground)"
                  tick={{ fontSize: 12, fontFamily: "Nunito Sans, sans-serif" }}
                  tickLine={false}
                  axisLine={false}
                  domain={["auto", "auto"]}
                />
                <Tooltip content={<RecordTooltip unit={unit} />} />
                <Line
                  type="monotone"
                  dataKey="score"
                  name={metricLabel}
                  stroke={lineStroke}
                  strokeWidth={2.5}
                  dot={<RecordDot />}
                  activeDot={{ r: 7, strokeWidth: 2 }}
                  animationDuration={700}
                />
              </LineChart>
            </ResponsiveContainer>
          )}
        </div>
      </div>
    </div>
  );
}
