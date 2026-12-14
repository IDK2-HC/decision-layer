"use client";
import { useEffect, useId, useState } from 'react';
import Link from 'next/link';
import ReactMarkdown from 'react-markdown';
import { ArrowLeft, Copy } from 'lucide-react';
import { useApi, useCatalog } from '@/lib/hooks';
import { useT } from '@/lib/i18n';
import type { InputOrigin, MethodManifest, MethodSource } from '@/lib/api';
import { methodTitle } from '@/lib/method-name';
import { type Tool, type ToolCatalogue } from '@/lib/tools';
import { skillDocument } from '@/lib/team';
import { WorkspaceTabs } from '@/components/workspace-tabs';
import { InspectorDialog } from '@/components/inspector-dialog';
import { LoadingState } from '@/components/loading-indicator';
import { RequestError } from '@/components/request-error';
import { AuditList, type AuditEntry } from '@/components/team-ui';
import { CubeStudioLink, cubeCatalogHref } from '@/components/cube-link';
import { MethodCode, MethodMarkdown, SourceEvidence, SourceHashes } from '@/features/methods/method-content';
import { MethodHandoff } from '@/features/methods/method-handoff';
import { MethodInputRoles, PythonInputContract } from '@/features/methods/python-input-contract';
import { MethodExecutions } from '@/features/methods/method-executions';
import { mentions, shortRef } from '@/features/recipes/wiring';
import s from '@/features/methods/tool-workspace.module.css';

function ToolHistory({ tool, source }: { tool: Tool; source?: MethodSourceInfo | null }) {
  const t = useT();
  const [version, setVersion] = useState(tool.version);
  const [filesOpen, setFilesOpen] = useState(false);
  const { data: events, error } = useApi<AuditEntry[]>(tool.asset && tool.permissions.audit ? `/tool-assets/${tool.asset.id}/audit` : null);
  const releases = tool.asset?.releases || [];
  const publications = source?.history ?? [];
  const versions = [...new Set([tool.version, ...publications.map(item => item.version), ...releases.map(item => item.version)])];
  const publication = publications.find(item => item.version === version);
  const release = releases.find(item => item.version === version);
  const archivedPath = version !== tool.version && publication
    ? `/methods/${encodeURIComponent(tool.name)}/source?version=${encodeURIComponent(version)}` : null;
  const { data: archivedSource, error: sourceError, reload } = useApi<MethodSourceInfo>(archivedPath);
  const saved = version === tool.version ? source : archivedSource?.version === version ? archivedSource : null;
  const guide = release?.content ?? (saved?.implementation === 'skill' ? saved.content : null);
  const files = saved?.code?.files ?? [];
  const distinctFiles = version !== tool.version || files.some(file =>
    (file.name !== 'method.py' && file.name !== 'SKILL.md')
    || (file.name === 'method.py' && saved?.code?.authoring_content && file.content !== saved.code.authoring_content));
  return <section className={s.panel}>
    <h2>{t('Tool versions')}</h2>
    {versions.length > 1 ? <label className={s.field}>{t('Version')}
      <select value={version} onChange={event => setVersion(event.target.value)}>
        {versions.map(item => <option key={item} value={item}>v{item}{item === tool.version ? ` · ${t('Deployed version')}` : ''}</option>)}
      </select>
    </label> : <p className={s.muted}>{t('Deployed version')} · v{tool.version}</p>}
    {publication && <p className={s.muted}>{new Date(publication.published_at).toLocaleString()}{publication.published_by_name && ` · ${publication.published_by_name}`}{publication.note && <><br />{publication.note}</>}</p>}
    {sourceError && archivedPath && <RequestError title={t('Could not load the Method source.')} error={sourceError} retry={reload} />}
    {saved?.code?.available && <>
      <SourceHashes source={saved.code} />
      {distinctFiles && <button type="button" className={s.secondary} onClick={() => setFilesOpen(true)}>{t('Version files')}</button>}
      {distinctFiles && <InspectorDialog title={t('Version files')} open={filesOpen} onClose={() => setFilesOpen(false)}>
        <SourceEvidence key={version} source={saved.code} />
      </InspectorDialog>}
    </>}
    {guide && version !== tool.version && <ReactMarkdown>{skillDocument(guide).body}</ReactMarkdown>}
    {error && <p role="alert" className={s.error}>{error.message}</p>}
    {events && <><h2>{t('Change history')}</h2><AuditList entries={events} /></>}
  </section>;
}

type MethodSourceInfo = {
  implementation: 'skill' | 'python';
  label?: string | null;
  description?: string | null;
  version: string | null;
  content?: string | null;
  skill_markdown?: string | null;
  input_origin?: InputOrigin | null;
  history?: {version: string; published_at: string; published_by_name?: string | null; note?: string | null}[];
  draft?: { content?: string; version: string; skill_markdown?: string | null } | null;
  code?: MethodSource | null;
  permissions?: { write?: boolean; archive?: boolean };
  space?: string | null;
};

const tabAliases: Record<string, string> = {
  guide: 'guide', io: 'io', source: 'default', history: 'history',
  implementation: 'default', overview: 'io', executions: 'history', python: 'python',
};
const inputOrigins: Record<InputOrigin, string> = {
  skill_frontmatter: 'SKILL.md input declarations',
  skill_defaults: 'Default Skill inputs',
  compiled_registration: 'Registered Method contract',
  plain_defaults: 'Automatic aggregate input',
  author_input_mapping: 'Author-defined input tables',
};

function CatalogGuide({ guide, refs, names }: { guide: string; refs: string[]; names: string[] }) {
  const { objects } = useCatalog();
  const members = new Map(refs.map(ref => [ref, ref]));
  for (const name of names) {
    const matches = objects.filter(object => object.public && shortRef(object.ref) === name && cubeCatalogHref(object.ref));
    if (matches.length === 1) members.set(name, matches[0].ref);
  }
  return <MethodMarkdown content={guide} members={members} />;
}

function MethodGuideBody({ guide }: { guide: string }) {
  const refs = [...new Set((guide.match(/\bcube:\/\/[a-zA-Z0-9_-]+\/[a-zA-Z0-9_-]+\/[a-zA-Z0-9_-]+/g) ?? []).filter(cubeCatalogHref))];
  const inline = [...guide.matchAll(/`@?([A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*)`/g)].map(match => match[1]);
  const names = [...new Set([...mentions(guide), ...inline])];
  return names.length ? <CatalogGuide guide={guide} refs={refs} names={names} /> :
    <MethodMarkdown content={guide} members={new Map(refs.map(ref => [ref, ref]))} />;
}

function MethodIO({ method, origin }: { method: MethodManifest; origin?: InputOrigin | null }) {
  const t = useT();
  const handoffs = Object.entries(method.result_outputs ?? {});
  const selections = (method.selection_outputs ?? []).filter(name => !(name in (method.result_outputs ?? {})));
  const ports = Object.entries(method.result_ports ?? {});
  const inputs = Object.keys(method.data_inputs ?? {}).length > 0;
  const hasRoles = Object.keys(method.roles).length > 0;
  const options = Object.entries(method.parameters);
  const outputs = method.outputs ?? [];
  return <>
    <section className={s.ioSection}>
      <h2>{t('Method input')}</h2>
      {origin === 'plain_defaults' ? <div>
        <span className={s.badge}>{t(inputOrigins.plain_defaults)}</span>
        <p>{t('The metric and grouping columns connected in the Recipe step are passed automatically.')}</p>
      </div> : <>
        {origin && <p className={s.muted}>{t('Input source')} · {t(inputOrigins[origin])}</p>}
        {inputs ? <PythonInputContract method={method} /> : hasRoles ? <MethodInputRoles roles={method.roles} /> : <p className={s.muted}>{t('No separate inputs declared.')}</p>}
      </>}
      {options.length > 0 && <div className={s.ioOptions}><h3>{t('Run parameters')}</h3>
        <dl className={s.contract}>{options.map(([key, option]) => [
          <dt key={`${key}-label`}>{option.label || key}{option.label && <code>{key}</code>}</dt>,
          <dd key={`${key}-description`}>{option.description || option.type} · {t(option.required ? 'required' : 'optional')}</dd>,
        ])}</dl>
      </div>}
    </section>
    <section className={s.ioSection}>
      <h2>{t('Method result')}</h2>
      {outputs.length > 0 && <p>{outputs.map(value => t(value.replaceAll('_', ' '))).join(' · ')}</p>}
      {handoffs.length + selections.length + ports.length > 0 && <div className={s.ioOptions}>
        <h3>{t('Available to later steps')}</h3>
        <dl className={s.contract}>
          {handoffs.map(([key, output]) => [
            <dt key={`${key}-label`}>{output.label || key}<code>{key}</code></dt>,
            <dd key={`${key}-columns`}>{[...new Set([...Object.values(output.keys), ...Object.keys(output.columns ?? {})])].join(' · ')}{output.order && <small>{output.order}</small>}</dd>,
          ])}
          {selections.map(key => [<dt key={`${key}-label`}><code>{key}</code></dt>, <dd key={`${key}-selection`}>{t('Selected groups')}</dd>])}
          {ports.map(([key, port]) => [
            <dt key={`${key}-port-label`}>{port.label || key}<code>{key}</code></dt>,
            <dd key={`${key}-port-type`}>{t(port.type)}</dd>,
          ])}
        </dl>
      </div>}
      {!outputs.length && !handoffs.length && !selections.length && !ports.length && <p className={s.muted}>{t('No separate outputs declared.')}</p>}
    </section>
  </>;
}

function guideFor(source?: MethodSourceInfo | null) {
  if (!source) return null;
  if (source.implementation === 'skill') return source.version ? source.content : source.draft?.content;
  return source.version
    ? source.code?.files.find(file => file.name === 'SKILL.md')?.content ?? source.skill_markdown
    : source.draft?.skill_markdown;
}

function SkillDocument({ content }: { content: string }) {
  const t = useT();
  const [copy, setCopy] = useState<'copied' | 'failed' | null>(null);

  async function copySource() {
    try {
      await navigator.clipboard.writeText(content);
      setCopy('copied');
    } catch {
      setCopy('failed');
    }
  }

  return <div className={s.skillDocument}>
    <div className={s.sourceActions}>
      {copy && <p role={copy === 'failed' ? 'alert' : 'status'}>{t(copy === 'copied' ? 'Markdown copied' : 'Could not copy Markdown')}</p>}
      <button type="button" className={s.secondary} onClick={() => void copySource()}><Copy size={15} />{t('Copy SKILL.md')}</button>
    </div>
    <MethodGuideBody guide={skillDocument(content).body} />
  </div>;
}

function PythonSource({ source }: { source: MethodSourceInfo }) {
  const t = useT();
  const file = source.code?.files.find(item => item.name === 'method.py')
    ?? source.code?.files.find(item => item.name.endsWith('.py'));
  const code = source.version ? source.code?.authoring_content ?? file?.content ?? source.content : source.draft?.content;
  return code
    ? <div aria-label={t('Authorable analysis code')}><MethodCode content={code} /></div>
    : <p className={s.muted}>{t('Cannot read source code from the installed package.')}</p>;
}

/** The same details are used in the library and Recipe inspector. */
export function MethodDetails({ name, version, embedded = false, initialTab }: {
  name: string; version?: string | null; embedded?: boolean; initialTab?: string;
}) {
  const t = useT();
  const tabId = useId();
  const { data: catalog, error, reload } = useApi<ToolCatalogue>('/tools');
  const tool = catalog?.tools.find(v => v.name === name);
  const pinned = !!version && tool?.version !== version;
  const path = `/methods/${encodeURIComponent(name)}`;
  const search = version ? `?version=${encodeURIComponent(version)}` : "";
  const { data: pinnedManifest } = useApi<MethodManifest>(catalog && pinned ? `${path}${search}` : null);
  const manifest = pinned ? pinnedManifest : tool?.manifest;
  const { data: source, error: sourceError, reload: reloadSource } = useApi<MethodSourceInfo>(
    catalog && (!tool || tool.manifest || pinned) ? `${path}/source${search}` : null,
  );
  const [view, setView] = useState('default');
  const [aiOpen, setAiOpen] = useState(false);
  useEffect(() => {
    const tab = initialTab ?? (embedded ? null : new URLSearchParams(window.location.search).get('tab'));
    setView(tab ? tabAliases[tab] ?? 'default' : 'default');
  }, [name, embedded, initialTab]);

  const skill = (manifest?.implementation ?? source?.implementation ?? tool?.implementation) === 'skill';
  const title = pinned ? (manifest && methodTitle(manifest, t)) || source?.label || name
    : tool && !tool.asset && manifest && methodTitle(manifest, t) !== tool.name ? methodTitle(manifest, t) : tool?.title ?? source?.label ?? name;
  const guide = guideFor(source);
  const canRevise = !embedded && !version && source?.permissions?.write;
  const titleElement = embedded ? <h2 className={s.embeddedTitle}>{title}</h2> : <h1>{title}</h1>;
  const tabs = [
    ...(!skill && (manifest || source) ? [{ value: 'python', label: 'method.py' }] : []),
    ...(skill || guide ? [{ value: 'guide', label: 'SKILL.md' }] : []),
    ...(manifest ? [{ value: 'io', label: t('Method input and output') }] : []),
    ...(tool ? [{ value: 'history', label: t('Versions and history') }] : []),
  ];
  const activeView = tabs.find(item => item.value === view)?.value ?? tabs[0]?.value;

  return <div className={embedded ? `${s.page} ${s.embedded}` : s.page}>
    {!embedded && <Link className={s.back} href="/methods"><ArrowLeft size={15} />{t('Methods')}</Link>}
    {error && <RequestError title={t('Could not load the Method')} error={error} retry={reload} />}
    {!catalog ? !error && <LoadingState /> : !tool && !source ?
      sourceError ? <RequestError title={t('Tool not found.')} error={sourceError} retry={reloadSource} /> : <LoadingState /> : <>
      <div className={s.header}><div>{titleElement}
        <p>{manifest?.description || source?.description || name}</p>
        <div className={s.meta}>
          <span className={s.badge}>{t(skill ? 'Analysis guide' : 'Python calculation')}</span>
          {tool && <span className={s.badge}>{tool.space ? tool.scope_name : t('Common')}</span>}
          {tool || version ? <span className={s.muted}>v{version ?? tool?.version}</span> : <span className={s.draftBadge}>{t('Not published yet')}</span>}
          {!version && tool?.published_version && tool.published_version !== tool.version && <span className={s.muted}>{t('Published version {version}', { version: tool.published_version })}</span>}
          {guide && (mentions(guide).length > 0 || guide.includes('cube://')) && <CubeStudioLink />}
        </div>
      </div>
      {canRevise && <button className={s.secondary} type="button" onClick={() => setAiOpen(true)}>{t('Edit in AI')}</button>}
      </div>
      {tool?.availability_error && <p role="alert" className={s.error}>{tool.availability_error}</p>}
      {canRevise && <InspectorDialog title={t('Edit in AI')} size="compact" open={aiOpen} onClose={() => setAiOpen(false)}>
        {aiOpen && <MethodHandoff method={{ name, version: source.version, space: source.space }} />}
      </InspectorDialog>}
      {activeView && <div className={s.methodTabs}>
        <WorkspaceTabs id={tabId} label={t('Method information')} value={activeView} onChange={setView} items={tabs} />
      </div>}
      {activeView && <div role="tabpanel" id={`${tabId}-panel-${activeView}`} aria-labelledby={`${tabId}-tab-${activeView}`}>
        {(activeView === 'python' || activeView === 'guide') && (source
          ? activeView === 'python' ? <PythonSource source={source} /> : guide
            ? <SkillDocument key={source.version ?? source.draft?.version} content={guide} />
            : <p className={s.muted}>{t('Cannot read source code from the installed package.')}</p>
          : sourceError ? <RequestError title={t('Could not load the Method source.')} error={sourceError} retry={reloadSource} /> : <LoadingState />)}
        {activeView === 'io' && manifest && <MethodIO method={manifest} origin={tool?.input_origin ?? manifest.input_origin ?? source?.input_origin} />}
        {activeView === 'history' && tool && <>
          <ToolHistory key={`${name}:${tool.asset?.revision}`} tool={tool} source={source} />
          {manifest && <MethodExecutions method={manifest} />}
        </>}
      </div>}
    </>}
  </div>;
}
