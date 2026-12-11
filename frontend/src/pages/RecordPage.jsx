import { useEffect, useState } from 'react';
import { Lock, Fingerprint, Clock, ShieldCheck, PenLine, AlertTriangle, Code } from 'lucide-react';
import Footer from '../components/Footer';
import LoadingSpinner from '../components/LoadingSpinner';
import useSEO from '../hooks/useSEO';
import { getRecordStatus, API_BASE } from '../api';
import { formatDate } from '../utils/formatDate';

// Public page for the locked record: what is locked, since when, and every
// fix we made after locking. Numbers come from GET /api/record/status.

const n = v => (v ?? 0).toLocaleString('en-US');

function Stat({ value, label }) {
  return (
    <div className="card py-4 text-center">
      <div className="font-mono text-xl sm:text-2xl font-bold">{value}</div>
      <div className="text-xs text-muted mt-1">{label}</div>
    </div>
  );
}

function Step({ icon: Icon, title, children }) {
  return (
    <div className="card py-4">
      <div className="flex items-start gap-3">
        <Icon className="w-5 h-5 text-accent shrink-0 mt-0.5" />
        <div>
          <h3 className="font-semibold text-sm mb-1">{title}</h3>
          <p className="text-sm text-text-secondary leading-relaxed">{children}</p>
        </div>
      </div>
    </div>
  );
}

export default function RecordPage() {
  useSEO({
    title: 'Our Locked Record | Eidolum',
    description: 'Every call on Eidolum is locked once it is saved, so nobody, including us, can quietly change it. See what is locked and every fix we made.',
  });
  const [s, setS] = useState(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    getRecordStatus().then(setS).catch(() => setFailed(true));
  }, []);

  useEffect(() => {
    if (s && window.location.hash === '#fixes') {
      document.getElementById('fixes')?.scrollIntoView();
    }
  }, [s]);

  const since = s?.first_locked_at ? formatDate(s.first_locked_at) : null;
  const changedTotal = (s?.changed || 0) + (s?.deleted || 0);
  const unexplained = Math.max(0, changedTotal - (s?.explained || 0));

  return (
    <div>
      <div className="max-w-3xl mx-auto px-4 sm:px-6 py-10 sm:py-16">
        <section className="mb-10">
          <h1 className="font-bold text-2xl sm:text-3xl mb-3 flex items-center gap-2">
            <Lock className="w-6 h-6 text-accent" /> Our locked record
          </h1>
          <p className="text-text-secondary text-base leading-relaxed">
            Every call we track is locked once it is saved, so nobody, including us, can quietly change it later.
            If we ever fix a call, we list the fix on this page.
          </p>
        </section>

        {!s && !failed && <div className="flex justify-center py-10"><LoadingSpinner /></div>}
        {(failed || (s && !s.available)) && (
          <div className="card py-6 text-center text-sm text-text-secondary mb-10">
            The locked record is not available right now. Please check back soon.
          </div>
        )}

        {s?.available && (
          <>
            <section className="grid grid-cols-1 sm:grid-cols-3 gap-3 mb-12">
              <Stat value={n(s.calls_locked)} label="calls locked" />
              <Stat value={since || '—'} label="locking since" />
              <Stat value={s.verified_at ? formatDate(s.verified_at) : '—'} label="last full check" />
            </section>

            <section className="mb-12">
              <h2 className="font-bold text-xl sm:text-2xl mb-4" style={{ color: '#D4A843' }}>How it works</h2>
              <div className="space-y-3">
                <Step icon={Fingerprint} title="1. A fingerprint for every call">
                  We turn the parts that define a call (who said it, the stock, up or down, the price target,
                  the date, the time frame and the link to the source) into a short code. Change any of them
                  and the code changes.
                </Step>
                <Step icon={Clock} title="2. Sealed and stamped in public">
                  Every few hours we seal the new calls in groups. Each seal also covers every group before it.
                  The seal is then stamped with a public timestamp that is recorded in the Bitcoin blockchain,
                  so not even we can change or back-date it.
                </Step>
                <Step icon={ShieldCheck} title="3. Rechecked every day">
                  Every day we compare every locked call with what the site shows. Results and scores fill in
                  later on purpose, so they are not counted as changes.
                </Step>
              </div>
            </section>

            <section className="mb-12">
              <h2 className="font-bold text-xl sm:text-2xl mb-4" style={{ color: '#D4A843' }}>What this proves</h2>
              <p className="text-sm text-text-secondary leading-relaxed">
                It proves that no call has changed since {since || 'we started locking'} without us saying so on this page.
                It does not prove when older calls were first saved, because locking started on that date.
                For those, every call links to its original source (the video, post or report), so you can check
                the date yourself.
              </p>
            </section>

            <section id="fixes" className="mb-12 scroll-mt-20">
              <h2 className="font-bold text-xl sm:text-2xl mb-4" style={{ color: '#D4A843' }}>Fixes made after locking</h2>
              <p className="text-sm text-text-secondary mb-4">
                {changedTotal === 0
                  ? 'No locked call has changed.'
                  : `${n(changedTotal)} locked calls have changed since they were locked. Calls we fixed show a "Fixed" tag.`}
              </p>
              {s.broken_batches?.length > 0 && (
                <div className="card py-3 mb-3 flex items-start gap-2 text-sm text-negative">
                  <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                  <span>Our last check found a problem with {s.broken_batches.length} sealed group(s). We are looking into it.</span>
                </div>
              )}
              <div className="space-y-3">
                {(s.corrections || []).map(c => (
                  <div key={c.date + c.title} className="card py-4">
                    <div className="flex items-start gap-3">
                      <PenLine className="w-5 h-5 text-warning shrink-0 mt-0.5" />
                      <div>
                        <div className="text-xs text-muted mb-1">{formatDate(c.date)}</div>
                        <h3 className="font-semibold text-sm mb-1">{c.title}</h3>
                        <p className="text-sm text-text-secondary leading-relaxed">{c.what}</p>
                        {c.unchanged && <p className="text-sm text-text-secondary leading-relaxed mt-1">{c.unchanged}</p>}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
              {unexplained > 0 && (
                <p className="text-xs text-muted mt-3">
                  {n(unexplained)} more changed calls are not explained above yet. We are looking into them and will list them here.
                </p>
              )}
            </section>

            <section className="mb-8">
              <h2 className="font-bold text-lg mb-3 flex items-center gap-2"><Code className="w-4 h-4" /> Check it yourself</h2>
              <div className="card py-4 text-xs text-text-secondary space-y-2 leading-relaxed">
                <p>Check one call by its id (the id in our data feed):</p>
                <code className="block font-mono text-[11px] break-all text-text-primary">{API_BASE}/api/record/check/&lt;id&gt;</code>
                <p>Download the public timestamp proof for a sealed group (OpenTimestamps format):</p>
                <code className="block font-mono text-[11px] break-all text-text-primary">{API_BASE}/api/record/proof/{s.first_stamped_batch || 1}.ots</code>
                <p>{n(s.batches_stamped)} of {n(s.batches)} sealed groups are stamped so far.</p>
              </div>
            </section>
          </>
        )}
      </div>
      <Footer />
    </div>
  );
}
