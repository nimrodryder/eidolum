import { useEffect, useState, useCallback } from 'react';
import { Mail, RefreshCw } from 'lucide-react';
import {
  adminInvestorStatus, adminInvestorBuild, adminInvestorPublish,
  adminInvestorPreview, adminInvestorTestSend, adminInvestorSend,
} from '../../api';

// Admin control room for the weekly investor email. Order of work:
//   1. Build a draft portfolio   2. Preview the email   3. Send a test to yourself
//   4. Publish the portfolio     5. Send to subscribers
// Nothing reaches a subscriber from here without the final confirm.
export default function InvestorEmailPanel({ showToast }) {
  const [status, setStatus] = useState(null);
  const [busy, setBusy] = useState('');
  const [preview, setPreview] = useState('');
  const [previewNote, setPreviewNote] = useState('');
  const [recipient, setRecipient] = useState('');

  const toast = (msg, kind = 'success') => (showToast ? showToast(msg, kind) : null);
  const load = useCallback(() => {
    adminInvestorStatus().then(setStatus).catch(() => setStatus({ ready: false, detail: 'Could not load status.' }));
  }, []);
  useEffect(() => { load(); }, [load]);

  const run = (name, fn) => {
    setBusy(name);
    return fn()
      .catch(err => toast(err?.response?.data?.detail || 'Action failed', 'error'))
      .finally(() => { setBusy(''); load(); });
  };

  const build = () => run('build', () => adminInvestorBuild().then(r => {
    if (!r.ok) return toast(`Could not build: ${r.reason}`, 'error');
    toast(r.data_fresh ? 'Draft portfolio built.' : 'Draft built, but the data is stale. See the warnings.');
  }));

  const showPreview = runId => run('preview', () => adminInvestorPreview(runId).then(html => {
    setPreview(html);
    setPreviewNote(runId ? `Preview with draft portfolio #${runId}` : 'Preview with the latest published portfolio');
  }));

  const publish = r => {
    const stale = !r.data_fresh;
    const question = stale
      ? 'This portfolio was built from STALE data. Publish it anyway? It becomes public on the scorecard.'
      : 'Publish this portfolio? It becomes public on the scorecard and goes into the next email.';
    if (!window.confirm(question)) return;
    run('publish', () => adminInvestorPublish(r.id, stale).then(res => {
      toast(res.ok ? 'Portfolio published.' : `Not published: ${res.reason}`, res.ok ? 'success' : 'error');
    }));
  };

  const testSend = () => {
    if (!recipient.trim()) return toast('Type the address to send the test to.', 'error');
    run('test', () => adminInvestorTestSend(recipient.trim()).then(() => toast('Test email sent.')));
  };

  const sendAll = () => {
    const n = status?.subscribers ?? 0;
    if (!window.confirm(`Send this week's email to all ${n} subscribers now? This cannot be undone.`)) return;
    run('send', () => adminInvestorSend().then(() => toast('Sending started. Refresh in a minute to see the result.')));
  };

  if (!status) return <div className="text-xs text-muted">Loading…</div>;
  if (!status.ready) {
    return (
      <div className="bg-surface border border-border rounded-xl p-4 text-sm">
        <div className="font-semibold mb-1">Investor email is not set up yet</div>
        <div className="text-text-secondary">{status.detail}</div>
      </div>
    );
  }

  const btn = 'text-xs border border-border rounded-lg px-3 py-1.5 disabled:opacity-50';
  return (
    <div className="space-y-4">
      <div className="bg-surface border border-border rounded-xl p-4">
        <div className="flex flex-wrap items-center gap-2 mb-3">
          <Mail className="w-4 h-4 text-accent" />
          <h2 className="text-sm font-semibold text-text-primary">Weekly investor email</h2>
          <span className="text-[10px] uppercase tracking-wider text-muted">
            autopilot: {status.mode} · {status.subscribers} subscribers
          </span>
          <button onClick={load} className={`ml-auto inline-flex items-center gap-1 text-accent ${btn}`}>
            <RefreshCw className="w-3 h-3" /> Refresh
          </button>
        </div>
        <div className="flex flex-wrap gap-2">
          <button onClick={build} disabled={!!busy} className={`${btn} text-accent`}>
            {busy === 'build' ? 'Building…' : '1. Build draft portfolio'}
          </button>
          <button onClick={() => showPreview(null)} disabled={!!busy} className={btn}>
            {busy === 'preview' ? 'Loading…' : '2. Preview this week’s email'}
          </button>
          <button onClick={sendAll} disabled={!!busy} className={`${btn} text-negative`}>
            5. Send to all subscribers
          </button>
        </div>
        <div className="flex flex-wrap gap-2 mt-3">
          <input value={recipient} onChange={e => setRecipient(e.target.value)} type="email"
            placeholder="address for the test email" aria-label="Test recipient"
            className="flex-1 min-w-[12rem] bg-background border border-border rounded-lg px-3 py-1.5 text-xs" />
          <button onClick={testSend} disabled={!!busy} className={btn}>
            {busy === 'test' ? 'Sending…' : '3. Send test to this address'}
          </button>
        </div>
      </div>

      <div className="bg-surface border border-border rounded-xl p-4">
        <h3 className="text-sm font-semibold mb-2">Portfolios</h3>
        {status.runs.length === 0 && <div className="text-xs text-muted">None yet. Build the first draft above.</div>}
        {status.runs.map(r => (
          <div key={r.id} className="py-2 border-b border-border last:border-b-0">
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className="font-mono">#{r.id}</span>
              <span>data as of {r.as_of_date}</span>
              <span className={`text-[10px] uppercase tracking-wider ${r.status === 'published' ? 'text-positive' : 'text-warning'}`}>
                {r.status}
              </span>
              {!r.data_fresh && <span className="text-[10px] uppercase tracking-wider text-negative">stale data</span>}
              <span className="ml-auto flex gap-2">
                <button onClick={() => showPreview(r.id)} disabled={!!busy} className={btn}>Preview</button>
                {r.status === 'draft' && (
                  <button onClick={() => publish(r)} disabled={!!busy} className={`${btn} text-accent`}>4. Publish</button>
                )}
              </span>
            </div>
            {(r.diagnostics?.problems || []).map(p => (
              <div key={p} className="text-xs text-negative mt-1">Warning: {p}</div>
            ))}
          </div>
        ))}
      </div>

      <div className="bg-surface border border-border rounded-xl p-4">
        <h3 className="text-sm font-semibold mb-2">Emails</h3>
        {status.issues.length === 0 && <div className="text-xs text-muted">No email has been prepared yet.</div>}
        {status.issues.map(i => (
          <div key={i.id} className="text-xs py-1 flex flex-wrap gap-2">
            <span>{i.issue_date}</span>
            <span className="text-text-secondary">{i.subject}</span>
            <span className="ml-auto">{i.sent_at ? `sent to ${i.recipients ?? 0}` : 'not sent'}</span>
          </div>
        ))}
      </div>

      {preview && (
        <div className="bg-surface border border-border rounded-xl p-4">
          <div className="text-xs text-muted mb-2">{previewNote}</div>
          <iframe title="Email preview" srcDoc={preview} sandbox=""
            className="w-full rounded-lg bg-white" style={{ height: '80vh', border: 0 }} />
        </div>
      )}
    </div>
  );
}
