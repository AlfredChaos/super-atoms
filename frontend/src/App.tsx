import { lazy, useState } from "react";
import { QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Route, Routes } from "react-router-dom";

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
const ConsolePage = lazy(() => import("@/pages/ConsolePage"));
const EvalPage = lazy(() => import("@/pages/EvalPage"));
const ConnectorsPage = lazy(() => import("@/pages/ConnectorsPage"));
const NotFoundPage = lazy(() => import("@/pages/NotFoundPage"));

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
                  <Route path="projects/:id/issues" element={<ProjectIssuesPage />} />
                  <Route path="projects/:id" element={<WorkspacePage />} />
                  <Route path="schedules" element={<SchedulesPage />} />
                  <Route path="agents" element={<AgentsPage />} />
                  <Route path="skills" element={<SkillsPage />} />
                  <Route path="console" element={<ConsolePage />} />
                  <Route path="eval" element={<EvalPage />} />
                  <Route path="connectors" element={<ConnectorsPage />} />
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
