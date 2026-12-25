import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Pencil, Plus, Search, Trash2 } from "lucide-react";

import { Button } from "../../../design-system/Button";
import { Field, Input, Select, Textarea } from "../../../design-system/Form";
import { ConfirmDialog, Modal } from "../../../design-system/Overlay";
import { Card, ErrorState, PageHeader, StatusPill } from "../../../design-system/Surface";
import { DataTable, type Column } from "../../../design-system/DataTable";
import { useToast } from "../../../design-system/Toast";
import { useMe, useSources, useSourceMutations } from "../../../lib/api/hooks";
import { errorMessage } from "../../../lib/api/client";
import type { SourceRecord } from "../../../lib/api/types";

const SOURCE_TYPES = [
  "upload",
  "confluence",
  "sharepoint",
  "notion",
  "smb",
  "s3",
  "rdbms",
  "ticket",
];
const SYNC_POLICIES = ["realtime", "scheduled", "manual"];
const AUDIENCES = ["internal_only", "customer_safe"];
const TRUST_TIERS = ["authoritative", "curated", "internal", "user_generated", "external"];
const STATUSES = ["active", "paused", "error", "disabled"];

interface SourceFormState {
  source_id: string;
  display_name: string;
  source_type: string;
  sync_policy: string;
  sync_interval_sec: string;
  audience: string;
  trust_tier: string;
  status: string;
  authorization_basis: string;
  usage_scope: string;
}

function emptyForm(): SourceFormState {
  return {
    source_id: "",
    display_name: "",
    source_type: "upload",
    sync_policy: "scheduled",
    sync_interval_sec: "",
    audience: "internal_only",
    trust_tier: "internal",
    status: "active",
    authorization_basis: "",
    usage_scope: "",
  };
}

function statusTone(status: string) {
  if (status === "active") return "success" as const;
  if (status === "error") return "danger" as const;
  if (status === "paused") return "warning" as const;
  return "neutral" as const;
}

export function SourcesPage() {
  const { t } = useTranslation();
  const toast = useToast();
  const { data: me } = useMe();
  const sourcesQuery = useSources();
  const mutations = useSourceMutations();
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [audienceFilter, setAudienceFilter] = useState("");
  const [editing, setEditing] = useState<SourceRecord | null>(null);
  const [formOpen, setFormOpen] = useState(false);
  const [form, setForm] = useState<SourceFormState>(emptyForm);
  const [formError, setFormError] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<SourceRecord | null>(null);
  const [takedownTarget, setTakedownTarget] = useState<SourceRecord | null>(null);

  const canWrite = Boolean(
    me?.roles.some((role) => role === "knowledge_admin" || role === "system_admin"),
  );

  const rows = useMemo(() => {
    const list = sourcesQuery.data ?? [];
    const keyword = search.trim().toLowerCase();
    return list.filter((item) => {
      if (statusFilter && item.status !== statusFilter) return false;
      if (audienceFilter && item.audience !== audienceFilter) return false;
      if (!keyword) return true;
      return (
        item.source_id.toLowerCase().includes(keyword) ||
        item.display_name.toLowerCase().includes(keyword) ||
        item.source_type.toLowerCase().includes(keyword)
      );
    });
  }, [sourcesQuery.data, search, statusFilter, audienceFilter]);

  const openCreate = () => {
    setEditing(null);
    setForm(emptyForm());
    setFormError("");
    setFormOpen(true);
  };

  const openEdit = (record: SourceRecord) => {
    setEditing(record);
    setForm({
      source_id: record.source_id,
      display_name: record.display_name,
      source_type: record.source_type,
      sync_policy: record.sync_policy,
      sync_interval_sec:
        record.sync_interval_sec === null ? "" : String(record.sync_interval_sec),
      audience: record.audience,
      trust_tier: record.trust_tier,
      status: record.status,
      authorization_basis: record.authorization_basis ?? "",
      usage_scope: record.usage_scope ?? "",
    });
    setFormError("");
    setFormOpen(true);
  };

  const submitForm = () => {
    if (!editing && !form.source_id.trim()) {
      setFormError(t("console.sources.sourceId"));
      return;
    }
    if (!form.display_name.trim()) {
      setFormError(t("console.sources.displayName"));
      return;
    }
    let interval: number | null = null;
    if (form.sync_interval_sec.trim()) {
      const parsed = Number(form.sync_interval_sec);
      if (!Number.isInteger(parsed) || parsed <= 0) {
        setFormError("sync_interval_sec must be a positive integer");
        return;
      }
      interval = parsed;
    }
    const common: Record<string, unknown> = {
      display_name: form.display_name.trim(),
      sync_policy: form.sync_policy,
      sync_interval_sec: interval,
      audience: form.audience,
      trust_tier: form.trust_tier,
      authorization_basis: form.authorization_basis.trim() || null,
      usage_scope: form.usage_scope.trim() || null,
    };
    setFormError("");
    if (editing) {
      mutations.update.mutate(
        { sourceId: editing.source_id, fields: { ...common, status: form.status } },
        {
          onSuccess: () => {
            toast.push(t("console.sources.saveSuccess"), "success");
            setFormOpen(false);
          },
          onError: (error) => setFormError(errorMessage(error)),
        },
      );
    } else {
      mutations.create.mutate(
        {
          ...common,
          source_id: form.source_id.trim(),
          source_type: form.source_type,
        },
        {
          onSuccess: () => {
            toast.push(t("console.sources.saveSuccess"), "success");
            setFormOpen(false);
          },
          onError: (error) => setFormError(errorMessage(error)),
        },
      );
    }
  };

  const columns: Column<SourceRecord>[] = [
    {
      key: "display_name",
      header: t("console.sources.displayName"),
      render: (row) => (
        <div>
          <div className="font-medium text-ink">{row.display_name}</div>
          <div className="text-xs text-muted">{row.source_id}</div>
        </div>
      ),
    },
    {
      key: "source_type",
      header: t("console.sources.sourceType"),
      render: (row) => <span className="text-xs text-muted">{row.source_type}</span>,
    },
    {
      key: "sync_policy",
      header: t("console.sources.syncPolicy"),
      render: (row) => row.sync_policy,
    },
    {
      key: "audience",
      header: t("console.sources.audience"),
      render: (row) => (
        <StatusPill tone={row.audience === "customer_safe" ? "warning" : "neutral"}>
          {row.audience}
        </StatusPill>
      ),
    },
    { key: "trust_tier", header: t("console.sources.trustTier") },
    {
      key: "status",
      header: t("console.sources.status"),
      render: (row) => (
        <StatusPill tone={statusTone(row.status)}>{row.status}</StatusPill>
      ),
    },
    {
      key: "authorization_basis",
      header: t("console.sources.authorizationBasis"),
      render: (row) => (
        <span className="line-clamp-2 max-w-[220px] text-xs text-muted">
          {row.authorization_basis || "—"}
        </span>
      ),
    },
    {
      key: "actions",
      header: t("common.actions"),
      className: "w-36",
      render: (row) =>
        canWrite ? (
          <div className="flex items-center gap-1">
            <Button
              variant="ghost"
              size="sm"
              aria-label={t("common.edit")}
              onClick={() => openEdit(row)}
            >
              <Pencil className="size-3.5" aria-hidden />
            </Button>
            <Button
              variant="ghost"
              size="sm"
              aria-label={t("console.sources.takedown")}
              onClick={() => setTakedownTarget(row)}
            >
              <Trash2 className="size-3.5 text-warning" aria-hidden />
            </Button>
            <Button
              variant="ghost"
              size="sm"
              aria-label={t("common.delete")}
              onClick={() => setDeleteTarget(row)}
            >
              <Trash2 className="size-3.5 text-danger" aria-hidden />
            </Button>
          </div>
        ) : (
          <span className="text-xs text-muted">—</span>
        ),
    },
  ];

  return (
    <div>
      <PageHeader
        title={t("console.sources.title")}
        subtitle={t("console.sources.subtitle")}
        actions={
          canWrite ? (
            <Button onClick={openCreate}>
              <Plus className="size-4" aria-hidden />
              {t("console.sources.create")}
            </Button>
          ) : null
        }
      />

      <Card>
        <div className="flex flex-col gap-2 border-b border-border p-3 sm:flex-row sm:items-center">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted" aria-hidden />
            <Input
              className="pl-8"
              placeholder={t("common.filter")}
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              aria-label={t("common.filter")}
            />
          </div>
          <Select
            className="sm:w-36"
            aria-label={t("console.sources.status")}
            value={statusFilter}
            onChange={(event) => setStatusFilter(event.target.value)}
          >
            <option value="">{`${t("console.sources.status")}: ${t("common.all")}`}</option>
            {STATUSES.map((status) => (
              <option key={status} value={status}>
                {status}
              </option>
            ))}
          </Select>
          <Select
            className="sm:w-44"
            aria-label={t("console.sources.audience")}
            value={audienceFilter}
            onChange={(event) => setAudienceFilter(event.target.value)}
          >
            <option value="">{`${t("console.sources.audience")}: ${t("common.all")}`}</option>
            {AUDIENCES.map((audience) => (
              <option key={audience} value={audience}>
                {audience}
              </option>
            ))}
          </Select>
        </div>
        {sourcesQuery.isError ? (
          <div className="p-4">
            <ErrorState
              title={t("common.errorTitle")}
              description={errorMessage(sourcesQuery.error)}
              onRetry={() => void sourcesQuery.refetch()}
              retryLabel={t("common.retry")}
            />
          </div>
        ) : (
          <DataTable
            columns={columns}
            rows={rows}
            rowKey={(row) => row.source_id}
            loading={sourcesQuery.isLoading}
            emptyTitle={t("common.noData")}
            ariaLabel={t("console.sources.title")}
          />
        )}
      </Card>

      <Modal
        open={formOpen}
        title={
          editing ? t("console.sources.edit") : t("console.sources.create")
        }
        onClose={() => setFormOpen(false)}
        size="lg"
        footer={
          <>
            <Button variant="secondary" onClick={() => setFormOpen(false)}>
              {t("common.cancel")}
            </Button>
            <Button
              onClick={submitForm}
              loading={mutations.create.isPending || mutations.update.isPending}
            >
              {t("common.save")}
            </Button>
          </>
        }
      >
        <div className="grid gap-4 sm:grid-cols-2">
          {!editing ? (
            <Field label={t("console.sources.sourceId")} htmlFor="source-id" required>
              <Input
                id="source-id"
                value={form.source_id}
                onChange={(event) =>
                  setForm({ ...form, source_id: event.target.value })
                }
                placeholder="src_confluence_hr"
              />
            </Field>
          ) : (
            <Field label={t("console.sources.sourceId")} htmlFor="source-id">
              <Input id="source-id" value={form.source_id} disabled />
            </Field>
          )}
          <Field label={t("console.sources.displayName")} htmlFor="source-name" required>
            <Input
              id="source-name"
              value={form.display_name}
              onChange={(event) =>
                setForm({ ...form, display_name: event.target.value })
              }
            />
          </Field>
          <Field label={t("console.sources.sourceType")} htmlFor="source-type">
            <Select
              id="source-type"
              value={form.source_type}
              disabled={Boolean(editing)}
              onChange={(event) =>
                setForm({ ...form, source_type: event.target.value })
              }
            >
              {SOURCE_TYPES.map((type) => (
                <option key={type} value={type}>
                  {type}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={t("console.sources.syncPolicy")} htmlFor="sync-policy">
            <Select
              id="sync-policy"
              value={form.sync_policy}
              onChange={(event) =>
                setForm({ ...form, sync_policy: event.target.value })
              }
            >
              {SYNC_POLICIES.map((policy) => (
                <option key={policy} value={policy}>
                  {policy}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={t("console.sources.syncInterval")} htmlFor="sync-interval">
            <Input
              id="sync-interval"
              type="number"
              min={1}
              value={form.sync_interval_sec}
              onChange={(event) =>
                setForm({ ...form, sync_interval_sec: event.target.value })
              }
            />
          </Field>
          <Field label={t("console.sources.trustTier")} htmlFor="trust-tier">
            <Select
              id="trust-tier"
              value={form.trust_tier}
              onChange={(event) =>
                setForm({ ...form, trust_tier: event.target.value })
              }
            >
              {TRUST_TIERS.map((tier) => (
                <option key={tier} value={tier}>
                  {tier}
                </option>
              ))}
            </Select>
          </Field>
          <Field
            label={t("console.sources.audience")}
            htmlFor="audience"
            hint={
              form.audience === "customer_safe"
                ? t("console.sources.audienceWarning")
                : undefined
            }
          >
            <Select
              id="audience"
              value={form.audience}
              onChange={(event) =>
                setForm({ ...form, audience: event.target.value })
              }
            >
              {AUDIENCES.map((audience) => (
                <option key={audience} value={audience}>
                  {audience}
                </option>
              ))}
            </Select>
          </Field>
          {editing ? (
            <Field label={t("console.sources.status")} htmlFor="source-status">
              <Select
                id="source-status"
                value={form.status}
                onChange={(event) =>
                  setForm({ ...form, status: event.target.value })
                }
              >
                {STATUSES.map((status) => (
                  <option key={status} value={status}>
                    {status}
                  </option>
                ))}
              </Select>
            </Field>
          ) : null}
          <div className="sm:col-span-2">
            <Field
              label={t("console.sources.authorizationBasis")}
              htmlFor="authorization-basis"
              hint={t("console.sources.authorizationBasisHint")}
            >
              <Textarea
                id="authorization-basis"
                value={form.authorization_basis}
                onChange={(event) =>
                  setForm({ ...form, authorization_basis: event.target.value })
                }
              />
            </Field>
          </div>
          <div className="sm:col-span-2">
            <Field label={t("console.sources.usageScope")} htmlFor="usage-scope">
              <Textarea
                id="usage-scope"
                value={form.usage_scope}
                onChange={(event) =>
                  setForm({ ...form, usage_scope: event.target.value })
                }
              />
            </Field>
          </div>
          {formError ? (
            <div className="rounded-md border border-danger/20 bg-danger-subtle px-3 py-2 text-sm text-danger sm:col-span-2" role="alert">
              {formError}
            </div>
          ) : null}
        </div>
      </Modal>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title={t("console.sources.deleteConfirm")}
        description={t("console.sources.deleteConfirmDesc")}
        confirmLabel={t("common.delete")}
        danger
        loading={mutations.remove.isPending}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => {
          if (!deleteTarget) return;
          mutations.remove.mutate(deleteTarget.source_id, {
            onSuccess: () => {
              toast.push(t("console.sources.deleteSuccess"), "success");
              setDeleteTarget(null);
            },
            onError: (error) => toast.push(errorMessage(error), "error"),
          });
        }}
      />

      <ConfirmDialog
        open={Boolean(takedownTarget)}
        title={t("console.sources.takedownConfirm")}
        confirmLabel={t("console.sources.takedown")}
        danger
        loading={mutations.takedown.isPending}
        onCancel={() => setTakedownTarget(null)}
        onConfirm={() => {
          if (!takedownTarget) return;
          mutations.takedown.mutate(takedownTarget.source_id, {
            onSuccess: () => {
              toast.push(t("console.sources.takedownSuccess"), "success");
              setTakedownTarget(null);
            },
            onError: (error) => toast.push(errorMessage(error), "error"),
          });
        }}
      />
    </div>
  );
}
