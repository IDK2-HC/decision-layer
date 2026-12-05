"use client";
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, Check, Pencil, Plus, Search, ShieldCheck, Trash2, Users } from "lucide-react";
import { api } from "@/lib/api";
import type { DirectoryPage, DirectoryStatus, DirectoryUser, GroupBinding, OwnPermissions, PermissionPreview, Space, SpaceRole } from "@/lib/access";
import { useT } from "@/lib/i18n";
import { LoadingState } from "@/components/loading-indicator";
import { InspectorDialog } from "@/components/inspector-dialog";
import { WorkspaceTabs } from "@/components/workspace-tabs";
import { AuditList, Pagination, type AuditEntry } from "@/components/team-ui";
import s from "./access.module.css";

type View = "teams" | "people" | "account";
export default function AccessPage() {
  const t = useT();
  const [status, setStatus] = useState<DirectoryStatus | null>(null);
  const [own, setOwn] = useState<OwnPermissions | null>(null);
  const [spaces, setSpaces] = useState<Space[]>([]);
  const [selected, setSelected] = useState<Space | null>(null);
  const [view, setView] = useState<View>("teams");
  const [teamTab, setTeamTab] = useState("groups");
  const [editing, setEditing] = useState(false);
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [bindings, setBindings] = useState<GroupBinding[]>([]);
  const [adding, setAdding] = useState(false);
  const [groupSearch, setGroupSearch] = useState("");
  const [groups, setGroups] = useState<DirectoryPage<{ name: string }> | null>(null);
  const [userSearch, setUserSearch] = useState("");
  const [users, setUsers] = useState<DirectoryPage<DirectoryUser> | null>(null);
  const [preview, setPreview] = useState<PermissionPreview | null>(null);
  const [members, setMembers] = useState<DirectoryPage<DirectoryUser> | null>(null);
  const [memberGroup, setMemberGroup] = useState("");
  const [audit, setAudit] = useState<AuditEntry[] | null>(null);
  const [inspector, setInspector] = useState<"account" | "preview" | null>(null);
  const [cubeResult, setCubeResult] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const load = useCallback(async () => {
    const [nextStatus, nextOwn, nextSpaces] = await Promise.all([
      api<DirectoryStatus>("/admin/directory/status", { callerToken: "" }),
      api<OwnPermissions>("/me/permissions", { callerToken: "" }),
      api<Space[]>("/spaces", { callerToken: "" }),
    ]);
    return { nextStatus, nextOwn, nextSpaces };
  }, []);
  function choose(space: Space | null) {
    setSelected(space); setName(space?.name || ""); setBindings(space?.bindings || []);
    setEditing(!space); setCreating(!space); setAdding(false); setGroups(null); setGroupSearch("");
    setMembers(null); setMemberGroup(""); setAudit(null); setTeamTab("groups"); setError(""); setMessage("");
  }
  useEffect(() => {
    let active = true;
    load().then(({ nextStatus, nextOwn, nextSpaces }) => {
      if (!active) return;
      setStatus(nextStatus); setOwn(nextOwn); setSpaces(nextSpaces);
      const params = new URLSearchParams(window.location.search);
      if (params.get("view") === "account") setView("account");
      choose(nextSpaces.find(item => item.id === params.get("space")) || nextSpaces[0] || null);
      if (!nextStatus.platform_admin && !nextSpaces.length) setEditing(false);
    }).catch(cause => { if (active) setError(cause.message); });
    return () => { active = false; };
  }, [load]);
  async function act(work: () => Promise<void>) {
    setBusy(true); setError(""); setMessage("");
    try { await work(); } catch (cause) { setError(cause instanceof Error ? cause.message : String(cause)); }
    finally { setBusy(false); }
  }
  const admin = status?.platform_admin;
  const canManage = !!selected && (admin || own?.caller.space_roles?.[selected.id] === "manager");
  const dirty = creating || !!selected && (name !== selected.name || JSON.stringify(bindings) !== JSON.stringify(selected.bindings));
  const hasManager = bindings.some(binding => binding.role === "manager");
  const roleLabel = (role: SpaceRole) => t(role === "manager" ? "Team manager" : "Team member");
  async function searchGroups(page = 1) {
    await act(async () => setGroups(await api(`/admin/directory/groups?search=${encodeURIComponent(groupSearch)}&page=${page}`, { callerToken: "" })));
  }
  async function searchUsers(page = 1) {
    await act(async () => { setPreview(null); setUsers(await api(`/admin/directory/users?search=${encodeURIComponent(userSearch)}&page=${page}`, { callerToken: "" })); });
  }
  async function showMembers(group: string, page = 1) {
    if (!selected) return;
    await act(async () => {
      const result = await api<DirectoryPage<DirectoryUser>>(`/spaces/${selected.id}/members?group=${encodeURIComponent(group)}&page=${page}`, { callerToken: "" });
      setMembers(result); setMemberGroup(group);
    });
  }
  async function save() {
    await act(async () => {
      const saved = await api<Space>(selected ? `/spaces/${selected.id}` : "/spaces", {
        method: selected ? "PUT" : "POST", callerToken: "", body: { name, bindings, revision: selected?.revision || 0 },
      });
      const fresh = await load();
      setStatus(fresh.nextStatus); setOwn(fresh.nextOwn); setSpaces(fresh.nextSpaces); choose(saved);
      setPreview(null); setMessage(t("Team permissions saved."));
    });
  }
  function changeTeamTab(tab: string) {
    setTeamTab(tab);
    if (tab === "history" && selected) void act(async () => setAudit(await api(`/spaces/${selected.id}/audit`, { callerToken: "" })));
  }
  if (!status && !error) return <LoadingState />;
  return <div className={s.page}>
    <header className={s.header}><div><h1><Users size={23} />{t("Teams and access")}</h1><p>{t("Manage who can use and maintain each team's analysis resources.")}</p></div>{admin && view === "teams" && <button disabled={busy || editing && dirty || !status?.configured} onClick={() => choose(null)}><Plus size={16} />{t("Create team")}</button>}</header>
    <WorkspaceTabs id="access" disabled={busy || editing && dirty} label={t("Access management")} value={view} onChange={value => { setView(value as View); setError(""); setMessage(""); }} items={[{ value: "teams", label: t("My teams") }, ...(admin ? [{ value: "people", label: t("User access") }] : []), { value: "account", label: t("My account") }]} />
    {error && <p className={s.error} role="alert">{error}</p>}{message && <p className={s.success} role="status">{message}</p>}
    {status && !status.configured && <p className={s.notice}>{t("Connect the authentik directory on the server to look up groups and users.")}</p>}
    <div role="tabpanel" id={`access-panel-${view}`} aria-labelledby={`access-tab-${view}`}>
    {view === "teams" && <>
      {!creating && spaces.length > 0 && <div className={s.toolbar}><label className={s.field}>{t("Team")}<select disabled={busy || editing && dirty} value={selected?.id || ""} onChange={event => choose(spaces.find(item => item.id === event.target.value) || null)}>{spaces.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label><span className={s.badge}>{admin ? t("Platform administrator") : selected ? roleLabel(own?.caller.space_roles?.[selected.id] || "member") : ""}</span></div>}
      {selected || creating && admin ? <section className={s.panel}>
        <div className={s.sectionHeader}><div><h2>{creating ? t("Create team") : t("Team members and roles")}</h2><p className={s.muted}>{t("Connect authentik groups to give their members a team role.")}</p></div>{!editing && admin && <button className={s.secondary} disabled={busy} onClick={() => setEditing(true)}><Pencil size={14} />{t("Edit permissions")}</button>}</div>
        {!editing && canManage && <WorkspaceTabs id="team-access" disabled={busy} label={t("Team settings")} value={teamTab} onChange={changeTeamTab} items={[{ value: "groups", label: t("Group permissions") }, { value: "history", label: t("Change history") }]} />}
        {teamTab === "history" && !editing ? audit ? <AuditList entries={audit} /> : <LoadingState /> : <>
          {editing && <div className={s.stack}><label className={s.field}>{t("Team name")}<input value={name} disabled={busy} maxLength={120} onChange={event => setName(event.target.value)} placeholder={t("For example, Marketing")} /></label><div /></div>}
          <div className={s.roleGuide}><span><strong>{t("Team manager")}</strong> · {t("Publish guides and review Notes")}</span><span><strong>{t("Team member")}</strong> · {t("Run analyses and suggest Notes")}</span></div>
          <div className={s.groupGrid}>{bindings.map((binding, index) => <article className={s.groupCard} key={binding.group}><div className={s.groupTop}><span className={s.groupName}>{binding.group}</span>{editing ? <><select className={s.roleSelect} disabled={busy} aria-label={t("Role for {group}", { group: binding.group })} value={binding.role} onChange={event => setBindings(current => current.map((item, i) => i === index ? { ...item, role: event.target.value as SpaceRole } : item))}><option value="member">{t("Team member")}</option><option value="manager">{t("Team manager")}</option></select><button className={`${s.iconButton} ${s.danger}`} disabled={busy} aria-label={t("Disconnect {group}", { group: binding.group })} title={t("Disconnect group")} onClick={() => setBindings(current => current.filter((_, i) => i !== index))}><Trash2 size={16} /></button></> : <span className={s.badge}>{roleLabel(binding.role)}</span>}</div>
            {!editing && canManage && <div className={s.groupActions}><button className={s.textButton} disabled={busy} aria-haspopup="dialog" onClick={() => void showMembers(binding.group)}><Users size={14} />{t("View members")}</button></div>}

          </article>)}</div>
          {editing && <div className={s.editArea}>{!adding ? <button className={s.secondary} disabled={busy} onClick={() => setAdding(true)}><Plus size={15} />{t("Connect group")}</button> : <><form className={s.search} onSubmit={event => { event.preventDefault(); void searchGroups(); }}><label htmlFor="group-search">{t("Find authentik group")}</label><div><input autoFocus id="group-search" value={groupSearch} onChange={event => setGroupSearch(event.target.value)} placeholder={t("Search by group name")} /><button disabled={busy || !status?.configured}><Search size={15} />{t("Search")}</button></div></form>{groups && <div className={s.directory}>{groups.results.map(group => <button className={s.secondary} disabled={busy || bindings.some(item => item.group === group.name)} key={group.name} onClick={() => setBindings(current => [...current, { group: group.name, role: "member" }])}><span>{group.name}</span>{bindings.some(item => item.group === group.name) ? <Check size={15} /> : <Plus size={15} />}</button>)}{!groups.results.length && <p className={s.muted}>{t("No groups found.")}</p>}<Pagination page={groups.page} hasNext={groups.has_next} busy={busy} onChange={page => void searchGroups(page)} /></div>}</>}{!hasManager && <p className={s.muted}>{t("Choose at least one manager group.")}</p>}</div>}
          {editing ? <div className={s.footer}><button className={s.secondary} disabled={busy} onClick={() => { if (selected || spaces[0]) choose(selected || spaces[0]); else { setCreating(false); setEditing(false); } }}>{t("Cancel")}</button><button disabled={busy || !dirty || !name.trim() || !hasManager || !status?.configured} onClick={() => void save()}>{t(busy ? "Saving…" : "Save changes")}</button></div> : selected && <div className={s.footer}><Link className={`${s.buttonLink} ${s.secondary}`} href={`/methods?space=${encodeURIComponent(selected.id)}`}>{t("Open team tools")}<ArrowRight size={15} /></Link></div>}
        </>}
      </section> : <div className={`${s.panel} ${s.empty}`}><Users size={26} /><h2>{t("No teams yet")}</h2><p>{t(admin ? "Create a team and connect its manager and member groups." : "Ask an administrator to connect your group to a team.")}</p></div>}
    </>}
    {view === "people" && admin && <section className={s.panel} style={{ marginTop: 24 }}><div className={s.sectionHeader}><div><h2>{t("Check user access")}</h2><p className={s.muted}>{t("Find a person to see their current team permissions.")}</p></div></div><form className={s.search} onSubmit={event => { event.preventDefault(); void searchUsers(); }}><label htmlFor="user-search">{t("Find authentik user")}</label><div><input id="user-search" value={userSearch} onChange={event => setUserSearch(event.target.value)} placeholder={t("Name or email")} /><button disabled={busy}><Search size={15} />{t("Search")}</button></div></form>
      {users && <div className={s.directory}>{users.results.map(user => <button className={s.secondary} key={user.id} disabled={busy} onClick={() => void act(async () => setPreview(await api(`/admin/permissions/users/${user.id}`, { callerToken: "" })))}><span>{user.name || user.username}<small>{user.email || user.username}</small></span><ArrowRight size={15} /></button>)}{!users.results.length && <p className={s.muted}>{t("No users found.")}</p>}<Pagination page={users.page} hasNext={users.has_next} busy={busy} onChange={page => void searchUsers(page)} /></div>}
      {preview && <div className={s.preview}><div className={s.sectionHeader}><div><h2>{preview.user.name || preview.user.username}</h2><p className={s.muted}>{preview.user.email || preview.user.username}</p></div><span className={`${s.badge} ${preview.login_allowed ? s.good : s.denied}`}>{t(preview.login_allowed ? "DL sign-in allowed" : "DL sign-in denied")}</span></div>{preview.spaces.map(team => <div className={s.permissionRow} key={team.space_id}><strong>{team.space_name}</strong><div className={s.badgeGroup}><span className={`${s.badge} ${team.read ? s.good : s.denied}`}>{t(team.read ? "Can analyze" : "No access")}</span>{team.manage && <span className={s.badge}>{t(team.platform_admin ? "Platform administrator" : "Team manager")}</span>}</div></div>)}<button className={s.textButton} aria-haspopup="dialog" onClick={() => setInspector("preview")}>{t("Permission details")}</button><p className={s.muted}>{t("This previews permissions. Data access runs under the signed-in account.")}</p></div>}
    </section>}
    {view === "account" && own && <section className={s.panel} style={{ marginTop: 24 }}><div className={s.identityHeader}><span className={s.avatar}>{(own.caller.name || "U").slice(0, 1)}</span><div><h2>{own.caller.name || t("Signed-in user")}</h2><span className={s.badge}>{t(own.caller.role === "admin" ? "Platform administrator" : "User")}</span></div></div><div className={s.stack}>{own.spaces.map(team => <div className={s.permissionRow} key={team.space_id}><strong>{team.space_name}</strong><span className={s.badge}>{t(team.platform_admin ? "Platform administrator" : team.manage ? "Team manager" : "Team member")}</span></div>)}<div><h3>{t("Data access")}</h3><p className={s.muted}>{t("Check which Cube resources this account can read.")}</p><div className={s.actions} style={{ marginTop: 14 }}><button className={s.secondary} disabled={busy} onClick={() => void act(async () => { const result = await api<{ visible_objects: number }>("/me/permissions:test-cube", { method: "POST", callerToken: "" }); setCubeResult(result.visible_objects); })}><ShieldCheck size={15} />{t("Check data access")}</button>{cubeResult !== null && <span className={`${s.badge} ${s.good}`} role="status">{t("{count} available resources", { count: cubeResult })}</span>}</div></div></div><div className={s.footer}><button className={s.textButton} aria-haspopup="dialog" onClick={() => setInspector("account")}>{t("Connection details")}</button><Link className={s.textButton} href="/sources">{t("Connect AI")}</Link><a className={s.textButton} href="/auth/logout">{t("Sign out")}</a></div></section>}
    </div>
    <InspectorDialog title={t("View members")} open={!!memberGroup} onClose={() => { setMemberGroup(""); setMembers(null); }}>
      <h3 className={s.modalGroup}>{memberGroup}</h3>
      {members && <>{members.results.map(user => <div className={s.person} key={user.id}><span className={s.avatar}>{(user.name || user.username).slice(0, 1)}</span><div className={s.personInfo}><strong>{user.name || user.username}</strong><small>{user.email || user.username}</small></div>{!user.active && <span className={s.badge}>{t("Inactive")}</span>}</div>)}{!members.results.length && <p className={s.muted}>{t("No users found.")}</p>}<Pagination page={members.page} hasNext={members.has_next} busy={busy} onChange={page => void showMembers(memberGroup, page)} /></>}
    </InspectorDialog>
    <InspectorDialog title={t(inspector === "account" ? "Connection details" : "Permission details")} open={!!inspector} onClose={() => setInspector(null)}>
      {inspector === "account" && own && <><dl className={s.facts}><div><dt>{t("Account ID")}</dt><dd><code>{own.caller.subject}</code></dd></div><div><dt>{t("Identity groups")}</dt><dd>{own.caller.idp_groups?.join(", ") || "—"}</dd></div><div><dt>{t("Groups sent to Cube")}</dt><dd>{own.caller.groups?.join(", ") || "—"}</dd></div></dl></>}
      {inspector === "preview" && preview && <><dl className={s.facts}><div><dt>{t("Groups sent to Cube")}</dt><dd>{preview.cube_groups.join(", ") || "—"}</dd></div><div><dt>{t("Checked at")}</dt><dd>{new Date(preview.checked_at).toLocaleString()}</dd></div></dl></>}
    </InspectorDialog>
  </div>;
}
