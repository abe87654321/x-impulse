import { useState } from "react";
import { useTranslation } from "react-i18next";
import { NavLink, Outlet } from "react-router-dom";
import {
  Activity,
  BarChart3,
  Database,
  FileText,
  LayoutDashboard,
  Menu,
  MessageSquareWarning,
  MessageSquareText,
  ShieldCheck,
  UserRound,
  X,
} from "lucide-react";

import { BrandMark, LocaleSwitcher } from "../../design-system/Brand";
import { ErrorState, Spinner, StatusPill } from "../../design-system/Surface";
import { useMe } from "../../lib/api/hooks";
import { errorMessage } from "../../lib/api/client";
import { cn } from "../../lib/cn";

const READER_ROLES = new Set([
  "knowledge_admin",
  "system_admin",
  "security_auditor",
  "implementation_consultant",
]);

function navGroups(t: (key: string) => string) {
  return [
    {
      label: "",
      items: [
        { to: "/console", end: true, label: t("console.nav.overview"), icon: LayoutDashboard },
      ],
    },
    {
      label: t("console.nav.knowledge"),
      items: [
        { to: "/console/sources", label: t("console.nav.sources"), icon: Database },
        { to: "/console/documents", label: t("console.nav.documents"), icon: FileText },
      ],
    },
    {
      label: t("console.nav.quality"),
      items: [
        { to: "/console/feedback", label: t("console.nav.feedback"), icon: MessageSquareWarning },
      ],
    },
    {
      label: t("console.nav.operations"),
      items: [
        { to: "/console/usage", label: t("console.nav.usage"), icon: BarChart3 },
        { to: "/console/monitor", label: t("console.nav.monitor"), icon: Activity },
      ],
    },
  ];
}

export function ConsoleLayout() {
  const { t } = useTranslation();
  const { data: me, isLoading, isError, error, refetch } = useMe();
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  if (isLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Spinner className="text-primary" />
      </div>
    );
  }

  if (isError || !me) {
    return (
      <div className="mx-auto flex min-h-screen max-w-xl flex-col justify-center px-4">
        <ErrorState
          title={t("common.unauthorized")}
          description={errorMessage(error) || t("common.unauthorizedDescription")}
          onRetry={() => void refetch()}
          retryLabel={t("common.retry")}
        />
      </div>
    );
  }

  if (!me.roles.some((role) => READER_ROLES.has(role))) {
    return (
      <div className="mx-auto flex min-h-screen max-w-xl flex-col justify-center px-4">
        <ErrorState
          title={t("common.forbidden")}
          description={t("common.forbiddenDescription")}
        />
      </div>
    );
  }

  const groups = navGroups(t);

  const sidebar = (
    <div className="flex h-full flex-col">
      <div className="flex h-14 items-center border-b border-border px-4">
        <BrandMark subtitle={t("console.sidebarHint")} />
      </div>
      <nav className="flex-1 overflow-y-auto px-3 py-4" aria-label={t("common.console")}>
        <div className="space-y-5">
          {groups.map((group, index) => (
            <div key={group.label || index}>
              {group.label ? (
                <div className="mb-1.5 px-2 text-[11px] font-semibold tracking-wide text-muted uppercase">
                  {group.label}
                </div>
              ) : null}
              <div className="space-y-0.5">
                {group.items.map((item) => {
                  const Icon = item.icon;
                  return (
                    <NavLink
                      key={item.to}
                      to={item.to}
                      end={"end" in item ? item.end : false}
                      onClick={() => setMobileNavOpen(false)}
                      className={({ isActive }) =>
                        cn(
                          "flex items-center gap-2.5 rounded-md px-2.5 py-2 text-sm font-medium transition-colors",
                          isActive
                            ? "bg-primary-subtle text-primary"
                            : "text-muted hover:bg-surface-muted hover:text-ink",
                        )
                      }
                    >
                      <Icon className="size-4 shrink-0" aria-hidden />
                      {item.label}
                    </NavLink>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      </nav>
      <div className="border-t border-border p-3">
        <a
          href="/portal"
          className="flex items-center gap-2 rounded-md px-2.5 py-2 text-xs text-muted hover:bg-surface-muted hover:text-primary"
        >
          <MessageSquareText className="size-3.5" aria-hidden />
          {t("common.portal")}
        </a>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-bg">
      <aside className="hidden w-60 shrink-0 border-r border-border bg-surface lg:block">
        <div className="sticky top-0 h-screen">{sidebar}</div>
      </aside>

      {mobileNavOpen ? (
        <div
          className="fixed inset-0 z-50 bg-ink/40 lg:hidden"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setMobileNavOpen(false);
          }}
        >
          <aside className="h-full w-64 bg-surface shadow-pop">
            <div className="relative h-full">
              {sidebar}
              <button
                type="button"
                aria-label={t("common.closeMenu")}
                onClick={() => setMobileNavOpen(false)}
                className="absolute top-3.5 right-3 rounded-md p-1 text-muted hover:bg-surface-muted"
              >
                <X className="size-4" />
              </button>
            </div>
          </aside>
        </div>
      ) : null}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-3 border-b border-border bg-surface/95 px-4 backdrop-blur">
          <div className="flex min-w-0 items-center gap-2">
            <button
              type="button"
              aria-label={t("common.openMenu")}
              onClick={() => setMobileNavOpen(true)}
              className="rounded-md border border-border p-1.5 text-muted hover:bg-surface-muted lg:hidden"
            >
              <Menu className="size-4" />
            </button>
            <span className="truncate text-sm font-medium text-ink lg:hidden">
              {t("common.console")}
            </span>
            <StatusPill tone="primary" className="hidden sm:inline-flex">
              <ShieldCheck className="mr-1 size-3" aria-hidden />
              {me.roles.join(", ") || "—"}
            </StatusPill>
          </div>
          <div className="flex items-center gap-2">
            <LocaleSwitcher className="hidden sm:inline-flex" />
            <StatusPill className="hidden md:inline-flex">{me.tenant_id}</StatusPill>
            <StatusPill tone="info">
              <UserRound className="mr-1 size-3" aria-hidden />
              {me.principal_id}
            </StatusPill>
          </div>
        </header>
        <main className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-6 sm:px-6 lg:px-8">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
