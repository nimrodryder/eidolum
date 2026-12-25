import { useEffect, useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import LoadingSpinner from '../components/LoadingSpinner';
import NotFound from './NotFound';
import { getCompanyPages, getCompanyPage, getPrivatePages } from '../api';

// Private company pages, admin only.
//   /admin/companies          list of companies in the active upload
//   /admin/companies/:ticker  one finished page
//
// This file holds no page content: the list and the pages come from the
// server, which answers 404 to anyone who is not the admin. Anyone else sees
// the site's ordinary "page not found" screen, with no title of its own.

// Never indexed. The admin's tab says "Admin"; anyone else keeps the
// not-found screen's own title.
export function useNoIndex(isAdmin) {
  useEffect(() => {
    const tag = document.createElement('meta');
    tag.setAttribute('name', 'robots');
    tag.setAttribute('content', 'noindex, nofollow, noarchive');
    document.head.appendChild(tag);
    return () => tag.remove();
  }, []);
  useEffect(() => {
    if (!isAdmin) return undefined;
    const prevTitle = document.title;
    document.title = 'Admin | Eidolum';
    return () => { document.title = prevTitle; };
  }, [isAdmin]);
}

// Links in a page open in a new tab, outside the sandboxed frame.
function withNewTabLinks(html) {
  const base = '<base target="_blank">';
  if (/<head[^>]*>/i.test(html)) return html.replace(/<head[^>]*>/i, m => m + base);
  return base + html;
}

function Count({ label, value }) {
  if (value === undefined || value === null) return null;
  return (
    <span className="whitespace-nowrap">
      <span className="font-mono text-text-primary">{Number(value).toLocaleString()}</span>{' '}
      <span className="text-text-secondary">{label}</span>
    </span>
  );
}

// Private tools (e.g. the pre-earnings brief), listed above the companies.
function ToolLinks({ tools }) {
  if (!tools?.length) return null;
  return (
    <ul className="mb-6 flex flex-wrap gap-2">
      {tools.map(t => (
        <li key={t.slug}>
          <Link to={`/admin/tools/${encodeURIComponent(t.slug)}`}
            className="inline-flex items-center min-h-[44px] px-4 rounded-lg border border-accent text-accent font-semibold hover:bg-accent/10">
            {t.title} →
          </Link>
        </li>
      ))}
    </ul>
  );
}

function CompanyList({ data }) {
  const { bundle, companies } = data;
  if (!bundle || companies.length === 0) {
    return <><ToolLinks tools={data.tools} /><p className="text-text-secondary">Nothing loaded yet.</p></>;
  }
  return (
    <>
      <ToolLinks tools={data.tools} />
      <p className="text-sm text-text-secondary mb-4">
        {companies.length} companies
        {bundle.window?.from && bundle.window?.to && <> · {bundle.window.from} to {bundle.window.to}</>}
        {bundle.uploaded_at && <> · loaded {String(bundle.uploaded_at).slice(0, 16).replace('T', ' ')} UTC</>}
      </p>
      <ul className="divide-y divide-border border border-border rounded-lg">
        {companies.map(c => (
          <li key={c.ticker}>
            <Link to={`/admin/companies/${encodeURIComponent(c.ticker)}`}
              className="flex flex-wrap items-baseline gap-x-4 gap-y-1 px-4 py-3 min-h-[48px] hover:bg-accent/5">
              <span className="font-mono font-bold text-accent w-16">{c.ticker}</span>
              <span className="text-text-primary flex-1 min-w-[8rem]">{c.name}</span>
              <span className="flex flex-wrap gap-x-3 text-sm">
                <Count label="statements" value={c.statements} />
                <Count label="channels" value={c.channels} />
                <Count label="up" value={c.up} />
                <Count label="down" value={c.down} />
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </>
  );
}

function CompanyPage({ page }) {
  const srcDoc = useMemo(() => withNewTabLinks(page.html), [page.html]);
  const win = page.summary?.window || page.bundle?.window;
  return (
    <>
      <div className="flex flex-wrap items-baseline gap-x-3 mb-3">
        <Link to="/admin/companies" className="text-sm text-accent hover:underline">← All companies</Link>
        <span className="text-sm text-text-secondary">
          {page.ticker} · {page.name}
          {win?.from && win?.to && <> · {win.from} to {win.to}</>}
        </span>
      </div>
      {/* No scripts and no access to this site inside the frame: the page is shown as uploaded. */}
      <iframe
        title="Company page"
        srcDoc={srcDoc}
        sandbox="allow-popups allow-popups-to-escape-sandbox"
        referrerPolicy="no-referrer"
        className="w-full border border-border rounded-lg"
        style={{ height: 'calc(100vh - 140px)', minHeight: 480 }}
      />
    </>
  );
}

export default function AdminCompanyPages() {
  const { ticker } = useParams();
  const { user, isAuthenticated, loading: authLoading } = useAuth();
  const isAdmin = !!(isAuthenticated && user?.is_admin);
  const [state, setState] = useState({ status: 'loading', data: null });
  useNoIndex(isAdmin);

  useEffect(() => {
    if (authLoading || !isAdmin) return;
    let live = true;
    setState({ status: 'loading', data: null });
    (ticker
      ? getCompanyPage(ticker)
      : Promise.all([getCompanyPages(), getPrivatePages().catch(() => ({ pages: [] }))])
          .then(([list, tools]) => ({ ...list, tools: tools.pages })))
      .then(data => { if (live) setState({ status: 'ok', data }); })
      .catch(err => {
        if (!live) return;
        setState({ status: err?.response?.status === 404 ? 'missing' : 'error', data: null });
      });
    return () => { live = false; };
  }, [ticker, authLoading, isAdmin]);

  if (authLoading || (isAdmin && state.status === 'loading')) {
    return <div className="flex items-center justify-center min-h-[60vh]"><LoadingSpinner size="lg" /></div>;
  }
  if (!isAdmin || state.status === 'missing') return <NotFound />;

  return (
    <div className={`${ticker ? 'max-w-6xl' : 'max-w-3xl'} mx-auto px-4 py-6`}>
      {!ticker && (
        <div className="flex flex-wrap items-baseline justify-between gap-2 mb-2">
          <h1 className="text-xl font-bold text-accent">Company pages (private)</h1>
          <Link to="/admin/address-check" className="text-sm text-accent hover:underline">Address check →</Link>
        </div>
      )}
      {state.status === 'error' && <p className="text-text-secondary">Could not load. Try again in a minute.</p>}
      {state.status === 'ok' && (ticker ? <CompanyPage page={state.data} /> : <CompanyList data={state.data} />)}
    </div>
  );
}
