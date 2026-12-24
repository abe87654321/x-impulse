import { useState } from "react";
import { useTranslation } from "react-i18next";
import {
  AlertTriangle,
  Check,
  Copy,
  ShieldAlert,
  Star,
  ThumbsDown,
  ThumbsUp,
} from "lucide-react";

import type { Citation } from "../../lib/api/types";
import { cn } from "../../lib/cn";
import { Card, StatusPill } from "../../design-system/Surface";
import { Button } from "../../design-system/Button";
import { CitationList } from "./CitationList";

export interface PortalTurn {
  id: string;
  question: string;
  answerText: string;
  refused: boolean;
  refusalReason: string | null;
  citations: Citation[];
  answerId: string | null;
  queryId: string | null;
  streaming: boolean;
  error: string | null;
  feedback: 1 | -1 | null;
}

interface ChatTurnCardProps {
  turn: PortalTurn;
  isFavorite: boolean;
  onFeedback: (turn: PortalTurn, rating: 1 | -1) => void;
  onFavorite: (turn: PortalTurn) => void;
}

export function ChatTurnCard({
  turn,
  isFavorite,
  onFeedback,
  onFavorite,
}: ChatTurnCardProps) {
  const { t } = useTranslation();
  const [copied, setCopied] = useState(false);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(turn.answerText);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
    }
  };

  return (
    <article className="space-y-3">
      <div className="flex justify-end">
        <div className="max-w-[85%] rounded-lg rounded-br-sm bg-primary-subtle px-3.5 py-2.5 text-sm text-ink">
          <span className="answer-text">{turn.question}</span>
        </div>
      </div>

      <Card className="px-4 py-3.5">
        {turn.error ? (
          <div className="flex items-start gap-2 rounded-md border border-danger/20 bg-danger-subtle px-3 py-2.5 text-sm text-danger">
            <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
            <span>{turn.error}</span>
          </div>
        ) : (
          <>
            {turn.refused ? (
              <div className="mb-2 flex flex-wrap items-center gap-2">
                <StatusPill tone="warning">
                  <ShieldAlert className="mr-1 size-3.5" aria-hidden />
                  {t("portal.refused")}
                </StatusPill>
                {turn.refusalReason ? (
                  <span className="text-xs text-muted">
                    {t("portal.refusalReason")}: {turn.refusalReason}
                  </span>
                ) : null}
              </div>
            ) : null}

            {turn.answerText ? (
              <div className="answer-text text-sm text-ink">{turn.answerText}</div>
            ) : turn.streaming ? (
              <div className="flex items-center gap-2 text-sm text-muted">
                <span className="flex gap-1" aria-hidden>
                  <span className="size-1.5 animate-pulse rounded-full bg-primary" />
                  <span className="size-1.5 animate-pulse rounded-full bg-primary [animation-delay:150ms]" />
                  <span className="size-1.5 animate-pulse rounded-full bg-primary [animation-delay:300ms]" />
                </span>
                {t("portal.thinking")}
              </div>
            ) : (
              <div className="text-sm text-muted">{t("portal.emptyAnswer")}</div>
            )}

            {turn.streaming && turn.answerText ? (
              <span
                className="ml-0.5 inline-block h-4 w-1.5 animate-pulse bg-primary align-text-bottom"
                aria-hidden
              />
            ) : null}

            <CitationList citations={turn.citations} />

            {!turn.streaming && turn.answerText ? (
              <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-border pt-2.5">
                {turn.answerId ? (
                  <>
                    <Button
                      variant="ghost"
                      size="sm"
                      aria-label={t("portal.helpful")}
                      onClick={() => onFeedback(turn, 1)}
                      disabled={turn.feedback !== null}
                      className={cn(turn.feedback === 1 && "text-success")}
                    >
                      <ThumbsUp className="size-3.5" aria-hidden />
                      {t("portal.helpful")}
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      aria-label={t("portal.unhelpful")}
                      onClick={() => onFeedback(turn, -1)}
                      disabled={turn.feedback !== null}
                      className={cn(turn.feedback === -1 && "text-danger")}
                    >
                      <ThumbsDown className="size-3.5" aria-hidden />
                      {t("portal.unhelpful")}
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => onFavorite(turn)}
                      aria-label={isFavorite ? t("portal.unfavorite") : t("portal.favorite")}
                    >
                      <Star
                        className={cn(
                          "size-3.5",
                          isFavorite && "fill-warning text-warning",
                        )}
                        aria-hidden
                      />
                      {isFavorite ? t("portal.unfavorite") : t("portal.favorite")}
                    </Button>
                  </>
                ) : null}
                <Button variant="ghost" size="sm" onClick={copy}>
                  {copied ? (
                    <Check className="size-3.5 text-success" aria-hidden />
                  ) : (
                    <Copy className="size-3.5" aria-hidden />
                  )}
                  {copied ? t("portal.copySuccess") : t("portal.shareLink")}
                </Button>
              </div>
            ) : null}
          </>
        )}
      </Card>
    </article>
  );
}
