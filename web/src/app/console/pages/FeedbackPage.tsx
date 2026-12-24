import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Eye, ThumbsDown, ThumbsUp } from "lucide-react";

import { Button } from "../../../design-system/Button";
import { Field, Input, Select, Textarea } from "../../../design-system/Form";
import { Drawer } from "../../../design-system/Overlay";
import {
  Card,
  ErrorState,
  PageHeader,
  StatusPill,
} from "../../../design-system/Surface";
import { DataTable, type Column } from "../../../design-system/DataTable";
import { useToast } from "../../../design-system/Toast";
import {
  useFeedbackAction,
  useFeedbackList,
  useMe,
} from "../../../lib/api/hooks";
import { errorMessage } from "../../../lib/api/client";
import type { FeedbackRecord } from "../../../lib/api/types";
import { currentLocale } from "../../../lib/i18n";
import { formatDateTime, shortId } from "../../../lib/format";

const STATUSES = ["open", "assigned", "resolved", "wontfix"];

function feedbackTone(status: string) {
  if (status === "open") return "info" as const;
  if (status === "assigned") return "primary" as const;
  if (status === "resolved") return "success" as const;
  return "neutral" as const;
}

export function FeedbackPage() {
  const { t } = useTranslation();
  const locale = currentLocale();
  const toast = useToast();
  const { data: me } = useMe();
  const [status, setStatus] = useState("");
  const [rating, setRating] = useState("");
  const feedbackQuery = useFeedbackList({ status, rating });
  const actionMutation = useFeedbackAction();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [expertId, setExpertId] = useState("");
  const [note, setNote] = useState("");

  const canWrite = Boolean(
    me?.roles.some((role) =>
      ["knowledge_admin", "system_admin", "expert"].includes(role),
    ),
  );
  const rows = useMemo(() => feedbackQuery.data ?? [], [feedbackQuery.data]);
  const selected = useMemo(
    () => rows.find((item) => item.feedback_id === selectedId) ?? null,
    [rows, selectedId],
  );

  const runAction = (
    record: FeedbackRecord,
    action: "assign" | "resolve" | "wontfix",
    body: Record<string, unknown>,
  ) => {
    actionMutation.mutate(
      { feedbackId: record.feedback_id, action, body },
      {
        onSuccess: () => {
          toast.push(t("console.feedback.actionSuccess"), "success");
          setSelectedId(null);
          setExpertId("");
          setNote("");
        },
        onError: (error) => toast.push(errorMessage(error), "error"),
      },
    );
  };

  const columns: Column<FeedbackRecord>[] = [
    {
      key: "rating",
      header: t("console.feedback.rating"),
      render: (row) => (
        <StatusPill tone={row.rating === 1 ? "success" : "danger"}>
          {row.rating === 1 ? (
            <ThumbsUp className="mr-1 size-3" aria-hidden />
          ) : (
            <ThumbsDown className="mr-1 size-3" aria-hidden />
          )}
          {row.rating === 1
            ? t("console.feedback.positive")
            : t("console.feedback.negative")}
        </StatusPill>
      ),
    },
    {
      key: "reason",
      header: t("console.feedback.reason"),
      render: (row) => (
        <span className="line-clamp-2 max-w-[260px] text-xs text-muted">
          {row.reason || "—"}
        </span>
      ),
    },
    {
      key: "answer_id",
      header: t("console.feedback.answerId"),
      render: (row) => (
        <span className="font-mono text-xs">{shortId(row.answer_id, 12)}</span>
      ),
    },
    { key: "principal_id", header: t("console.feedback.principal") },
    {
      key: "status",
      header: t("common.status"),
      render: (row) => (
        <StatusPill tone={feedbackTone(row.status)}>{row.status}</StatusPill>
      ),
    },
    {
      key: "assigned_to",
      header: t("console.feedback.assignedTo"),
      render: (row) => row.assigned_to || "—",
    },
    {
      key: "created_at",
      header: t("console.feedback.created"),
      render: (row) => (
        <span className="text-xs text-muted">
          {formatDateTime(row.created_at, locale)}
        </span>
      ),
    },
    {
      key: "actions",
      header: t("common.actions"),
      render: (row) => (
        <Button
          variant="ghost"
          size="sm"
          aria-label={t("common.details")}
          onClick={() => {
            setSelectedId(row.feedback_id);
            setExpertId("");
            setNote("");
          }}
        >
          <Eye className="size-3.5" aria-hidden />
        </Button>
      ),
    },
  ];

  return (
    <div>
      <PageHeader
        title={t("console.feedback.title")}
        subtitle={t("console.feedback.subtitle")}
      />
      <Card>
        <div className="flex flex-col gap-2 border-b border-border p-3 sm:flex-row">
          <Select
            className="sm:w-48"
            aria-label={t("console.feedback.statusFilter")}
            value={status}
            onChange={(event) => setStatus(event.target.value)}
          >
            <option value="">{`${t("console.feedback.statusFilter")}: ${t("common.all")}`}</option>
            {STATUSES.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </Select>
          <Select
            className="sm:w-48"
            aria-label={t("console.feedback.ratingFilter")}
            value={rating}
            onChange={(event) => setRating(event.target.value)}
          >
            <option value="">{`${t("console.feedback.ratingFilter")}: ${t("common.all")}`}</option>
            <option value="1">{t("console.feedback.positive")}</option>
            <option value="-1">{t("console.feedback.negative")}</option>
          </Select>
        </div>
        {feedbackQuery.isError ? (
          <div className="p-4">
            <ErrorState
              title={t("common.errorTitle")}
              description={errorMessage(feedbackQuery.error)}
              onRetry={() => void feedbackQuery.refetch()}
              retryLabel={t("common.retry")}
            />
          </div>
        ) : (
          <DataTable
            columns={columns}
            rows={rows}
            rowKey={(row) => row.feedback_id}
            loading={feedbackQuery.isLoading}
            emptyTitle={t("console.feedback.noFeedback")}
            ariaLabel={t("console.feedback.title")}
          />
        )}
      </Card>

      <Drawer
        open={Boolean(selected)}
        title={t("console.feedback.title")}
        onClose={() => setSelectedId(null)}
      >
        {selected ? (
          <div className="space-y-5">
            <dl className="grid grid-cols-2 gap-3 rounded-md border border-border bg-surface-muted/40 p-3 text-xs">
              <div>
                <dt className="text-muted">{t("console.feedback.rating")}</dt>
                <dd className="mt-1">
                  <StatusPill tone={selected.rating === 1 ? "success" : "danger"}>
                    {selected.rating === 1
                      ? t("console.feedback.positive")
                      : t("console.feedback.negative")}
                  </StatusPill>
                </dd>
              </div>
              <div>
                <dt className="text-muted">{t("common.status")}</dt>
                <dd className="mt-1">
                  <StatusPill tone={feedbackTone(selected.status)}>
                    {selected.status}
                  </StatusPill>
                </dd>
              </div>
              <div>
                <dt className="text-muted">{t("console.feedback.answerId")}</dt>
                <dd className="mt-1 font-mono break-all">{selected.answer_id}</dd>
              </div>
              <div>
                <dt className="text-muted">{t("console.feedback.principal")}</dt>
                <dd className="mt-1">{selected.principal_id}</dd>
              </div>
              <div>
                <dt className="text-muted">{t("console.feedback.assignedTo")}</dt>
                <dd className="mt-1">{selected.assigned_to || "—"}</dd>
              </div>
              <div>
                <dt className="text-muted">{t("console.feedback.created")}</dt>
                <dd className="mt-1">{formatDateTime(selected.created_at, locale)}</dd>
              </div>
              <div className="col-span-2">
                <dt className="text-muted">{t("console.feedback.reason")}</dt>
                <dd className="mt-1 whitespace-pre-wrap">{selected.reason || "—"}</dd>
              </div>
              <div className="col-span-2">
                <dt className="text-muted">{t("console.feedback.resolutionNote")}</dt>
                <dd className="mt-1 whitespace-pre-wrap">
                  {selected.resolution_note || "—"}
                </dd>
              </div>
            </dl>

            {canWrite ? (
              <div className="space-y-4">
                <div className="rounded-md border border-border p-3">
                  <h3 className="text-sm font-semibold text-ink">
                    {t("console.feedback.assign")}
                  </h3>
                  <div className="mt-2 flex items-end gap-2">
                    <Field
                      label={t("console.feedback.assignExpert")}
                      htmlFor="expert-id"
                      className="flex-1"
                    >
                      <Input
                        id="expert-id"
                        value={expertId}
                        onChange={(event) => setExpertId(event.target.value)}
                        placeholder="expert_01"
                      />
                    </Field>
                    <Button
                      disabled={!expertId.trim()}
                      loading={actionMutation.isPending}
                      onClick={() =>
                        runAction(selected, "assign", { expert_id: expertId.trim() })
                      }
                    >
                      {t("console.feedback.assign")}
                    </Button>
                  </div>
                </div>

                <div className="rounded-md border border-border p-3">
                  <h3 className="text-sm font-semibold text-ink">
                    {t("console.feedback.resolve")} / {t("console.feedback.wontfix")}
                  </h3>
                  <Field
                    label={t("console.feedback.note")}
                    htmlFor="resolution-note"
                    className="mt-2"
                  >
                    <Textarea
                      id="resolution-note"
                      value={note}
                      onChange={(event) => setNote(event.target.value)}
                      placeholder={t("console.feedback.notePlaceholder")}
                    />
                  </Field>
                  <div className="mt-2 flex justify-end gap-2">
                    <Button
                      variant="secondary"
                      loading={actionMutation.isPending}
                      onClick={() =>
                        runAction(selected, "wontfix", {
                          resolution_note: note.trim() || null,
                        })
                      }
                    >
                      {t("console.feedback.wontfix")}
                    </Button>
                    <Button
                      disabled={!note.trim()}
                      loading={actionMutation.isPending}
                      onClick={() =>
                        runAction(selected, "resolve", {
                          resolution_note: note.trim(),
                        })
                      }
                    >
                      {t("console.feedback.resolve")}
                    </Button>
                  </div>
                </div>
              </div>
            ) : null}
          </div>
        ) : null}
      </Drawer>
    </div>
  );
}
