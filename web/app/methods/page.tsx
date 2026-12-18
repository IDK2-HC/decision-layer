"use client";
import { useEffect, useState } from 'react';
import Link from 'next/link';
import { ArrowRight, Plus } from 'lucide-react';
import { useT } from '@/lib/i18n';
import { useApi } from '@/lib/hooks';
import { methodSummary, methodTitle } from '@/lib/method-name';
import type { ToolCatalogue, Tool } from '@/lib/tools';
import { LoadingState } from '@/components/loading-indicator';
import { RequestError } from '@/components/request-error';
import s from '@/features/methods/tool-workspace.module.css';

export default function MethodsPage() {
  const t = useT();
  const { data, error, loading, reload } = useApi<ToolCatalogue>('/tools');
  const { data: capabilities } = useApi<{ create: boolean }>('/methods:capabilities');
  const { data: drafts } = useApi<{ name: string; label?: string; description?: string; implementation: string; version: string; updated_at: string; base_version: string | null }[]>('/methods:drafts');
  const [scope, setScope] = useState('all');
  const [search, setSearch] = useState('');
  const [showAll, setShowAll] = useState(false);
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    setScope(params.get('space') || 'all');
  }, []);
  const title = (v: Tool) => v.manifest && methodTitle(v.manifest, t) !== v.name ? methodTitle(v.manifest, t) : v.title;
  const scopesWithTools = new Set(data?.tools.map(tool => tool.space || 'common'));
  const scopes = data?.scopes?.filter(choice => scopesWithTools.has(choice.id || 'common')) ?? [];
  const activeScope = scopesWithTools.has(scope) ? scope : 'all';
  const hiddenByDefault = new Set(data?.hidden_by_default);
  const filtered = data?.tools.filter(v => (showAll || !hiddenByDefault.has(v.name))
    && (activeScope === 'all' || (v.space || 'common') === activeScope)
    && `${v.name} ${title(v)}`.toLowerCase().includes(search.trim().toLowerCase())) || [];
  return <div className={s.page}>
    <div className={s.header}><div><h1>{t('Methods')}</h1><p>{t('Find analysis instructions and Python functions available to your team.')}</p></div>
      {capabilities?.create && <div className={s.headerActions}><Link className={s.button} href="/methods/new"><Plus size={15} />{t('Create in AI')}</Link></div>}</div>
    {!!drafts?.length && <section className={s.panel} aria-label={t('Drafts in progress')}><h2>{t('Drafts in progress')}</h2>
      <div className={s.list}>{drafts.map(draft => <Link key={draft.name} className={s.row} href={`/methods/${encodeURIComponent(draft.name)}`}><div><strong>{draft.label || draft.name}</strong><small className={s.rowDescription}>{draft.base_version ? t('Editing v{version} → v{next}', { version: draft.base_version, next: draft.version }) : draft.description || draft.name}</small></div>
        <div className={s.badges}><span className={s.draftBadge}>{t(draft.base_version ? 'Unpublished changes' : 'Not published yet')}</span><span className={s.kind} data-kind={draft.implementation}>{t(draft.implementation === 'skill' ? 'Analysis guide' : 'Python calculation')}</span><ArrowRight size={16} aria-hidden="true" /></div></Link>)}</div></section>}
    {data && <div className={s.toolbar}><label><input aria-label={t('Search Methods')} placeholder={t('Search by name or purpose')} value={search} onChange={e => setSearch(e.target.value)} /></label>{scopesWithTools.size > 1 && <select aria-label={t('Scope')} value={activeScope} onChange={e => setScope(e.target.value)}><option value="all">{t('All scopes')}</option>{scopes.map(v => <option key={v.id || 'common'} value={v.id || 'common'}>{v.id ? v.name : t('Common')}</option>)}</select>}
      {hiddenByDefault.size > 0 && <button type="button" className={s.secondary} aria-pressed={showAll} onClick={() => setShowAll(value => !value)}>{t('Show all Methods')}</button>}
    </div>}
    {error && <RequestError title={t('Could not load the Method')} error={error} retry={reload} />}
    {loading && !data ? <LoadingState /> : data && <>
      <div className={s.list}>{filtered.map(v => <Link key={v.name} className={s.row} href={`/methods/${encodeURIComponent(v.name)}`}><div><strong>{title(v)}</strong>{v.manifest?.description && <small className={s.rowDescription}>{methodSummary(v.manifest, t)}</small>}</div><div className={s.badges}><span className={s.kind} data-kind={v.implementation}>{t(v.implementation === 'skill' ? 'Analysis guide' : 'Python calculation')}</span><span className={s.badge}>{v.space ? v.scope_name : t('Common')}</span><span className={s.muted}>v{v.version}</span><ArrowRight size={16} aria-hidden="true" /></div></Link>)}{!filtered.length && <p className={s.empty}>{t('No tools in this scope.')}</p>}</div>
    </>}
  </div>;
}
