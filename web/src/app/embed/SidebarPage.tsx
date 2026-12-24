import { useRef, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { MessageSquareText, Send, ShieldAlert, Sparkles } from "lucide-react";

import { Button } from "../../design-system/Button";
import { Card, ErrorState, Spinner, StatusPill } from "../../design-system/Surface";
import { useMe } from "../../lib/api/hooks";
import { errorMessage } from "../../lib/api/client";
import { streamAsk } from "../../lib/api/stream";
import type { Citation } from "../../lib/api/types";
import { shortId } from "../../lib/format";

interface SidebarTurn {
  id: string;
  question: string;
  text: string;
  citations: Citation[];
  refused: boolean;
  streaming: boolean;
  error: string | null;
}

export function SidebarPage() {
  const { t } = useTranslation();
  const { data: me, isLoading, isError, error, refetch } = useMe();
  const [question, setQuestion] = useState("");
  const [turns, setTurns] = useState<SidebarTurn[]>([]);
  const [busy, setBusy] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  const send = async (event?: FormEvent) => {
    event?.preventDefault();
    const text = question.trim();
    if (!text || busy || !me) return;
    const id = `sb_${Date.now()}`;
    const turn: SidebarTurn = {
      id,
      question: text,
      text: "",
      citations: [],
      refused: false,
      streaming: true,
      error: null,
    };
    setTurns((current) => [turn, ...current]);
    setQuestion("");
    setBusy(true);
    const controller = new AbortController();
    abortRef.current = controller;
    const update = (updater: (item: SidebarTurn) => SidebarTurn) => {
      setTurns((current) =>
        current.map((item) => (item.id === id ? updater(item) : item)),
      );
    };
    try {
      await streamAsk(
        {
          tenant_id: me.tenant_id,
          question: text,
        },
        {
          onSentence: (evt) => {
            update((item) => ({
              ...item,
              text: item.text + evt.text,
              citations: [...item.citations, ...(evt.citations ?? [])],
            }));
          },
          onRefusal: (evt) => update((item) => ({ ...item, refused: true, text: evt.text })),
          onDone: (evt) =>
            update((item) => ({
              ...item,
              streaming: false,
              refused: evt.refused,
              citations: evt.citations?.length ? evt.citations : item.citations,
            })),
          onError: (evt) =>
            update((item) => ({ ...item, streaming: false, error: evt.error })),
        },
        controller.signal,
      );
      update((item) => ({ ...item, streaming: false }));
    } catch (err) {
      if (!controller.signal.aborted) {
        update((item) => ({
          ...item,
          streaming: false,
          error: errorMessage(err),
        }));
      } else {
        update((item) => ({ ...item, streaming: false }));
      }
    } finally {
      setBusy(false);
      abortRef.current = null;
    }
  };

  if (isLoading) {
    return (
      <div className="flex h-screen items-center justify-center">
        <Spinner className="text-primary" />
      </div>
    );
  }

  if (isError || !me) {
    return (
      <div className="p-3">
        <ErrorState
          title={t("common.unauthorized")}
          description={errorMessage(error)}
          onRetry={() => void refetch()}
          retryLabel={t("common.retry")}
        />
      </div>
    );
  }

  return (
    <div className="flex h-screen flex-col bg-bg">
      <header className="flex items-center gap-2.5 border-b border-border bg-surface px-3 py-2.5">
        <div className="flex size-8 items-center justify-center rounded-lg bg-primary text-white">
          <Sparkles className="size-4" aria-hidden />
        </div>
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-semibold text-ink">{t("sidebar.title")}</div>
          <div className="truncate text-[11px] text-muted">{t("sidebar.subtitle")}</div>
        </div>
        <StatusPill className="text-[10px]">{me.principal_id}</StatusPill>
      </header>

      <div className="flex-1 space-y-3 overflow-y-auto p-3">
        {turns.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center gap-2 text-center text-muted">
            <MessageSquareText className="size-8 opacity-40" aria-hidden />
            <p className="text-xs">{t("sidebar.empty")}</p>
          </div>
        ) : (
          turns.map((turn) => (
            <div key={turn.id} className="space-y-2">
              <div className="ml-6 rounded-lg rounded-br-sm bg-primary-subtle px-3 py-2 text-xs text-ink">
                {turn.question}
              </div>
              <Card className="px-3 py-2.5">
                {turn.error ? (
                  <div className="text-xs text-danger">{turn.error}</div>
                ) : (
                  <>
                    {turn.refused ? (
                      <StatusPill tone="warning" className="mb-1.5">
                        <ShieldAlert className="mr-1 size-3" aria-hidden />
                        {t("sidebar.refused")}
                      </StatusPill>
                    ) : null}
                    {turn.text ? (
                      <div className="answer-text text-xs text-ink">{turn.text}</div>
                    ) : turn.streaming ? (
                      <div className="flex items-center gap-1.5 text-xs text-muted">
                        <Spinner className="size-3" />
                        {t("common.loading")}
                      </div>
                    ) : null}
                    {turn.citations.length ? (
                      <div className="mt-2 space-y-1 border-t border-border pt-2">
                        <div className="text-[10px] font-medium text-muted">
                          {t("sidebar.citations")}
                        </div>
                        {turn.citations.slice(0, 3).map((citation, index) => (
                          <div
                            key={`${citation.chunk_id ?? "c"}-${index}`}
                            className="text-[10px] text-muted"
                          >
                            {citation.doc_id ? shortId(citation.doc_id, 10) : "—"}
                            {citation.section_path ? ` · ${citation.section_path}` : ""}
                            {citation.page_no !== null ? ` · p.${citation.page_no}` : ""}
                          </div>
                        ))}
                      </div>
                    ) : null}
                  </>
                )}
              </Card>
            </div>
          ))
        )}
      </div>

      <form onSubmit={(event) => void send(event)} className="border-t border-border bg-surface p-3">
        <div className="flex items-end gap-2">
          <textarea
            aria-label={t("sidebar.placeholder")}
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                void send();
              }
            }}
            rows={2}
            placeholder={t("sidebar.placeholder")}
            className="min-h-10 flex-1 resize-none rounded-md border border-border px-2.5 py-1.5 text-xs focus:border-primary focus:outline-none"
          />
          <Button type="submit" size="sm" disabled={!question.trim() || busy}>
            <Send className="size-3.5" aria-hidden />
            {t("sidebar.ask")}
          </Button>
        </div>
      </form>
    </div>
  );
}
