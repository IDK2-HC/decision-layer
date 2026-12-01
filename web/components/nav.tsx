"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { type ReactNode, useEffect, useState, useSyncExternalStore } from "react";
import { BookOpen, Database, History, Layers3, LayoutGrid, PanelLeftClose, PanelLeftOpen, ShieldCheck, Workflow } from "lucide-react";

import { getToken, setToken, type SourceConfig } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { LOCALES, Locale, useLocale, useT } from "@/lib/i18n";

const LINKS = [["/catalog", "Metric catalog", "Metrics", LayoutGrid], ["/recipes", "Recipes", "Recipes", BookOpen], ["/methods", "Methods", "Methods", Workflow], ["/runs", "Runs", "Runs", History]] as const;

const compactSidebar = "(max-width: 1040px)";
function subscribeToCompactSidebar(change: () => void) {
  const media = window.matchMedia(compactSidebar);
  media.addEventListener("change", change);
  return () => media.removeEventListener("change", change);
}
const isCompactSidebar = () => window.matchMedia(compactSidebar).matches;
const isServerCompactSidebar = () => false;

export function Nav({ context }: { context?: ReactNode }) {
  const path = usePathname();
  const [token, setTok] = useState("");
  const [editing, setEditing] = useState(false);
  const compact = useSyncExternalStore(subscribeToCompactSidebar, isCompactSidebar, isServerCompactSidebar);
  const [desktopCollapsed, setDesktopCollapsed] = useState(false);
  const [compactExpanded, setCompactExpanded] = useState(false);
  const collapsed = compact ? !compactExpanded : desktopCollapsed;
  const { data: source, reload: reloadSource } = useApi<SourceConfig>("/sources/current");
  const t = useT();
  const { locale, setLocale } = useLocale();
  const sidebarAction = t(collapsed ? "Expand sidebar" : "Collapse sidebar");
  const SidebarIcon = collapsed ? PanelLeftOpen : PanelLeftClose;
  useEffect(() => setTok(getToken()), []);
  useEffect(() => {
    try { setDesktopCollapsed(localStorage.getItem("decision-layer.sidebar-collapsed") === "true"); } catch { /* Storage can be disabled. */ }
  }, []);
  const toggleSidebar = () => {
    if (compact) {
      setCompactExpanded(expanded => !expanded);
      return;
    }
    const next = !desktopCollapsed;
    setDesktopCollapsed(next);
    try { localStorage.setItem("decision-layer.sidebar-collapsed", String(next)); } catch { /* Keep the session usable without storage. */ }
  };
  useEffect(() => {
    const syncSource = () => { setTok(getToken()); reloadSource(); };
    window.addEventListener("decision-layer.source-updated", syncSource);
    return () => window.removeEventListener("decision-layer.source-updated", syncSource);
  }, [reloadSource]);
  return <>
    <header className="app-topbar">
      <div className="app-sidebar-header">
        <Link className="app-brand" href="/" aria-label="Decision Layer home"><span className="app-brand-mark"><Layers3 size={19} /></span><strong>Decision Layer</strong></Link>
      </div>
      {context}
      <span className="app-topbar-spacer" />
      {source?.auth_method === "token" && editing ? (
        <form onSubmit={(e) => { e.preventDefault(); setToken(token); setEditing(false); location.reload(); }} className="app-token-form">
          <input type="password" aria-label={t("User access token")} placeholder={t("User access token")} value={token} onChange={(e) => setTok(e.target.value)} />
          <button type="submit">{t("Save")}</button>
        </form>
      ) : source?.auth_method === "token" ? <button className="app-credentials" onClick={() => setEditing(true)} title={token ? t("Using a token") : t("Access token required")}><ShieldCheck size={15} />{token ? t("Using a token") : t("Access token required")}</button> : null}
      <select className="app-locale" value={locale} onChange={(e) => setLocale(e.target.value as Locale)} aria-label="language">
        {LOCALES.map((l) => <option key={l} value={l}>{l === "ko" ? t("Korean") : "English"}</option>)}
      </select>
    </header>
    <aside id="app-sidebar" className={`app-sidebar${collapsed ? " app-sidebar-collapsed" : ""}`}>
      <nav aria-label="Main navigation" className="app-nav-links">
        {LINKS.map(([href, label, mobileLabel, Icon]) => <Link key={href} href={href} title={collapsed ? t(label) : undefined} className={path === href || path.startsWith(`${href}/`) ? "active" : ""} aria-current={path === href || path.startsWith(`${href}/`) ? "page" : undefined} aria-label={t(label)}><Icon size={17} /><span className="app-nav-label-full">{t(label)}</span><span className="app-nav-label-short">{t(mobileLabel)}</span></Link>)}
      </nav>
      <div className="app-sidebar-bottom"><Link href="/sources" title={collapsed ? t("Source settings") : undefined} aria-label={t("Source settings")} className={path.startsWith("/sources") ? "active" : ""} aria-current={path.startsWith("/sources") ? "page" : undefined}><Database size={17} /><span>{t("Source settings")}</span></Link></div>
      <div className="app-sidebar-display">
        <button type="button" className="app-sidebar-toggle" onClick={toggleSidebar}
          aria-label={sidebarAction} title={sidebarAction} aria-expanded={!collapsed} aria-controls="app-sidebar">
          <SidebarIcon size={17} aria-hidden="true" /><span>{sidebarAction}</span>
        </button>
      </div>
    </aside>
  </>;
}
