import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { Activity, BarChart3, CheckCircle2, Clock, Database, ListTodo } from "lucide-react";

import { MetricCard } from "../../../design-system/MetricCard";
import {
  Card,
  ErrorState,
  PageHeader,
  Skeleton,
  StatusPill,
} from "../../../design-system/Surface";
import { useMonitor, useUsage } from "../../../lib/api/hooks";
import { errorMessage } from "../../../lib/api/client";
import { currentLocale } from "../../../lib/i18n";
import { formatMs, formatNumber, formatPercent } from "../../../lib/format";

export function OverviewPage() {
  const { t } = useTranslation();
  const locale = currentLocale();
  const monitor = useMonitor(60);
  const usage = useUsage({});

  const snapshot = monitor.data;
  const summary = usage.data?.summary;

  return (
    <div>
      <PageHeader title={t("console.overview.title")} subtitle={t("console.overview.subtitle")} />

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
        <div className="space-y-6">
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <MetricCard
              label={t("console.overview.health")}
              value={
                <StatusPill
                  tone={snapshot.health.status === "ok" ? "success" : "warning"}
                  className="text-sm"
                >
                  {snapshot.health.status === "ok" ? "OK" : snapshot.health.status}
                </StatusPill>
              }
              hint={snapshot.health.checked_at}
              icon={<CheckCircle2 className="size-4" aria-hidden />}
            />
            <MetricCard
              label={t("console.overview.database")}
              value={snapshot.health.database}
              icon={<Database className="size-4" aria-hidden />}
            />
            <MetricCard
              label={t("console.overview.runningSyncs")}
              value={formatNumber(snapshot.queues.running_syncs, locale)}
              hint={`${t("console.overview.pendingErasures")}: ${snapshot.queues.pending_erasure_scopes}`}
              icon={<ListTodo className="size-4" aria-hidden />}
            />
            <MetricCard
              label={t("console.overview.latency")}
              value={formatMs(snapshot.latency.avg_latency_ms, locale)}
              hint={`P95 ${formatMs(snapshot.latency.p95_latency_ms, locale)}`}
              icon={<Clock className="size-4" aria-hidden />}
            />
          </div>

          <div className="grid gap-4 xl:grid-cols-2">
            <Card className="p-4">
              <div className="mb-3 flex items-center justify-between">
                <h2 className="flex items-center gap-2 text-sm font-semibold text-ink">
                  <Activity className="size-4 text-primary" aria-hidden />
                  {t("console.overview.health")}
                </h2>
                <Link to="/console/monitor" className="text-xs text-primary hover:underline">
                  {t("common.details")}
                </Link>
              </div>
              <dl className="grid grid-cols-2 gap-3 text-sm">
                <div>
                  <dt className="text-xs text-muted">{t("console.monitor.runningSyncs")}</dt>
                  <dd className="mt-0.5 font-medium">{snapshot.queues.running_syncs}</dd>
                </div>
                <div>
                  <dt className="text-xs text-muted">{t("console.monitor.failedSyncs")}</dt>
                  <dd className="mt-0.5 font-medium">{snapshot.queues.failed_syncs_in_window}</dd>
                </div>
                <div>
                  <dt className="text-xs text-muted">{t("console.monitor.errorSources")}</dt>
                  <dd className="mt-0.5 font-medium">{snapshot.queues.error_sources}</dd>
                </div>
                <div>
                  <dt className="text-xs text-muted">{t("console.monitor.samples")}</dt>
                  <dd className="mt-0.5 font-medium">{snapshot.latency.samples}</dd>
                </div>
              </dl>
            </Card>

            <Card className="p-4">
              <div className="mb-3 flex items-center justify-between">
                <h2 className="flex items-center gap-2 text-sm font-semibold text-ink">
                  <BarChart3 className="size-4 text-primary" aria-hidden />
                  {t("console.overview.recentUsage")}
                </h2>
                <Link to="/console/usage" className="text-xs text-primary hover:underline">
                  {t("common.details")}
                </Link>
              </div>
              {usage.isLoading ? (
                <div className="space-y-2">
                  <Skeleton className="h-6 w-full" />
                  <Skeleton className="h-6 w-3/4" />
                </div>
              ) : usage.isError || !summary ? (
                <ErrorState
                  title={t("common.errorTitle")}
                  description={errorMessage(usage.error)}
                  onRetry={() => void usage.refetch()}
                  retryLabel={t("common.retry")}
                />
              ) : (
                <div className="grid grid-cols-2 gap-3 text-sm">
                  <div>
                    <div className="text-xs text-muted">{t("console.overview.questions")}</div>
                    <div className="mt-0.5 text-xl font-semibold">
                      {formatNumber(summary.questions, locale)}
                    </div>
                  </div>
                  <div>
                    <div className="text-xs text-muted">{t("console.overview.activeUsers")}</div>
                    <div className="mt-0.5 text-xl font-semibold">
                      {formatNumber(summary.active_users, locale)}
                    </div>
                  </div>
                  <div>
                    <div className="text-xs text-muted">{t("console.overview.resolvedRate")}</div>
                    <div className="mt-0.5 text-xl font-semibold">
                      {formatPercent(summary.resolved_rate, locale)}
                    </div>
                  </div>
                  <div>
                    <div className="text-xs text-muted">{t("console.overview.avgLatency")}</div>
                    <div className="mt-0.5 text-xl font-semibold">
                      {formatMs(summary.avg_latency_ms, locale)}
                    </div>
                  </div>
                </div>
              )}
            </Card>
          </div>
        </div>
      )}
    </div>
  );
}
