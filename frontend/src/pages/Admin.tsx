import { useState, type FormEvent } from "react";
import { Link } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, DollarSign, Zap, Clock, Activity } from "lucide-react";
import { ApiError, getAdminCalls, getAdminStats } from "@/lib/api";
import styles from "./Admin.module.css";

const KEY_STORAGE = "codesense-admin-key";

export function Admin() {
  // Kept for this browser tab only
  const [key, setKey] = useState(() => sessionStorage.getItem(KEY_STORAGE) ?? "");

  const { data: stats, error } = useQuery({
    queryKey: ["admin-stats", key],
    queryFn: () => getAdminStats(key),
    enabled: key !== "",
    retry: false,
    refetchInterval: (query) => (query.state.error ? false : 30_000),
  });

  const { data: callsData } = useQuery({
    queryKey: ["admin-calls", key],
    queryFn: () => getAdminCalls(key),
    enabled: !!stats,
    refetchInterval: 30_000,
  });

  const rejected = error instanceof ApiError && error.status === 401;

  function submitKey(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = String(new FormData(event.currentTarget).get("key")).trim();
    sessionStorage.setItem(KEY_STORAGE, value);
    setKey(value);
  }

  if (!key || rejected) {
    return (
      <div className={styles.page}>
        <form className={styles.keyForm} onSubmit={submitKey}>
          <label htmlFor="admin-key">Admin key</label>
          <input id="admin-key" name="key" type="password" autoComplete="off" required autoFocus />
          {rejected && <p role="alert">That key was not accepted.</p>}
          <button type="submit">Open dashboard</button>
        </form>
      </div>
    );
  }

  return (
    <div className={styles.page}>
      <nav className={styles.nav}>
        <Link to="/" className={styles.backLink}>
          <ArrowLeft size={16} />
          codesense
        </Link>
        <span className={styles.title}>Admin</span>
      </nav>

      <div className={styles.container}>
        <div className={styles.statsGrid}>
          <StatCard
            icon={<Activity size={18} />}
            label="Total calls"
            value={stats?.total_calls ?? "—"}
          />
          <StatCard
            icon={<DollarSign size={18} />}
            label="Total cost"
            value={stats ? `$${stats.total_cost_usd.toFixed(4)}` : "—"}
          />
          <StatCard
            icon={<Clock size={18} />}
            label="Avg latency"
            value={stats ? `${Math.round(stats.avg_duration_ms)}ms` : "—"}
          />
          <StatCard
            icon={<Zap size={18} />}
            label="Last 24h"
            value={stats?.calls_last_24h ?? "—"}
          />
        </div>

        {stats && (
          <div className={styles.tokenRow}>
            <span className={styles.tokenStat}>
              {stats.tokens_in_total.toLocaleString()} tokens in
            </span>
            <span className={styles.tokenDivider}>·</span>
            <span className={styles.tokenStat}>
              {stats.tokens_out_total.toLocaleString()} tokens out
            </span>
          </div>
        )}

        <table className={styles.table}>
          <thead>
            <tr>
              <th>Time</th>
              <th>Endpoint</th>
              <th>Model</th>
              <th>User</th>
              <th>Tokens in</th>
              <th>Tokens out</th>
              <th>Cost</th>
              <th>Latency</th>
            </tr>
          </thead>
          <tbody>
            {callsData?.calls.map((call) => (
              <tr key={call.id}>
                <td className={styles.mono}>
                  {new Date(call.created_at).toLocaleTimeString()}
                </td>
                <td className={styles.mono}>{call.endpoint}</td>
                <td className={styles.mono}>{call.model.split("-")[0]}</td>
                <td className={styles.mono}>{call.github_username ?? "—"}</td>
                <td className={styles.mono}>{call.tokens_in.toLocaleString()}</td>
                <td className={styles.mono}>{call.tokens_out.toLocaleString()}</td>
                <td className={styles.mono}>${call.cost_usd.toFixed(5)}</td>
                <td className={styles.mono}>{call.duration_ms}ms</td>
              </tr>
            ))}
            {!callsData?.calls.length && (
              <tr>
                <td colSpan={8} className={styles.empty}>No calls logged yet</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function StatCard({
  icon,
  label,
  value,
}: {
  icon: React.ReactNode;
  label: string;
  value: string | number;
}) {
  return (
    <div className={styles.statCard}>
      <div className={styles.statIcon}>{icon}</div>
      <div className={styles.statValue}>{value}</div>
      <div className={styles.statLabel}>{label}</div>
    </div>
  );
}
