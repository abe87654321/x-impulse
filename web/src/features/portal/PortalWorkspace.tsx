import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { useQueryClient } from "@tanstack/react-query";
import {
  Download,
  History,
  MessageSquarePlus,
  PanelRight,
  Send,
  Star,
  StopCircle,
  Trash2,
  UserRound,
} from "lucide-react";

import { Button } from "../../design-system/Button";
import {
  Drawer,
  Modal,
} from "../../design-system/Overlay";
import {
  BrandMark,
  LocaleSwitcher,
} from "../../design-system/Brand";
import {
  Card,
  EmptyState,
  ErrorState,
  Skeleton,
  Spinner,
  StatusPill,
} from "../../design-system/Surface";
import { useToast } from "../../design-system/Toast";
import {
  useAddFavorite,
  useAnswerDetail,
  useFavorites,
  useHistory,
  useMe,
  useRemoveFavorite,
  useSubmitFeedback,
} from "../../lib/api/hooks";
import { errorMessage } from "../../lib/api/client";
import { streamAsk } from "../../lib/api/stream";
import type { Citation, HistoryItem, FavoriteRecord } from "../../lib/api/types";
import { currentLocale } from "../../lib/i18n";
import { cn } from "../../lib/cn";
import { formatDateTime, shortId } from "../../lib/format";
import { ChatTurnCard, type PortalTurn } from "./ChatTurnCard";

const SUGGESTIONS = [
  "报销时限是多久？",
  "员工每年有几天年假？",
  "差旅住宿标准是什么？",
];

function mergeCitations(existing: Citation[], incoming: Citation[]): Citation[] {
  const map = new Map<string, Citation>();
  for (const item of [...existing, ...incoming]) {
    const key = `${item.sentence_index}-${item.chunk_id ?? ""}-${item.doc_id ?? ""}`;
    map.set(key, item);
  }
  return [...map.values()].sort((a, b) => a.sentence_index - b.sentence_index);
}

function newTurn(question: string): PortalTurn {
  return {
    id: `turn_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
    question,
    answerText: "",
    refused: false,
    refusalReason: null,
    citations: [],
    answerId: null,
    queryId: null,
    streaming: true,
    error: null,
    feedback: null,
  };
}

export function PortalWorkspace() {
  const { t } = useTranslation();
  const locale = currentLocale();
  const toast = useToast();
  const queryClient = useQueryClient();
  const {
    data: me,
    isLoading: meLoading,
    isError: meError,
    error: meErrorObj,
    refetch: refetchMe,
  } = useMe();
  const historyQuery = useHistory(50);
  const favoritesQuery = useFavorites();
  const addFavorite = useAddFavorite();
  const removeFavorite = useRemoveFavorite();
  const submitFeedback = useSubmitFeedback();

  const [turns, setTurns] = useState<PortalTurn[]>([]);
  const [question, setQuestion] = useState("");
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [streaming, setStreaming] = useState(false);
  const [sideOpen, setSideOpen] = useState(false);
  const [sideTab, setSideTab] = useState<"history" | "favorites">("history");
  const [answerDetailId, setAnswerDetailId] = useState<string | null>(null);
  const answerDetail = useAnswerDetail(answerDetailId);
  const askedRef = useRef<string[]>([]);
  const abortRef = useRef<AbortController | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);

  const favorites = useMemo(() => favoritesQuery.data ?? [], [favoritesQuery.data]);
  const favoriteIds = useMemo(
    () => new Set(favorites.map((item) => item.answer_id)),
    [favorites],
  );

  useEffect(() => {
    return () => abortRef.current?.abort();
  }, []);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
    }
  }, [turns]);

  const updateTurn = (id: string, updater: (turn: PortalTurn) => PortalTurn) => {
    setTurns((current) =>
      current.map((item) => (item.id === id ? updater(item) : item)),
    );
  };

  const startNewChat = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setStreaming(false);
    setTurns([]);
    setSessionId(null);
    askedRef.current = [];
  };

  const handleAsk = async (event?: FormEvent) => {
    event?.preventDefault();
    const text = question.trim();
    if (!text || streaming || !me) return;
    const turn = newTurn(text);
    setTurns((current) => [...current, turn]);
    setQuestion("");
    setStreaming(true);
    askedRef.current = [...askedRef.current, text];
    const controller = new AbortController();
    abortRef.current = controller;

    try {
      await streamAsk(
        {
          tenant_id: me.tenant_id,
          question: text,
          session_id: sessionId ?? undefined,
          history: askedRef.current.slice(0, -1).slice(-10),
          lang: locale.startsWith("en") ? "en" : "zh",
        },
        {
          onSentence: (evt) => {
            updateTurn(turn.id, (item) => ({
              ...item,
              answerText: item.answerText + evt.text,
              citations: mergeCitations(item.citations, evt.citations ?? []),
            }));
          },
          onRefusal: (evt) => {
            updateTurn(turn.id, (item) => ({
              ...item,
              refused: true,
              answerText: evt.text,
            }));
          },
          onDone: (evt) => {
            setSessionId(evt.session_id);
            updateTurn(turn.id, (item) => ({
              ...item,
              streaming: false,
              refused: evt.refused,
              answerId: evt.answer_id,
              queryId: evt.query_id,
              citations: evt.citations?.length
                ? mergeCitations(item.citations, evt.citations)
                : item.citations,
            }));
            void queryClient.invalidateQueries({ queryKey: ["history"] });
          },
          onError: (evt) => {
            updateTurn(turn.id, (item) => ({
              ...item,
              streaming: false,
              error: evt.error,
            }));
          },
        },
        controller.signal,
      );
      updateTurn(turn.id, (item) => ({ ...item, streaming: false }));
    } catch (error) {
      if (controller.signal.aborted) {
        updateTurn(turn.id, (item) => ({ ...item, streaming: false }));
      } else {
        updateTurn(turn.id, (item) => ({
          ...item,
          streaming: false,
          error: errorMessage(error),
        }));
      }
    } finally {
      abortRef.current = null;
      setStreaming(false);
    }
  };

  const handleStop = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setStreaming(false);
    setTurns((current) =>
      current.map((item) => (item.streaming ? { ...item, streaming: false } : item)),
    );
  };

  const handleFeedback = (turn: PortalTurn, rating: 1 | -1) => {
    if (!turn.answerId || !me) return;
    submitFeedback.mutate(
      { tenant_id: me.tenant_id, answer_id: turn.answerId, rating },
      {
        onSuccess: () => {
          updateTurn(turn.id, (item) => ({ ...item, feedback: rating }));
          toast.push(t("portal.feedbackThanks"), "success");
        },
        onError: (error) => toast.push(errorMessage(error), "error"),
      },
    );
  };

  const handleFavorite = (turn: PortalTurn) => {
    if (!turn.answerId || !me) return;
    if (favoriteIds.has(turn.answerId)) {
      removeFavorite.mutate(turn.answerId, {
        onSuccess: () => toast.push(t("portal.unfavorite"), "info"),
        onError: (error) => toast.push(errorMessage(error), "error"),
      });
    } else {
      addFavorite.mutate(
        { tenant_id: me.tenant_id, answer_id: turn.answerId },
        {
          onSuccess: () => toast.push(t("portal.favorite"), "success"),
          onError: (error) => toast.push(errorMessage(error), "error"),
        },
      );
    }
  };

  if (meLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Spinner className="text-primary" />
      </div>
    );
  }

  if (meError || !me) {
    return (
      <div className="mx-auto flex min-h-screen max-w-xl flex-col justify-center px-4">
        <ErrorState
          title={
            errorMessage(meErrorObj).includes("身份")
              ? t("common.unauthorized")
              : t("common.errorTitle")
          }
          description={
            errorMessage(meErrorObj).includes("身份")
              ? t("common.unauthorizedDescription")
              : errorMessage(meErrorObj)
          }
          onRetry={() => void refetchMe()}
          retryLabel={t("common.retry")}
        />
      </div>
    );
  }

  const sidePanel = (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex border-b border-border px-3 pt-2" role="tablist">
        {(
          [
            ["history", t("portal.history"), <History key="h" className="size-3.5" />],
            ["favorites", t("portal.favorites"), <Star key="f" className="size-3.5" />],
          ] as const
        ).map(([key, label, icon]) => (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={sideTab === key}
            onClick={() => setSideTab(key)}
            className={cn(
              "flex items-center gap-1.5 border-b-2 px-2.5 pb-2 text-xs font-medium transition-colors",
              sideTab === key
                ? "border-primary text-primary"
                : "border-transparent text-muted hover:text-ink",
            )}
          >
            {icon}
            {label}
          </button>
        ))}
      </div>
      <div className="flex-1 overflow-y-auto p-3">
        {sideTab === "history" ? (
          historyQuery.isLoading ? (
            <div className="space-y-2">
              <Skeleton className="h-20 w-full" />
              <Skeleton className="h-20 w-full" />
            </div>
          ) : historyQuery.isError ? (
            <ErrorState
              title={t("common.errorTitle")}
              description={errorMessage(historyQuery.error)}
              onRetry={() => void historyQuery.refetch()}
              retryLabel={t("common.retry")}
            />
          ) : !historyQuery.data?.length ? (
            <EmptyState title={t("portal.emptyHistory")} />
          ) : (
            <div className="space-y-2">
              {historyQuery.data.map((item) => (
                <HistoryCard
                  key={item.query_id}
                  item={item}
                  locale={locale}
                  onOpenAnswer={(answerId) => setAnswerDetailId(answerId)}
                />
              ))}
            </div>
          )
        ) : favoritesQuery.isLoading ? (
          <div className="space-y-2">
            <Skeleton className="h-20 w-full" />
            <Skeleton className="h-20 w-full" />
          </div>
        ) : favoritesQuery.isError ? (
          <ErrorState
            title={t("common.errorTitle")}
            description={errorMessage(favoritesQuery.error)}
            onRetry={() => void favoritesQuery.refetch()}
            retryLabel={t("common.retry")}
          />
        ) : !favorites.length ? (
          <EmptyState title={t("portal.emptyFavorites")} />
        ) : (
          <div className="space-y-2">
            {favorites.map((item) => (
              <FavoriteCard
                key={item.answer_id}
                item={item}
                locale={locale}
                onRemove={() => removeFavorite.mutate(item.answer_id)}
                onOpen={() => setAnswerDetailId(item.answer_id)}
              />
            ))}
          </div>
        )}
      </div>
    </div>
  );

  return (
    <div className="flex h-screen min-h-0 flex-col bg-bg">
      <header className="flex h-14 shrink-0 items-center justify-between gap-3 border-b border-border bg-surface px-4">
        <div className="flex min-w-0 items-center gap-3">
          <BrandMark subtitle={t("portal.title")} />
          <button
            type="button"
            onClick={() => setSideOpen(true)}
            className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-1.5 text-xs text-muted hover:bg-surface-muted lg:hidden"
          >
            <PanelRight className="size-3.5" aria-hidden />
            {sideTab === "history" ? t("portal.history") : t("portal.favorites")}
          </button>
        </div>
        <div className="flex items-center gap-2">
          <LocaleSwitcher className="hidden sm:inline-flex" />
          <StatusPill tone="primary" className="hidden md:inline-flex">
            <UserRound className="mr-1 size-3" aria-hidden />
            {me.principal_id}
          </StatusPill>
          <StatusPill className="hidden xl:inline-flex">{me.tenant_id}</StatusPill>
        </div>
      </header>

      <div className="mx-auto flex min-h-0 w-full max-w-[1440px] flex-1">
        <main className="flex min-h-0 min-w-0 flex-1 flex-col">
          <div ref={scrollRef} className="flex-1 overflow-y-auto px-4 py-6">
            <div className="mx-auto w-full max-w-[820px] space-y-6">
              {turns.length === 0 ? (
                <div className="pt-10 text-center sm:pt-20">
                  <div className="mx-auto mb-4 flex size-12 items-center justify-center rounded-xl bg-primary-subtle text-primary">
                    <MessageSquarePlus className="size-6" aria-hidden />
                  </div>
                  <h1 className="text-2xl font-semibold tracking-tight text-ink">
                    {t("portal.title")}
                  </h1>
                  <p className="mx-auto mt-2 max-w-md text-sm text-muted">
                    {t("portal.subtitle")}
                  </p>
                  <div className="mt-6 flex flex-wrap justify-center gap-2">
                    {SUGGESTIONS.map((suggestion) => (
                      <button
                        key={suggestion}
                        type="button"
                        onClick={() => setQuestion(suggestion)}
                        className="rounded-full border border-border bg-surface px-3 py-1.5 text-xs text-muted shadow-card transition-colors hover:border-primary/40 hover:text-primary"
                      >
                        {suggestion}
                      </button>
                    ))}
                  </div>
                </div>
              ) : (
                turns.map((turn) => (
                  <ChatTurnCard
                    key={turn.id}
                    turn={turn}
                    isFavorite={Boolean(turn.answerId && favoriteIds.has(turn.answerId))}
                    onFeedback={handleFeedback}
                    onFavorite={handleFavorite}
                  />
                ))
              )}
            </div>
          </div>

          <div className="shrink-0 border-t border-border bg-surface px-4 py-3">
            <form
              onSubmit={(event) => void handleAsk(event)}
              className="mx-auto flex w-full max-w-[820px] flex-col gap-2"
            >
              {sessionId ? (
                <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
                  <span>
                    {t("portal.session")}: {shortId(sessionId, 16)}
                  </span>
                  <a
                    className="inline-flex items-center gap-1 text-primary hover:underline"
                    href={`/v1/sessions/${encodeURIComponent(sessionId)}/export?format=markdown`}
                    target="_blank"
                    rel="noreferrer"
                  >
                    <Download className="size-3" aria-hidden />
                    {t("portal.exportMarkdown")}
                  </a>
                  <a
                    className="inline-flex items-center gap-1 text-primary hover:underline"
                    href={`/v1/sessions/${encodeURIComponent(sessionId)}/export?format=html`}
                    target="_blank"
                    rel="noreferrer"
                  >
                    <Download className="size-3" aria-hidden />
                    {t("portal.exportHtml")}
                  </a>
                </div>
              ) : null}
              <div className="flex items-end gap-2 rounded-lg border border-border bg-surface p-2 shadow-card focus-within:border-primary">
                <textarea
                  aria-label={t("portal.askPlaceholder")}
                  value={question}
                  onChange={(event) => setQuestion(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" && !event.shiftKey) {
                      event.preventDefault();
                      void handleAsk();
                    }
                  }}
                  rows={2}
                  placeholder={t("portal.askPlaceholder")}
                  className="max-h-40 min-h-11 flex-1 resize-none border-0 bg-transparent px-1.5 py-1 text-sm text-ink placeholder:text-muted/70 focus:outline-none"
                />
                {streaming ? (
                  <Button variant="secondary" onClick={handleStop}>
                    <StopCircle className="size-4" aria-hidden />
                    {t("portal.stop")}
                  </Button>
                ) : (
                  <Button type="submit" disabled={!question.trim()}>
                    <Send className="size-4" aria-hidden />
                    {t("portal.send")}
                  </Button>
                )}
              </div>
              <div className="flex items-center justify-between text-[11px] text-muted">
                <span>
                  {t("portal.answer")} · {me.principal_id} @ {me.tenant_id}
                </span>
                <button
                  type="button"
                  onClick={startNewChat}
                  className="inline-flex items-center gap-1 text-muted hover:text-primary"
                >
                  <MessageSquarePlus className="size-3" aria-hidden />
                  {t("portal.newChat")}
                </button>
              </div>
            </form>
          </div>
        </main>

        <aside className="hidden w-80 shrink-0 border-l border-border bg-surface lg:block">
          {sidePanel}
        </aside>
      </div>

      <Drawer
        open={sideOpen}
        title={t("portal.history")}
        onClose={() => setSideOpen(false)}
        width="max-w-sm"
      >
        <div className="-mx-5 -my-4 h-[calc(100vh-4rem)]">{sidePanel}</div>
      </Drawer>

      <Modal
        open={Boolean(answerDetailId)}
        title={t("portal.openAnswer")}
        onClose={() => setAnswerDetailId(null)}
        size="lg"
      >
        {answerDetail.isLoading ? (
          <div className="space-y-2">
            <Skeleton className="h-5 w-1/2" />
            <Skeleton className="h-24 w-full" />
          </div>
        ) : answerDetail.isError ? (
          <ErrorState
            title={t("common.errorTitle")}
            description={errorMessage(answerDetail.error)}
          />
        ) : answerDetail.data ? (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
              <StatusPill tone={answerDetail.data.answer.refused ? "warning" : "success"}>
                {answerDetail.data.answer.refused
                  ? t("portal.refused")
                  : t("portal.answer")}
              </StatusPill>
              <span>
                {formatDateTime(answerDetail.data.answer.created_at, locale)}
              </span>
              <span>
                {answerDetail.data.answer.model_name} / {answerDetail.data.answer.model_version}
              </span>
              <span>{answerDetail.data.answer.latency_ms} ms</span>
            </div>
            <div className="answer-text rounded-md border border-border bg-surface-muted/40 p-3 text-sm">
              {answerDetail.data.answer.text}
            </div>
            {answerDetail.data.answer.refusal_reason ? (
              <div className="text-xs text-muted">
                {t("portal.refusalReason")}: {answerDetail.data.answer.refusal_reason}
              </div>
            ) : null}
            {answerDetail.data.citations.length ? (
              <div className="space-y-1.5">
                <div className="text-xs font-medium text-muted">{t("portal.citations")}</div>
                {answerDetail.data.citations.map((citation, index) => (
                  <div
                    key={`${citation.chunk_id ?? "c"}-${index}`}
                    className="rounded-md border border-border px-2.5 py-2 text-xs"
                  >
                    <div className="font-medium text-ink">
                      {citation.doc_id ?? t("portal.sourceDoc")}
                      {citation.section_path ? ` · ${citation.section_path}` : ""}
                    </div>
                    <div className="mt-1 text-muted">
                      {citation.page_no !== null ? `${t("portal.page")} ${citation.page_no}` : ""}
                      {citation.char_start !== null && citation.char_end !== null
                        ? ` · ${citation.char_start}–${citation.char_end}`
                        : ""}
                      {citation.chunk_id ? ` · ${shortId(citation.chunk_id, 10)}` : ""}
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="text-xs text-muted">{t("portal.noCitations")}</div>
            )}
          </div>
        ) : null}
      </Modal>
    </div>
  );
}

function HistoryCard({
  item,
  locale,
  onOpenAnswer,
}: {
  item: HistoryItem;
  locale: string;
  onOpenAnswer: (answerId: string) => void;
}) {
  const { t } = useTranslation();
  return (
    <Card className="p-3">
      <div className="text-xs font-medium text-ink">
        {item.raw_text ?? t("common.noQuestionRetained")}
      </div>
      <div className="mt-1 line-clamp-3 text-xs text-muted">
        {item.answer_text ?? t("portal.emptyAnswer")}
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px] text-muted">
        <span>{formatDateTime(item.created_at, locale)}</span>
        {item.refused ? <StatusPill tone="warning">{t("portal.refused")}</StatusPill> : null}
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
        {item.answer_id ? (
          <button
            type="button"
            onClick={() => onOpenAnswer(item.answer_id!)}
            className="text-primary hover:underline"
          >
            {t("portal.openAnswer")}
          </button>
        ) : null}
        {item.session_id ? (
          <>
            <a
              className="inline-flex items-center gap-1 text-muted hover:text-primary"
              href={`/v1/sessions/${encodeURIComponent(item.session_id)}/export?format=markdown`}
              target="_blank"
              rel="noreferrer"
            >
              <Download className="size-3" aria-hidden />
              MD
            </a>
            <a
              className="inline-flex items-center gap-1 text-muted hover:text-primary"
              href={`/v1/sessions/${encodeURIComponent(item.session_id)}/export?format=html`}
              target="_blank"
              rel="noreferrer"
            >
              <Download className="size-3" aria-hidden />
              HTML
            </a>
          </>
        ) : null}
      </div>
    </Card>
  );
}

function FavoriteCard({
  item,
  locale,
  onRemove,
  onOpen,
}: {
  item: FavoriteRecord;
  locale: string;
  onRemove: () => void;
  onOpen: () => void;
}) {
  const { t } = useTranslation();
  return (
    <Card className="p-3">
      <div className="line-clamp-3 text-xs text-ink">
        {item.answer_text ?? t("portal.emptyAnswer")}
      </div>
      <div className="mt-2 flex items-center justify-between gap-2 text-[11px] text-muted">
        <span>{formatDateTime(item.created_at, locale)}</span>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onOpen}
            className="text-primary hover:underline"
          >
            {t("common.details")}
          </button>
          <button
            type="button"
            onClick={onRemove}
            aria-label={t("portal.unfavorite")}
            className="inline-flex items-center gap-1 text-muted hover:text-danger"
          >
            <Trash2 className="size-3" aria-hidden />
          </button>
        </div>
      </div>
    </Card>
  );
}

export {};
