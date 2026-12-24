import { useTranslation } from "react-i18next";
import { BookOpenCheck } from "lucide-react";

import { changeLocale, currentLocale } from "../lib/i18n";
import { cn } from "../lib/cn";

export function LocaleSwitcher({ className }: { className?: string }) {
  const { t, i18n } = useTranslation();
  const locale = i18n.language === "en-US" ? "en-US" : "zh-CN";
  return (
    <label className={cn("inline-flex items-center gap-1.5 text-xs text-muted", className)}>
      <span className="sr-only sm:not-sr-only">{t("common.language")}</span>
      <select
        aria-label={t("common.language")}
        value={locale}
        onChange={(event) => changeLocale(event.target.value)}
        className="h-8 rounded-md border border-border bg-surface px-2 text-xs text-ink focus:border-primary focus:outline-none"
      >
        <option value="zh-CN">中文</option>
        <option value="en-US">English</option>
      </select>
    </label>
  );
}

export function BrandMark({
  compact = false,
  subtitle,
}: {
  compact?: boolean;
  subtitle?: string;
}) {
  const { t } = useTranslation();
  return (
    <div className="flex items-center gap-2.5">
      <div className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-primary text-white shadow-card">
        <BookOpenCheck className="size-5" aria-hidden />
      </div>
      {!compact ? (
        <div className="min-w-0">
          <div className="truncate text-sm font-semibold text-ink">{t("common.appName")}</div>
          {subtitle ? <div className="truncate text-xs text-muted">{subtitle}</div> : null}
        </div>
      ) : null}
    </div>
  );
}

export { currentLocale };
