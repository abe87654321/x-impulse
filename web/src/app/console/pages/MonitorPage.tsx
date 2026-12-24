import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Activity, Cpu, Database, Gauge, RefreshCw, Server } from "lucide-react";

import { Button } from "../../../design-system/Button";
import { Select } from "../../../design-system/Form";
import { MetricCard } from "../../../design-system/MetricCard";
import {
  Card,
  ErrorState,
  PageHeader,
  Skeleton,
  StatusPill,
} from "../../../design-system/Surface";
import { useMonitor } from "../../../lib/api/hooks";
import { errorMessage } from "../../../lib/api/client";
import { currentLocale } from "../../../lib/i18n";
import { formatDateTime, formatMs, formatNumber } from "../../../lib/format";

function renderGpu(gpu: unknown, fallback: string) {
  if (!gpu) return <span className="text-xs text-muted">{fallback}</span>;
  if (Array.isArray(gpu)) {
    if (!gpu.length) return <span className="text-xs text-muted">{fallback}</span>;
    return (
      <div className="space-y-1 text-xs">
        {gpu.map((item, index) => (
          <div key={index} className="rounded border border-border px-2 py-1">
            {typeof item === "object" && item !== null
              ? Object.entries(item as Record<string, unknown>).map(([key, value]) => (
                  <span key={key} className="mr-2">
                    {key}: <strong>{String(value)}</strong>
                  </span>
                ))
              : String(item)}
          </div>
        ))}
      </div>
    );
  }
  if (typeof gpu === "object") {
    const entries = Object.entries(gpu as Record<string, unknown>);
    if (!entries.length) return <span className="text-xs text-muted">{fallback}</span>;
    return (
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
        {entries.map(([key, value]) => (
          <span key={key}>
            {key}: <strong>{typeof value === "object" ? JSON.stringify(value) : String(value)}</strong>
          </span>
        ))}
      </div>
    );
  }
  return <span className="text-xs">{String(gpu)}</span>;
}

export function MonitorPage() {
  const { t } = useTranslation();
  const locale = currentLocale();
  const [windowMinutes, setWindowMinutes] = useState(60);
  const monitor = useMonitor(windowMinutes);
  const snapshot = monitor.data;

  return (
    <div>
      <PageHeader
        title={t("console.monitor.title")}
        subtitle={t("console.monitor.subtitle")}
        actions={
          <>
            <Select
              aria-label={t("console.monitor.windowMinutes")}
              value={String(windowMinutes)}
              onChange={(event) => setWindowMinutes(Number(event.target.value))}
              className="w-40"
            >
              <option value="15">15 min</option>
              <option value="60">60 min</option>
              <option value="360">6 h</option>
              <option value="1440">24 h</option>
            </Select>
            <Button variant="secondary" onClick={() => void monitor.refetch()}>
              <RefreshCw className="size-4" aria-hidden />
              {t("common.refresh")}
            </Button>
          </>
        }
      />

      {monitor.isLoading ? (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {Array.from({ length: 4 }).map((_, index) => (
            <Skeleton key={index} className="h-24 w-full" />
          ))}
        </div>
      ) : monitor.isError || !snapshot ? (
        <ErrorState
          title={t("common.errorTitle")}
          description={errorMessage(monitor.error)}
          onRetry={() => void monitor.refetch()}
          retryLabel={t("common.retry")}
        />
      ) : (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
            <span>{t("console.monitor.autoRefresh")}</span>
            <span>·</span>
            <span>
              {t("console.monitor.refreshedAt")}:{" "}
              {formatDateTime(snapshot.health.checked_at, locale)}
            </span>
          </div>

          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <MetricCard
              label={t("console.monitor.status")}
              value={
                <StatusPill
                  tone={snapshot.health.status === "ok" ? "success" : "warning"}
                  className="text-sm"
                >
                  {snapshot.health.status}
                </StatusPill>
              }
              icon={<Activity className="size-4" aria-hidden />}
            />
            <MetricCard
              label={t("console.monitor.database")}
              value={snapshot.health.database}
              icon={<Database className="size-4" aria-hidden />}
            />
            <MetricCard
              label={t("console.monitor.runningSyncs")}
              value={formatNumber(snapshot.queues.running_syncs, locale)}
              icon={<Server className="size-4" aria-hidden />}
            />
            <MetricCard
              label={t("console.monitor.avgLatency")}
              value={formatMs(snapshot.latency.avg_latency_ms, locale)}
              hint={`P95 ${formatMs(snapshot.latency.p95_latency_ms, locale)}`}
              icon={<Gauge className="size-4" aria-hidden />}
            />
          </div>

          <div className="grid gap-4 xl:grid-cols-2">
            <Card className="p-4">
              <h2 className="mb-3 text-sm font-semibold text-ink">
                {t("console.monitor.queueBacklog")}
              </h2>
              <dl className="grid grid-cols-2 gap-3 text-sm">
                <div>
                  <dt className="text-xs text-muted">{t("console.monitor.runningSyncs")}</dt>
                  <dd className="mt-0.5 font-medium">{snapshot.queues.running_syncs}</dd>
                </div>
                <div>
                  <dt className="text-xs text-muted">{t("console.monitor.failedSyncs")}</dt>
                  <dd className="mt-0.5 font-medium">
                    {snapshot.queues.failed_syncs_in_window}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs text-muted">{t("console.monitor.pendingErasures")}</dt>
                  <dd className="mt-0.5 font-medium">
                    {snapshot.queues.pending_erasure_scopes}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs text-muted">{t("console.monitor.errorSources")}</dt>
                  <dd className="mt-0.5 font-medium">{snapshot.queues.error_sources}</dd>
                </div>
              </dl>
            </Card>

            <Card className="p-4">
              <h2 className="mb-3 text-sm font-semibold text-ink">
                {t("console.monitor.latency")}
              </h2>
              <dl className="grid grid-cols-2 gap-3 text-sm">
                <div>
                  <dt className="text-xs text-muted">{t("console.monitor.samples")}</dt>
                  <dd className="mt-0.5 font-medium">{snapshot.latency.samples}</dd>
                </div>
                <div>
                  <dt className="text-xs text-muted">{t("console.monitor.p95Latency")}</dt>
                  <dd className="mt-0.5 font-medium">
                    {formatMs(snapshot.latency.p95_latency_ms, locale)}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs text-muted">{t("console.monitor.avgTtft")}</dt>
                  <dd className="mt-0.5 font-medium">
                    {formatMs(snapshot.latency.avg_ttft_ms, locale)}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs text-muted">{t("console.monitor.p95Ttft")}</dt>
                  <dd className="mt-0.5 font-medium">
                    {formatMs(snapshot.latency.p95_ttft_ms, locale)}
                  </dd>
                </div>
              </dl>
            </Card>

            <Card className="p-4">
              <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold text-ink">
                <Cpu className="size-4 text-primary" aria-hidden />
                {t("console.monitor.cpuLoad")}
              </h2>
              <dl className="grid grid-cols-2 gap-3 text-sm">
                <div>
                  <dt className="text-xs text-muted">{t("console.monitor.load1")}</dt>
                  <dd className="mt-0.5 font-medium">
                    {snapshot.resources.cpu.load_avg_1m ?? "—"}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs text-muted">{t("console.monitor.load5")}</dt>
                  <dd className="mt-0.5 font-medium">
                    {snapshot.resources.cpu.load_avg_5m ?? "—"}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs text-muted">{t("console.monitor.load15")}</dt>
                  <dd className="mt-0.5 font-medium">
                    {snapshot.resources.cpu.load_avg_15m ?? "—"}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs text-muted">{t("console.monitor.cpuCores")}</dt>
                  <dd className="mt-0.5 font-medium">
                    {snapshot.resources.cpu.cpu_count ?? "—"}
                  </dd>
                </div>
                <div className="col-span-2">
                  <dt className="text-xs text-muted">{t("console.monitor.loadPerCore")}</dt>
                  <dd className="mt-0.5 font-medium">
                    {snapshot.resources.cpu.load_per_core ?? "—"}
                  </dd>
                </div>
              </dl>
            </Card>

            <Card className="p-4">
              <h2 className="mb-3 text-sm font-semibold text-ink">
                {t("console.monitor.gpu")}
              </h2>
              {renderGpu(snapshot.resources.gpu, t("console.monitor.gpuUnavailable"))}
            </Card>
          </div>
        </div>
      )}
    </div>
  );
}
