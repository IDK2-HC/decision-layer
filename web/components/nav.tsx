"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { type ReactNode, useEffect, useState, useSyncExternalStore } from "react";
import { BookOpen, Database, History, Layers3, LayoutGrid, PanelLeftClose, PanelLeftOpen, ShieldCheck, Workflow } from "lucide-react";

import { getToken, setToken, type SourceConfig, type CallerInfo } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { LOCALES, Locale, useLocale, useT } from "@/lib/i18n";

const LINKS = [["/catalog", "Metric catalog", "Metrics", LayoutGrid], ["/recipes", "Recipes", "Recipes", BookOpen], ["/methods", "Methods", "Methods", Workflow], ["/runs", "Runs", "Runs", History]] as const;

const compactWidth = "(max-width: 1040px)";
function subscribeToWidth(change: () => void) {
  const media = window.matchMedia(compactWidth);
  media.addEventListener("change", change);
  return () => media.removeEventListener("change", change);
}
const isCompactWidth = () => window.matchMedia(compactWidth).matches;
const isServerCompactWidth = () => false;

export function Nav({ context }: { context?: ReactNode }) {
  const path = usePathname();
  const [token, setTok] = useState("");
  const [editing, setEditing] = useState(false);
  const { data: source, reload: reloadSource } = useApi<SourceConfig>("/sources/current");
  const signedIn = source?.deployment_mode === "shared";
  const { data: me } = useApi<CallerInfo>(signedIn ? "/me" : null, "");
  const t = useT();
  const compact = useSyncExternalStore(subscribeToWidth, isCompactWidth, isServerCompactWidth);
  const [desktopCollapsed, setDesktopCollapsed] = useState(false);
  const [compactExpanded, setCompactExpanded] = useState(false);
  const collapsed = compact ? !compactExpanded : desktopCollapsed;
  const sidebarAction = t(collapsed ? "Expand sidebar" : "Collapse sidebar");
  const SidebarIcon = collapsed ? PanelLeftOpen : PanelLeftClose;
  const { locale, setLocale } = useLocale();
  useEffect(() => setTok(getToken()), []);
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
      {signedIn ? <a href="/ui/access?view=account" className="app-credentials app-account" aria-label={t("Signed in as {name}", { name: me?.name || t("Signed-in user") })}>
        <ShieldCheck size={15} /><span className="app-account-label">{me?.name || t("Signed-in user")}</span>
      </a> : source?.auth_method === "token" && editing ? (
        <form onSubmit={(e) => { e.preventDefault(); setToken(token); setEditing(false); location.reload(); }} className="app-token-form">
          <input type="password" aria-label={t("User access token")} placeholder={t("User access token")} value={token} onChange={(e) => setTok(e.target.value)} />
          <button type="submit">{t("Save")}</button>
        </form>
      ) : source?.auth_method === "token" ? <button className="app-credentials" onClick={() => setEditing(true)} title={token ? t("Using a token") : t("Access token required")}><ShieldCheck size={15} />{token ? t("Using a token") : t("Access token required")}</button> : null}
      <select className="app-locale" value={locale} onChange={(e) => setLocale(e.target.value as Locale)} aria-label="language">
        {LOCALES.map((l) => <option key={l} value={l}>{l === "ko" ? t("Korean") : "English"}</option>)}
      </select>
    </header>
    <aside id="app-sidebar" className={collapsed ? "app-sidebar is-collapsed" : "app-sidebar"}>
      <nav aria-label="Main navigation" className="app-nav-links">
        {LINKS.map(([href, label, mobileLabel, Icon]) => <Link key={href} href={href} className={path === href || path.startsWith(`${href}/`) ? "active" : ""} aria-current={path === href || path.startsWith(`${href}/`) ? "page" : undefined} aria-label={t(label)} title={collapsed ? t(label) : undefined}><Icon size={17} aria-hidden="true" /><span className="app-nav-label-full">{t(label)}</span><span className="app-nav-label-short">{t(mobileLabel)}</span></Link>)}
      </nav>
      <div className="app-sidebar-bottom">{signedIn && <Link href="/access" aria-label={t("Teams and access")} title={collapsed ? t("Teams and access") : undefined} className={path.startsWith("/access") ? "active" : ""} aria-current={path.startsWith("/access") ? "page" : undefined}><ShieldCheck size={17} aria-hidden="true" /><span>{t("Teams and access")}</span></Link>}<Link href="/sources" aria-label={t("Source settings")} title={collapsed ? t("Source settings") : undefined} className={path.startsWith("/sources") ? "active" : ""} aria-current={path.startsWith("/sources") ? "page" : undefined}><Database size={17} aria-hidden="true" /><span>{t("Source settings")}</span></Link></div>
      <div className="app-sidebar-display">
        <button
          type="button"
          className="app-sidebar-toggle"
          aria-controls="app-sidebar"
          aria-expanded={!collapsed}
          aria-label={sidebarAction}
          title={sidebarAction}
          onClick={() => compact ? setCompactExpanded(expanded => !expanded) : setDesktopCollapsed(closed => !closed)}
        >
          <SidebarIcon size={17} aria-hidden="true" />
          <span>{sidebarAction}</span>
        </button>
      </div>
    </aside>
  </>;
}
