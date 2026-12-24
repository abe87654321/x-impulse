import { useTranslation } from "react-i18next";
import { FileText } from "lucide-react";

import type { Citation } from "../../lib/api/types";
import { shortId } from "../../lib/format";

export function CitationList({ citations }: { citations: Citation[] }) {
  const { t } = useTranslation();
  if (!citations.length) return null;
  return (
    <div className="mt-3 space-y-1.5">
      <div className="text-xs font-medium text-muted">{t("portal.citations")}</div>
      <div className="grid gap-1.5 sm:grid-cols-2">
        {citations.map((citation, index) => (
          <div
            key={`${citation.chunk_id ?? "c"}-${citation.sentence_index}-${index}`}
            className="rounded-md border border-border bg-surface-muted/50 px-2.5 py-2 text-xs"
          >
            <div className="flex items-center gap-1.5 font-medium text-ink">
              <FileText className="size-3.5 shrink-0 text-primary" aria-hidden />
              <span className="truncate">
                {citation.doc_id ? shortId(citation.doc_id, 14) : t("portal.sourceDoc")}
              </span>
              {citation.section_path ? (
                <span className="truncate text-muted">· {citation.section_path}</span>
              ) : null}
            </div>
            <div className="mt-1 flex flex-wrap gap-x-2 gap-y-0.5 text-muted">
              {citation.page_no !== null ? (
                <span>
                  {t("portal.page")} {citation.page_no}
                </span>
              ) : null}
              {citation.clause_no ? (
                <span>
                  {t("portal.clause")} {citation.clause_no}
                </span>
              ) : null}
              {citation.char_start !== null && citation.char_end !== null ? (
                <span>
                  {t("portal.charRange")} {citation.char_start}–{citation.char_end}
                </span>
              ) : null}
              {citation.chunk_id ? (
                <span>
                  {t("portal.chunk")} {shortId(citation.chunk_id, 8)}
                </span>
              ) : null}
              {citation.chunk_version ? <span>v{citation.chunk_version}</span> : null}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
