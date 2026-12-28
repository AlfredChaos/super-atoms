import { lazy, useState } from "react";
import { QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes, useParams } from "react-router-dom";

import { AppShell } from "@/components/AppShell";
import { BootstrapGate } from "@/components/BootstrapGate";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { TooltipProvider } from "@/components/ui/tooltip";
import { createQueryClient } from "@/lib/query-client";
import ProviderErrorPage from "@/pages/ProviderErrorPage";

// Route-level code splitting: every page is its own chunk. The workspace route
// further lazy-loads its tabs (canvas, files/CodeMirror, SSE badge).
const HomePage = lazy(() => import("@/pages/HomePage"));
const ProjectsPage = lazy(() => import("@/pages/ProjectsPage"));
const ProjectIssuesPage = lazy(() => import("@/pages/ProjectIssuesPage"));
const WorkspacePage = lazy(() => import("@/pages/WorkspacePage"));
const SchedulesPage = lazy(() => import("@/pages/SchedulesPage"));
const AgentsPage = lazy(() => import("@/pages/AgentsPage"));
const SkillsPage = lazy(() => import("@/pages/SkillsPage"));
const SettingsPage = lazy(() => import("@/pages/SettingsPage"));
const NotFoundPage = lazy(() => import("@/pages/NotFoundPage"));

/** Old `/projects/:id/issues` bookmarks now live on the merged project detail page. */
function ProjectIssuesRedirect() {
  const { id } = useParams<{ id: string }>();
  return <Navigate to={`/projects/${encodeURIComponent(id ?? "")}`} replace />;
}

export default function App() {
  const [queryClient] = useState(createQueryClient);

  return (
    <QueryClientProvider client={queryClient}>
      <TooltipProvider>
        <BootstrapGate>
          <ErrorBoundary>
            <BrowserRouter>
              <Routes>
                <Route element={<AppShell />}>
                  <Route index element={<HomePage />} />
                  <Route path="projects" element={<ProjectsPage />} />
                  <Route path="projects/:id" element={<ProjectIssuesPage />} />
                  <Route path="projects/:id/workspace" element={<WorkspacePage />} />
                  <Route path="projects/:id/issues" element={<ProjectIssuesRedirect />} />
                  <Route path="schedules" element={<SchedulesPage />} />
                  <Route path="agents" element={<AgentsPage />} />
                  <Route path="skills" element={<SkillsPage />} />
                  <Route path="settings" element={<SettingsPage />} />
                  <Route path="settings/console" element={<SettingsPage section="console" />} />
                  <Route path="settings/eval" element={<SettingsPage section="eval" />} />
                  <Route path="settings/connectors" element={<SettingsPage section="connectors" />} />
                  <Route path="console" element={<Navigate to="/settings/console" replace />} />
                  <Route path="eval" element={<Navigate to="/settings/eval" replace />} />
                  <Route path="connectors" element={<Navigate to="/settings/connectors" replace />} />
                  <Route
                    path="provider-error"
                    element={<ProviderErrorPage error={undefined} />}
                  />
                  <Route path="*" element={<NotFoundPage />} />
                </Route>
              </Routes>
            </BrowserRouter>
          </ErrorBoundary>
        </BootstrapGate>
      </TooltipProvider>
    </QueryClientProvider>
  );
}
