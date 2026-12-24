import { lazy, Suspense, type ReactNode } from "react";
import { Link, Navigate, Route, Routes } from "react-router-dom";
import { useTranslation } from "react-i18next";

import { ErrorState, Spinner } from "../design-system/Surface";
import { PortalWorkspace } from "../features/portal/PortalWorkspace";

const ConsoleLayout = lazy(() =>
  import("./console/ConsoleLayout").then((module) => ({ default: module.ConsoleLayout })),
);
const OverviewPage = lazy(() =>
  import("./console/pages/OverviewPage").then((module) => ({
    default: module.OverviewPage,
  })),
);
const SourcesPage = lazy(() =>
  import("./console/pages/SourcesPage").then((module) => ({
    default: module.SourcesPage,
  })),
);
const DocumentsPage = lazy(() =>
  import("./console/pages/DocumentsPage").then((module) => ({
    default: module.DocumentsPage,
  })),
);
const FeedbackPage = lazy(() =>
  import("./console/pages/FeedbackPage").then((module) => ({
    default: module.FeedbackPage,
  })),
);
const UsagePage = lazy(() =>
  import("./console/pages/UsagePage").then((module) => ({
    default: module.UsagePage,
  })),
);
const MonitorPage = lazy(() =>
  import("./console/pages/MonitorPage").then((module) => ({
    default: module.MonitorPage,
  })),
);

function LoadingScreen() {
  return (
    <div className="flex min-h-screen items-center justify-center">
      <Spinner className="text-primary" />
    </div>
  );
}

function NotFoundPage() {
  const { t } = useTranslation();
  return (
    <div className="mx-auto flex min-h-screen max-w-lg flex-col justify-center px-4">
      <ErrorState title={t("common.notFound")} description={t("common.back")} />
      <div className="mt-4 text-center">
        <Link to="/portal" className="text-sm text-primary hover:underline">
          {t("common.portal")} →
        </Link>
      </div>
    </div>
  );
}

function Lazy({ children }: { children: ReactNode }) {
  return <Suspense fallback={<LoadingScreen />}>{children}</Suspense>;
}

export function AppRouter() {
  return (
    <Routes>
      <Route path="/" element={<PortalWorkspace />} />
      <Route path="/portal" element={<PortalWorkspace />} />
      <Route path="/portal/*" element={<PortalWorkspace />} />
      <Route
        path="/console"
        element={
          <Lazy>
            <ConsoleLayout />
          </Lazy>
        }
      >
        <Route
          index
          element={
            <Lazy>
              <OverviewPage />
            </Lazy>
          }
        />
        <Route
          path="sources"
          element={
            <Lazy>
              <SourcesPage />
            </Lazy>
          }
        />
        <Route
          path="documents"
          element={
            <Lazy>
              <DocumentsPage />
            </Lazy>
          }
        />
        <Route
          path="feedback"
          element={
            <Lazy>
              <FeedbackPage />
            </Lazy>
          }
        />
        <Route
          path="usage"
          element={
            <Lazy>
              <UsagePage />
            </Lazy>
          }
        />
        <Route
          path="monitor"
          element={
            <Lazy>
              <MonitorPage />
            </Lazy>
          }
        />
        <Route path="*" element={<Navigate to="/console" replace />} />
      </Route>
      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  );
}
