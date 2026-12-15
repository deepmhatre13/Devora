import React, { lazy, Suspense, useEffect, useState } from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation, useNavigate, useParams } from "react-router-dom";
import { MotionConfig } from "motion/react";
import { AuthProvider, useAuth } from "./context/AuthContext.jsx";
import { LoadingState } from "./components/ui/StateViews.jsx";

const LandingPage = lazy(() => import("./pages/LandingPage.jsx"));
const LoginPage = lazy(() => import("./pages/LoginPage.jsx"));
const RegisterPage = lazy(() => import("./pages/RegisterPage.jsx"));
const AppShell = lazy(() => import("./components/layout/AppShell.jsx"));
const OverviewPage = lazy(() => import("./pages/OverviewPage.jsx"));
const NewProjectPage = lazy(() => import("./pages/NewProjectPage.jsx"));
const ProjectsPage = lazy(() => import("./pages/ProjectsPage.jsx"));
const RunsPage = lazy(() => import("./pages/RunsPage.jsx"));
const RunDetailPage = lazy(() => import("./pages/RunDetailPage.jsx"));
const GithubPage = lazy(() => import("./pages/GithubPage.jsx"));
const SettingsPage = lazy(() => import("./pages/SettingsPage.jsx"));

const OAUTH_ERROR_MESSAGES = {
  oauth_denied: "GitHub access was declined.",
  invalid_state: "The connection request expired or was already used — try again.",
  exchange_failed: "GitHub did not complete the connection.",
};

function ProjectRedirect() {
  const { runId } = useParams();
  return <Navigate to={`/app/runs/${runId}`} replace />;
}

function ProtectedRoute({ children }) {
  const { status } = useAuth();
  const location = useLocation();
  if (status === "loading") return <LoadingState label="Checking session..." />;
  if (status === "anonymous") {
    const next = encodeURIComponent(`${location.pathname}${location.search}`);
    return <Navigate to={`/login?next=${next}`} replace />;
  }
  return children;
}

function PublicOnlyRoute({ children }) {
  const { status } = useAuth();
  if (status === "loading") return <LoadingState label="Checking session..." />;
  if (status === "authenticated") return <Navigate to="/app" replace />;
  return children;
}

function AppRoutes() {
  const { status } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [oauthBanner, setOauthBanner] = useState(null);

  useEffect(() => {
    const params = new URLSearchParams(location.search);
    const gh = params.get("github");
    const ghErr = params.get("github_error");
    if (!gh && !ghErr) return;

    if (gh === "connected") {
      setOauthBanner({ type: "success", message: "GitHub account connected." });
    } else if (ghErr) {
      setOauthBanner({
        type: "error",
        message: OAUTH_ERROR_MESSAGES[ghErr] || `GitHub connection failed (${ghErr}).`,
      });
    }

    if (status === "authenticated") {
      window.history.replaceState({}, "", "/app/github");
      navigate("/app/github", { replace: true });
    } else if (status === "anonymous") {
      window.history.replaceState({}, "", "/login");
      navigate("/login", { replace: true });
    }
  }, [location.search, status, navigate]);

  return (
    <Suspense fallback={<LoadingState label="Loading page..." />}>
      <Routes>
        <Route path="/" element={<LandingPage />} />
        <Route path="/login" element={<PublicOnlyRoute><LoginPage /></PublicOnlyRoute>} />
        <Route path="/register" element={<PublicOnlyRoute><RegisterPage /></PublicOnlyRoute>} />

        <Route
          path="/app"
          element={
            <ProtectedRoute>
              <AppShell />
            </ProtectedRoute>
          }
        >
          <Route index element={<Navigate to="/app/new" replace />} />
          <Route path="new" element={<NewProjectPage />} />
          <Route path="projects" element={<ProjectsPage />} />
          <Route path="projects/:runId" element={<ProjectRedirect />} />
          <Route path="runs" element={<RunsPage />} />
          <Route path="runs/:runId" element={<RunDetailPage />} />
          <Route path="github" element={<GithubPage oauthBanner={oauthBanner} />} />
          <Route path="settings" element={<SettingsPage />} />
        </Route>

        <Route
          path="*"
          element={
            <main id="main-content" style={{ padding: "48px 24px", textAlign: "center" }}>
              <h1>404 — Page not found</h1>
              <p><a href="/">Return to Devora</a></p>
            </main>
          }
        />
      </Routes>
    </Suspense>
  );
}

export default function App() {
  return (
    <MotionConfig reducedMotion="user">
      <AuthProvider>
        <BrowserRouter>
          <a href="#main-content" className="skip-link">Skip to content</a>
          <AppRoutes />
        </BrowserRouter>
      </AuthProvider>
    </MotionConfig>
  );
}
