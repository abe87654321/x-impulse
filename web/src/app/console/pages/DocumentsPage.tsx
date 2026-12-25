import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Eye, RefreshCw, ShieldOff, Upload } from "lucide-react";

import { Button } from "../../../design-system/Button";
import { Field, Select } from "../../../design-system/Form";
import { ConfirmDialog, Drawer, Modal } from "../../../design-system/Overlay";
import {
  Card,
  ErrorState,
  PageHeader,
  Skeleton,
  StatusPill,
} from "../../../design-system/Surface";
import { DataTable, type Column } from "../../../design-system/DataTable";
import { useToast } from "../../../design-system/Toast";
import {
  useDocument,
  useDocumentMutations,
  useDocuments,
  useMe,
  useSources,
  useUploadDocument,
} from "../../../lib/api/hooks";
import { errorMessage } from "../../../lib/api/client";
import type { DocumentSummary } from "../../../lib/api/types";

const STATUSES = ["indexed", "pending", "failed", "taken_down"];

function docStatusTone(status: string) {
  if (status === "indexed") return "success" as const;
  if (status === "failed") return "danger" as const;
  if (status === "taken_down") return "warning" as const;
  return "neutral" as const;
}

export function DocumentsPage() {
  const { t } = useTranslation();
  const toast = useToast();
  const { data: me } = useMe();
  const sourcesQuery = useSources();
  const [sourceId, setSourceId] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(0);
  const limit = 20;
  const documentsQuery = useDocuments({
    source_id: sourceId || undefined,
    status: status || undefined,
    limit,
    offset: page * limit,
  });
  const mutations = useDocumentMutations();
  const [selectedDocId, setSelectedDocId] = useState<string | null>(null);
  const detailQuery = useDocument(selectedDocId);
  const [rerunTarget, setRerunTarget] = useState<DocumentSummary | null>(null);
  const [takedownTarget, setTakedownTarget] = useState<DocumentSummary | null>(null);
  const uploadMutation = useUploadDocument();
  const [uploadOpen, setUploadOpen] = useState(false);
  const [uploadSourceId, setUploadSourceId] = useState("");
  const [uploadFiles, setUploadFiles] = useState<File[]>([]);
  const [uploadError, setUploadError] = useState("");
  const [uploading, setUploading] = useState(false);

  const canWrite = Boolean(
    me?.roles.some((role) => role === "knowledge_admin" || role === "system_admin"),
  );
  const uploadSource = (sourcesQuery.data ?? []).find(
    (item) => item.source_id === uploadSourceId,
  );

  const openUpload = () => {
    setUploadSourceId(sourceId || sourcesQuery.data?.[0]?.source_id || "");
    setUploadFiles([]);
    setUploadError("");
    setUploadOpen(true);
  };

  const startUpload = async () => {
    if (!uploadSourceId) {
      setUploadError(t("console.documents.uploadSource"));
      return;
    }
    if (!uploadFiles.length) {
      setUploadError(t("console.documents.uploadNoFiles"));
      return;
    }
    setUploading(true);
    setUploadError("");
    let succeeded = 0;
    const failures: string[] = [];
    for (const file of uploadFiles) {
      try {
        const content = await file.text();
        await uploadMutation.mutateAsync({
          source_id: uploadSourceId,
          filename: file.name,
          content,
          mime_type: file.type || undefined,
        });
        succeeded += 1;
      } catch (error) {
        failures.push(`${file.name}: ${errorMessage(error)}`);
      }
    }
    setUploading(false);
    if (succeeded > 0) {
      toast.push(
        t("console.documents.uploadSuccess", { count: succeeded }),
        "success",
      );
      setPage(0);
    }
    if (failures.length) {
      setUploadError(failures.join("\n"));
    } else {
      setUploadOpen(false);
      setUploadFiles([]);
    }
  };

  const columns: Column<DocumentSummary>[] = [
    {
      key: "title",
      header: t("console.documents.docTitle"),
      render: (row) => (
        <div>
          <div className="font-medium text-ink">{row.title}</div>
          <div className="text-xs text-muted">{row.doc_id}</div>
        </div>
      ),
    },
    {
      key: "source_id",
      header: t("console.documents.sourceFilter"),
      render: (row) => <span className="text-xs text-muted">{row.source_id}</span>,
    },
    {
      key: "status",
      header: t("common.status"),
      render: (row) => (
        <StatusPill tone={docStatusTone(row.status)}>{row.status}</StatusPill>
      ),
    },
    { key: "audience", header: t("console.documents.audience") },
    { key: "version", header: t("console.documents.version") },
    {
      key: "chunk_count",
      header: t("console.documents.chunkCount"),
      render: (row) => <span className="tabular-nums">{row.chunk_count}</span>,
    },
    {
      key: "actions",
      header: t("common.actions"),
      className: "w-32",
      render: (row) => (
        <div className="flex items-center gap-1">
          <Button
            variant="ghost"
            size="sm"
            aria-label={t("console.documents.detail")}
            onClick={() => setSelectedDocId(row.doc_id)}
          >
            <Eye className="size-3.5" aria-hidden />
          </Button>
          {canWrite ? (
            <>
              {sourceTypeById.get(row.source_id) !== "upload" ? (
                <Button
                  variant="ghost"
                  size="sm"
                  aria-label={t("console.documents.rerun")}
                  onClick={() => setRerunTarget(row)}
                >
                  <RefreshCw className="size-3.5" aria-hidden />
                </Button>
              ) : null}
              <Button
                variant="ghost"
                size="sm"
                aria-label={t("console.documents.takedown")}
                onClick={() => setTakedownTarget(row)}
              >
                <ShieldOff className="size-3.5 text-danger" aria-hidden />
              </Button>
            </>
          ) : null}
        </div>
      ),
    },
  ];

  const rows = documentsQuery.data ?? [];
  const hasNext = rows.length === limit;
  const sourceTypeById = new Map(
    (sourcesQuery.data ?? []).map((source) => [source.source_id, source.source_type]),
  );

  return (
    <div>
      <PageHeader
        title={t("console.documents.title")}
        subtitle={t("console.documents.subtitle")}
        actions={
          canWrite ? (
            <Button onClick={openUpload}>
              <Upload className="size-4" aria-hidden />
              {t("console.documents.upload")}
            </Button>
          ) : null
        }
      />

      <Card>
        <div className="flex flex-col gap-2 border-b border-border p-3 sm:flex-row">
          <Select
            className="sm:w-56"
            aria-label={t("console.documents.sourceFilter")}
            value={sourceId}
            onChange={(event) => {
              setSourceId(event.target.value);
              setPage(0);
            }}
          >
            <option value="">{`${t("console.documents.sourceFilter")}: ${t("common.all")}`}</option>
            {(sourcesQuery.data ?? []).map((source) => (
              <option key={source.source_id} value={source.source_id}>
                {source.display_name}
              </option>
            ))}
          </Select>
          <Select
            className="sm:w-48"
            aria-label={t("console.documents.statusFilter")}
            value={status}
            onChange={(event) => {
              setStatus(event.target.value);
              setPage(0);
            }}
          >
            <option value="">{`${t("console.documents.statusFilter")}: ${t("common.all")}`}</option>
            {STATUSES.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </Select>
        </div>
        {documentsQuery.isError ? (
          <div className="p-4">
            <ErrorState
              title={t("common.errorTitle")}
              description={errorMessage(documentsQuery.error)}
              onRetry={() => void documentsQuery.refetch()}
              retryLabel={t("common.retry")}
            />
          </div>
        ) : (
          <DataTable
            columns={columns}
            rows={rows}
            rowKey={(row) => row.doc_id}
            loading={documentsQuery.isLoading}
            emptyTitle={t("console.documents.noDocuments")}
            ariaLabel={t("console.documents.title")}
          />
        )}
        <div className="flex items-center justify-between border-t border-border px-3 py-2.5 text-xs text-muted">
          <span>{`${t("common.time")} / ${t("console.documents.title")}`}</span>
          <div className="flex items-center gap-2">
            <Button
              variant="secondary"
              size="sm"
              disabled={page === 0}
              onClick={() => setPage((current) => Math.max(0, current - 1))}
            >
              ←
            </Button>
            <span>{page + 1}</span>
            <Button
              variant="secondary"
              size="sm"
              disabled={!hasNext}
              onClick={() => setPage((current) => current + 1)}
            >
              →
            </Button>
          </div>
        </div>
      </Card>

      <Drawer
        open={Boolean(selectedDocId)}
        title={t("console.documents.detail")}
        onClose={() => setSelectedDocId(null)}
      >
        {detailQuery.isLoading ? (
          <div className="space-y-2">
            <Skeleton className="h-6 w-1/2" />
            <Skeleton className="h-20 w-full" />
          </div>
        ) : detailQuery.isError ? (
          <ErrorState
            title={t("common.errorTitle")}
            description={errorMessage(detailQuery.error)}
            onRetry={() => void detailQuery.refetch()}
            retryLabel={t("common.retry")}
          />
        ) : detailQuery.data ? (
          <div className="space-y-4">
            <div>
              <h3 className="text-base font-semibold text-ink">
                {detailQuery.data.title}
              </h3>
              <p className="mt-0.5 text-xs text-muted">{detailQuery.data.doc_id}</p>
            </div>
            <dl className="grid grid-cols-2 gap-3 rounded-md border border-border bg-surface-muted/40 p-3 text-xs">
              <div>
                <dt className="text-muted">{t("console.documents.sourceFilter")}</dt>
                <dd className="mt-0.5 font-medium">{detailQuery.data.source_id}</dd>
              </div>
              <div>
                <dt className="text-muted">{t("common.status")}</dt>
                <dd className="mt-0.5">
                  <StatusPill tone={docStatusTone(detailQuery.data.status)}>
                    {detailQuery.data.status}
                  </StatusPill>
                </dd>
              </div>
              <div>
                <dt className="text-muted">{t("console.documents.externalId")}</dt>
                <dd className="mt-0.5 break-all">{detailQuery.data.external_id}</dd>
              </div>
              <div>
                <dt className="text-muted">{t("console.documents.version")}</dt>
                <dd className="mt-0.5">{detailQuery.data.version}</dd>
              </div>
              <div>
                <dt className="text-muted">{t("console.documents.audience")}</dt>
                <dd className="mt-0.5">{detailQuery.data.audience}</dd>
              </div>
              <div>
                <dt className="text-muted">{t("console.documents.chunkCount")}</dt>
                <dd className="mt-0.5">{detailQuery.data.chunks.length}</dd>
              </div>
            </dl>

            <div className="space-y-2">
              <h4 className="text-sm font-semibold text-ink">
                {t("console.documents.chunks")}
              </h4>
              {detailQuery.data.chunks.length === 0 ? (
                <p className="text-xs text-muted">{t("common.noData")}</p>
              ) : (
                detailQuery.data.chunks.map((chunk) => (
                  <div
                    key={chunk.chunk_id}
                    className="rounded-md border border-border p-3"
                  >
                    <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted">
                      <span>#{chunk.seq}</span>
                      {chunk.section_path ? (
                        <span>
                          {t("console.documents.section")}: {chunk.section_path}
                        </span>
                      ) : null}
                      {chunk.page_no !== null ? (
                        <span>
                          {t("console.documents.page")}: {chunk.page_no}
                        </span>
                      ) : null}
                      {chunk.clause_no ? (
                        <span>
                          {t("console.documents.clause")}: {chunk.clause_no}
                        </span>
                      ) : null}
                      <span>
                        {t("console.documents.charRange")}: {chunk.char_start}–{chunk.char_end}
                      </span>
                      <span>v{chunk.version}</span>
                    </div>
                    <div className="answer-text mt-2 text-sm text-ink">{chunk.content}</div>
                  </div>
                ))
              )}
            </div>
          </div>
        ) : null}
      </Drawer>

      <Modal
        open={uploadOpen}
        title={t("console.documents.uploadTitle")}
        onClose={() => {
          if (!uploading) setUploadOpen(false);
        }}
        size="lg"
        footer={
          <>
            <Button
              variant="secondary"
              onClick={() => setUploadOpen(false)}
              disabled={uploading}
            >
              {t("common.cancel")}
            </Button>
            <Button onClick={() => void startUpload()} loading={uploading}>
              <Upload className="size-4" aria-hidden />
              {t("console.documents.uploadStart")}
            </Button>
          </>
        }
      >
        <div className="space-y-4">
          <Field
            label={t("console.documents.uploadSource")}
            htmlFor="upload-source"
            required
          >
            <Select
              id="upload-source"
              value={uploadSourceId}
              onChange={(event) => setUploadSourceId(event.target.value)}
            >
              <option value="">—</option>
              {(sourcesQuery.data ?? []).map((source) => (
                <option key={source.source_id} value={source.source_id}>
                  {source.display_name} ({source.source_id})
                </option>
              ))}
            </Select>
          </Field>
          {uploadSource && !(uploadSource.authorization_basis ?? "").trim() ? (
            <div className="rounded-md border border-warning/25 bg-warning-subtle px-3 py-2 text-xs text-warning" role="alert">
              {t("console.documents.uploadAuthWarning")}
            </div>
          ) : null}
          <Field
            label={t("console.documents.uploadFiles")}
            htmlFor="upload-files"
            required
          >
            <input
              id="upload-files"
              type="file"
              multiple
              accept=".txt,.md,.markdown,text/plain,text/markdown"
              onChange={(event) =>
                setUploadFiles(Array.from(event.target.files ?? []))
              }
              className="block w-full cursor-pointer text-sm text-muted file:mr-3 file:rounded-md file:border file:border-border file:bg-surface file:px-3 file:py-1.5 file:text-sm file:text-ink hover:file:bg-surface-muted"
            />
          </Field>
          <p className="text-xs text-muted">{t("console.documents.uploadHint")}</p>
          {uploadFiles.length ? (
            <ul className="space-y-1 rounded-md border border-border bg-surface-muted/40 p-3 text-xs">
              {uploadFiles.map((file) => (
                <li key={`${file.name}-${file.size}`} className="flex justify-between gap-2">
                  <span className="truncate">{file.name}</span>
                  <span className="shrink-0 text-muted">
                    {Math.max(1, Math.ceil(file.size / 1024))} KB
                  </span>
                </li>
              ))}
            </ul>
          ) : null}
          {uploadError ? (
            <div
              className="whitespace-pre-wrap rounded-md border border-danger/20 bg-danger-subtle px-3 py-2 text-sm text-danger"
              role="alert"
            >
              {uploadError}
            </div>
          ) : null}
        </div>
      </Modal>

      <ConfirmDialog
        open={Boolean(rerunTarget)}
        title={t("console.documents.rerunConfirm")}
        confirmLabel={t("console.documents.rerun")}
        loading={mutations.rerun.isPending}
        onCancel={() => setRerunTarget(null)}
        onConfirm={() => {
          if (!rerunTarget) return;
          mutations.rerun.mutate(rerunTarget.doc_id, {
            onSuccess: () => {
              toast.push(t("console.documents.rerunSuccess"), "success");
              setRerunTarget(null);
            },
            onError: (error) => toast.push(errorMessage(error), "error"),
          });
        }}
      />

      <ConfirmDialog
        open={Boolean(takedownTarget)}
        title={t("console.documents.takedownConfirm")}
        description={t("console.documents.takedownConfirmDesc")}
        confirmLabel={t("console.documents.takedown")}
        danger
        loading={mutations.takedown.isPending}
        onCancel={() => setTakedownTarget(null)}
        onConfirm={() => {
          if (!takedownTarget) return;
          mutations.takedown.mutate(takedownTarget.doc_id, {
            onSuccess: () => {
              toast.push(t("console.documents.takedownSuccess"), "success");
              setTakedownTarget(null);
            },
            onError: (error) => toast.push(errorMessage(error), "error"),
          });
        }}
      />
    </div>
  );
}
