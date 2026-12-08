import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useEffect, useState } from "react";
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
import { playerColors } from "../data/mockData";
import { getApiUrl } from "@/lib/api-config";

export const Route = createFileRoute("/records/$metric")({
  head: () => ({
    meta: [{ title: "Record Progression — Wingspan Field Notes" }],
  }),
  component: RecordHistoryPage,
});

interface RecordPoint {
  label: string;
  exactDate: string;
  score: number;
  previousScore: number;
  player: string;
}

interface RecordHistoryResponse {
  metric: string;
  label: string;
  history: RecordPoint[];
}

const recordOptions = [
  { value: "total", label: "Total Score" },
  { value: "bird", label: "Bird Points" },
  { value: "bonus_card", label: "Bonus Card Points" },
  { value: "end_of_round_goals", label: "End of Round Goals" },
  { value: "eggs", label: "Eggs" },
  { value: "food_on_cards", label: "Food on Cards" },
  { value: "tucked_cards", label: "Tucked Cards" },
  { value: "nectar", label: "Nectar" },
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

function getHolderColor(player: string) {
  const firstPlayer = player.split(",")[0].trim();
  return playerColors[firstPlayer] || "var(--chart-1)";
}

interface CustomTooltipProps {
  active?: boolean;
  payload?: Array<{ payload: RecordPoint }>;
  metricLabel: string;
}

function RecordTooltip({ active, payload, metricLabel }: CustomTooltipProps) {
  if (!active || !payload || !payload.length) return null;

  const point = payload[0].payload;
  const color = getHolderColor(point.player);
  const delta = point.previousScore > 0 ? point.score - point.previousScore : null;

  return (
    <div className="rounded-xl border border-border bg-popover p-3.5 text-sm text-popover-foreground shadow-md">
      <p className="text-xs font-bold uppercase tracking-wider text-muted-foreground">
        {formatFullDate(point.exactDate)}
      </p>
      <div className="mt-2 flex items-baseline gap-2">
        <span className="font-serif text-2xl font-semibold">{point.score}</span>
        <span className="text-xs text-muted-foreground">{metricLabel}</span>
        {delta !== null && (
          <span className="rounded-full bg-primary/15 px-2 py-0.5 text-xs font-bold text-primary">
            +{delta}
          </span>
        )}
      </div>
      <div className="mt-2 flex items-center gap-2 border-t border-border/60 pt-2 font-semibold">
        <span
          className="h-2.5 w-2.5 shrink-0 rounded-full"
          style={{ backgroundColor: color }}
        />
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
  return (
    <circle
      cx={cx}
      cy={cy}
      r={5}
      fill="var(--card)"
      stroke={color}
      strokeWidth={2.5}
    />
  );
}

function RecordHistoryPage() {
  const { metric } = Route.useParams();
  const navigate = useNavigate();

  const [interval, setInterval] = useState<string>("game");
  const [data, setData] = useState<RecordHistoryResponse | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let isActive = true;
    const cacheKey = JSON.stringify({ metric, interval });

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
  }, [metric, interval]);

  const metricLabel =
    data?.label ??
    recordOptions.find((o) => o.value === metric)?.label ??
    metric;

  const latestRecord = data?.history[data.history.length - 1];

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
            Every milestone where the flock pushed the {metricLabel.toLowerCase()} record to a new
            high. Hover over any point to see the date, score, and record holder.
          </p>
        </div>

        {latestRecord && (
          <div className="field-card flex items-center gap-4 px-5 py-3.5">
            <Trophy className="h-5 w-5 text-nectar shrink-0" />
            <div>
              <p className="text-xs font-bold uppercase tracking-wider text-muted-foreground">
                Current Record
              </p>
              <p className="font-serif text-xl font-semibold">
                {latestRecord.score} — {latestRecord.player}
              </p>
            </div>
          </div>
        )}
      </div>

      {/* Control panel */}
      <div className="field-card mt-8 p-4 sm:p-6 lg:p-8">
        <div className="grid gap-6 sm:grid-cols-2 lg:gap-8">
          <MetricSelect
            label="Record"
            value={metric}
            options={recordOptions}
            onChange={(nextMetric) =>
              navigate({ to: "/records/$metric", params: { metric: nextMetric } })
            }
          />
          <MetricSelect
            label="Interval"
            value={interval}
            options={intervalOptions}
            onChange={setInterval}
          />
        </div>
      </div>

      {/* Large Progression Chart */}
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
              <LineChart
                data={data.history}
                margin={{ top: 12, right: 16, left: -8, bottom: 8 }}
              >
                <CartesianGrid strokeDasharray="4 6" stroke="var(--border)" />
                <XAxis
                  dataKey="label"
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
                <Tooltip content={<RecordTooltip metricLabel={metricLabel} />} />
                <Line
                  type="stepAfter"
                  dataKey="score"
                  name={metricLabel}
                  stroke="var(--primary)"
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