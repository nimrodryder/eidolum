import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import LoadingSpinner from '../components/LoadingSpinner';
import NotFound from './NotFound';
import { getPrivatePage } from '../api';
import { useNoIndex } from './AdminCompanyPages';

// Private admin tool, admin only: /admin/tools/:slug (e.g. the pre-earnings brief).
//
// This file holds no content: the tool comes from the server, which answers
// 404 to anyone who is not the admin. Anyone else sees the ordinary "page not
// found" screen and no request is made.
//
// The tool runs its own scripts, so its frame allows scripts but NOT
// same-origin: inside it the tool has no access to this site, its sign-in,
// cookies or storage, and cannot call the API as the admin. Links open in a
// new tab. (backend/tests/test_private_pages.py checks these flags.)
export default function AdminPrivateTool() {
  const { slug } = useParams();
  const { user, isAuthenticated, loading: authLoading } = useAuth();
  const isAdmin = !!(isAuthenticated && user?.is_admin);
  const [state, setState] = useState({ status: 'loading', page: null });
  useNoIndex(isAdmin);

  useEffect(() => {
    if (authLoading || !isAdmin) return undefined;
    let live = true;
    setState({ status: 'loading', page: null });
    getPrivatePage(slug)
      .then(page => { if (live) setState({ status: 'ok', page }); })
      .catch(err => {
        if (!live) return;
        setState({ status: err?.response?.status === 404 ? 'missing' : 'error', page: null });
      });
    return () => { live = false; };
  }, [slug, authLoading, isAdmin]);

  if (authLoading || (isAdmin && state.status === 'loading')) {
    return <div className="flex items-center justify-center min-h-[60vh]"><LoadingSpinner size="lg" /></div>;
  }
  if (!isAdmin || state.status === 'missing') return <NotFound />;

  const page = state.page;
  return (
    <div className="max-w-6xl mx-auto px-2 sm:px-4 py-3">
      <div className="flex flex-wrap items-baseline gap-x-3 mb-2 px-2 sm:px-0">
        <Link to="/admin/companies" className="text-sm text-accent hover:underline">← Company pages</Link>
        {page && (
          <span className="text-sm text-text-secondary">
            {page.title}
            {page.uploaded_at && <> · loaded {String(page.uploaded_at).slice(0, 16).replace('T', ' ')} UTC</>}
          </span>
        )}
      </div>
      {state.status === 'error' && <p className="text-text-secondary px-2">Could not load. Try again in a minute.</p>}
      {page && (
        <iframe
          title={page.title}
          srcDoc={page.html}
          sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox"
          allow="clipboard-write"
          referrerPolicy="no-referrer"
          className="w-full border border-border rounded-lg bg-white h-[calc(100dvh-200px)] md:h-[calc(100vh-120px)] min-h-[480px]"
        />
      )}
    </div>
  );
}
