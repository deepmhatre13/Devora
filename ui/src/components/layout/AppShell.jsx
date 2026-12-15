import React, { useEffect, useState } from "react";
import { NavLink, Link, Outlet, useNavigate } from "react-router-dom";
import {
  FolderKanban,
  History,
  LogOut,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Settings,
  X,
} from "lucide-react";
import { useAuth } from "../../context/AuthContext.jsx";
import { Button } from "../ui/Button.jsx";
import { DevoraLogo, GitHubMark } from "../ui/Logo.jsx";
import styles from "./AppShell.module.css";

const NAV_ITEMS = [
  { to: "/app/new", label: "New project", icon: Plus },
  { to: "/app/projects", label: "Projects", icon: FolderKanban },
  { to: "/app/runs", label: "Run history", icon: History },
  { to: "/app/github", label: "GitHub", icon: GitHubMark },
  { to: "/app/settings", label: "Settings", icon: Settings },
];

export default function AppShell() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem("devora_sidebar_collapsed") === "1");
  const [drawerOpen, setDrawerOpen] = useState(false);

  useEffect(() => {
    localStorage.setItem("devora_sidebar_collapsed", collapsed ? "1" : "0");
  }, [collapsed]);

  useEffect(() => {
    if (!drawerOpen) return undefined;
    function onKey(e) {
      if (e.key === "Escape") setDrawerOpen(false);
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [drawerOpen]);

  async function handleLogout() {
    await logout();
    navigate("/login", { replace: true });
  }

  function renderNav(isDrawer = false) {
    return (
      <nav className={styles.navList} aria-label="Workspace">
        {NAV_ITEMS.map(({ to, label, icon: Icon, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            onClick={() => isDrawer && setDrawerOpen(false)}
            title={collapsed && !isDrawer ? label : undefined}
            className={({ isActive }) =>
              `${styles.navLink} ${isActive ? styles.navLinkActive : ""}`
            }
          >
            <Icon size={16} aria-hidden="true" />
            {(!collapsed || isDrawer) && <span>{label}</span>}
          </NavLink>
        ))}
      </nav>
    );
  }

  return (
    <div className={`${styles.shell} ${collapsed ? styles.shellCollapsed : ""}`}>
      <aside className={styles.sidebar}>
        <div className={styles.brandRow}>
          <Link to="/app" style={{ textDecoration: "none" }}>
            <DevoraLogo showWordmark={!collapsed} />
          </Link>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setCollapsed((c) => !c)}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            {collapsed ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
          </Button>
        </div>
        {renderNav(false)}
      </aside>

      {drawerOpen && (
        <>
          <div className={styles.drawerScrim} onClick={() => setDrawerOpen(false)} />
          <div className={styles.drawer} role="dialog" aria-modal="true" aria-label="Navigation menu">
            <div className={styles.brandRow}>
              <DevoraLogo />
              <Button variant="ghost" size="sm" onClick={() => setDrawerOpen(false)} aria-label="Close menu">
                <X size={18} />
              </Button>
            </div>
            {renderNav(true)}
          </div>
        </>
      )}

      <div className={styles.mainCol}>
        <header className={styles.topbar}>
          <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
            <Button
              variant="ghost"
              size="sm"
              className={styles.menuBtn}
              onClick={() => setDrawerOpen(true)}
              aria-label="Open navigation menu"
            >
              <Menu size={18} />
            </Button>
            <Link to="/app/new">
              <Button variant="primary" size="sm">
                <Plus size={14} aria-hidden="true" />
                <span>New project</span>
              </Button>
            </Link>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: "12px", fontSize: "13px" }}>
            <span style={{ color: "var(--text-secondary)" }}>
              {user?.full_name || user?.email}
            </span>
            <Button variant="secondary" size="sm" onClick={handleLogout}>
              <LogOut size={14} aria-hidden="true" />
              <span>Sign out</span>
            </Button>
          </div>
        </header>

        <main id="main-content" className={styles.content}>
          <Outlet />
        </main>
      </div>
    </div>
  );
}
