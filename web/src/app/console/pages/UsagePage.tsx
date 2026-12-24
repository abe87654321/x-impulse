import { useState } from "react";
import { useTranslation } from "react-i18next";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Search } from "lucide-react";

import { Button } from "../../../design-system/Button";
import { Input, Select } from "../../../design-system/Form";
import { MetricCard } from "../../../design-system/MetricCard";
import {
  Card,
  EmptyState,
  ErrorState,
  PageHeader,
  Skeleton,
} from "../../../design-system/Surface";
import { DataTable, type Column } from "../../../design-system/DataTable";
import { useUsage, type UsageFilters } from "../../../lib/api/hooks";
import { errorMessage } from "../../../lib/api/client";
import type { UsageRow } from "../../../lib/api/types";
import { currentLocale } from "../../../lib/i18n";
import { formatMs, formatNumber, formatPercent } from "../../../lib/format";

export function UsagePage() {
  const { t } = useTranslation();
  const locale = currentLocale();
  const [draft, setDraft] = useState<UsageFilters>({});
  const [applied, setApplied] = useState<UsageFilters>({});
  const usage = useUsage(applied);
  const report = usage.data;

  const columns: Column<UsageRow>[] = [
    {
      key: "key",
      header: t("console.usage.breakdownKey"),
      render: (row) => <span className="font-medium">{row.key || "—"}</span>,
    },
    {
      key: "questions",
      header: t("console.usage.questions"),
      render: (row) => formatNumber(row.questions, locale),
    },
    {
      key: "active_users",
      header: t("console.usage.activeUsers"),
      render: (row) => formatNumber(row.active_users, locale),
    },
    {
      key: "resolved_rate",
      header: t("console.usage.resolvedRate"),
      render: (row) => formatPercent(row.resolved_rate, locale),
    },
    {
      key: "refused",
      header: t("console.usage.refused"),
      render: (row) => formatNumber(row.refused, locale),
    },
    {
      key: "upvotes",
      header: t("console.usage.upvotes"),
      render: (row) => formatNumber(row.upvotes, locale),
    },
    {
      key: "downvotes",
      header: t("console.usage.downvotes"),
      render: (row) => formatNumber(row.downvotes, locale),
    },
    {
      key: "avg_latency_ms",
      header: t("console.usage.avgLatency"),
      render: (row) => formatMs(row.avg_latency_ms, locale),
    },
  ];

  const chartRows = (report?.rows ?? []).map((row) => ({
    name: row.key || "—",
    questions: row.questions,
    refused: row.refused,
  }));

  return (
    <div>
      <PageHeader title={t("console.usage.title")} subtitle={t("console.usage.subtitle")} />

      <Card className="mb-4 p-3">
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
          <label className="space-y-1 text-xs text-muted">
            <span>{t("console.usage.from")}</span>
            <Input
              type="datetime-local"
              value={draft.from ?? ""}
              onChange={(event) => setDraft({ ...draft, from: event.target.value })}
            />
          </label>
          <label className="space-y-1 text-xs text-muted">
            <span>{t("console.usage.to")}</span>
            <Input
              type="datetime-local"
              value={draft.to ?? ""}
              onChange={(event) => setDraft({ ...draft, to: event.target.value })}
            />
          </label>
          <label className="space-y-1 text-xs text-muted">
            <span>{t("console.usage.groupBy")}</span>
            <Select
              value={draft.group_by ?? ""}
              onChange={(event) => setDraft({ ...draft, group_by: event.target.value })}
            >
              <option value="">{t("console.usage.noGroup")}</option>
              <option value="day">{t("console.usage.byDay")}</option>
              <option value="department">{t("console.usage.byDepartment")}</option>
              <option value="scenario">{t("console.usage.byScenario")}</option>
              <option value="intent">{t("console.usage.byIntent")}</option>
            </Select>
          </label>
          <label className="space-y-1 text-xs text-muted">
            <span>{t("console.usage.department")}</span>
            <Input
              value={draft.department ?? ""}
              onChange={(event) => setDraft({ ...draft, department: event.target.value })}
            />
          </label>
          <label className="space-y-1 text-xs text-muted">
            <span>{t("console.usage.scenario")}</span>
            <Input
              value={draft.scenario ?? ""}
              onChange={(event) => setDraft({ ...draft, scenario: event.target.value })}
            />
          </label>
        </div>
        <div className="mt-3 flex justify-end">
          <Button onClick={() => setApplied({ ...draft })}>
            <Search className="size-4" aria-hidden />
            {t("console.usage.run")}
          </Button>
        </div>
      </Card>

      {usage.isLoading ? (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {Array.from({ length: 4 }).map((_, index) => (
            <Skeleton key={index} className="h-24 w-full" />
          ))}
        </div>
      ) : usage.isError || !report ? (
        <ErrorState
          title={t("common.errorTitle")}
          description={errorMessage(usage.error)}
          onRetry={() => void usage.refetch()}
          retryLabel={t("common.retry")}
        />
      ) : (
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <MetricCard
              label={t("console.usage.questions")}
              value={formatNumber(report.summary.questions, locale)}
            />
            <MetricCard
              label={t("console.usage.activeUsers")}
              value={formatNumber(report.summary.active_users, locale)}
            />
            <MetricCard
              label={t("console.usage.resolvedRate")}
              value={formatPercent(report.summary.resolved_rate, locale)}
            />
            <MetricCard
              label={t("console.usage.avgLatency")}
              value={formatMs(report.summary.avg_latency_ms, locale)}
            />
            <MetricCard
              label={t("console.usage.refused")}
              value={formatNumber(report.summary.refused, locale)}
            />
            <MetricCard
              label={t("console.usage.upvotes")}
              value={formatNumber(report.summary.upvotes, locale)}
            />
            <MetricCard
              label={t("console.usage.downvotes")}
              value={formatNumber(report.summary.downvotes, locale)}
            />
            <MetricCard
              label={t("console.usage.expertConsultations")}
              value={formatNumber(report.summary.expert_consultations, locale)}
            />
          </div>

          {report.group_by ? (
            <Card className="p-4">
              <h2 className="mb-3 text-sm font-semibold text-ink">
                {t("console.usage.trend")}
              </h2>
              {chartRows.length ? (
                <div className="h-64 w-full" aria-label={t("console.usage.trend")}>
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={chartRows}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="name" tick={{ fontSize: 11 }} />
                      <YAxis tick={{ fontSize: 11 }} allowDecimals={false} />
                      <Tooltip />
                      <Legend />
                      <Bar
                        dataKey="questions"
                        name={t("console.usage.questions")}
                        fill="#2457D6"
                        radius={[4, 4, 0, 0]}
                      />
                      <Bar
                        dataKey="refused"
                        name={t("console.usage.refused")}
                        fill="#B45309"
                        radius={[4, 4, 0, 0]}
                      />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              ) : (
                <EmptyState title={t("console.usage.noRows")} />
              )}
            </Card>
          ) : null}

          <Card>
            <div className="border-b border-border px-4 py-3 text-sm font-semibold text-ink">
              {t("console.usage.breakdown")}
            </div>
            <DataTable
              columns={columns}
              rows={report.rows}
              rowKey={(row) => row.key}
              emptyTitle={t("console.usage.noRows")}
              ariaLabel={t("console.usage.breakdown")}
            />
          </Card>
        </div>
      )}
    </div>
  );
}
