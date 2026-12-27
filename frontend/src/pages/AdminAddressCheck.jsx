import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import LoadingSpinner from '../components/LoadingSpinner';
import NotFound from './NotFound';
import { getClientAddress } from '../api';
import { useNoIndex } from './AdminCompanyPages';

// /admin/address-check, admin only. One look before changing
// RATE_LIMIT_IP_SOURCE on the API (backend/rate_limit.py).
//
// It asks /api/admin/client-address twice: once as is, and once with
// made-up X-Forwarded-For and X-Real-IP values. A source that still shows
// this browser's own address on the second call is set by our host and
// can't be faked by a caller; that is the safe one to switch to. It also
// shows the hourly read budget's busiest visitors this hour.

const FAKE_XFF = '203.0.113.77';
const FAKE_REAL = '198.51.100.23';
const SAFE_ORDER = ['xff-last', 'x-real-ip'];

export function addressVerdict(plain, faked) {
  const mine = plain?.candidates?.['xff-first'] || null;
  const keeps = src => !!mine
    && plain?.candidates?.[src] === mine
    && faked?.candidates?.[src] === mine;
  const fakeable = String(faked?.key_in_use || '').includes(FAKE_XFF);
  const safe = SAFE_ORDER.filter(keeps);
  return { mine, fakeable, safe, pick: safe[0] || null };
}

function fmtUtc(seconds) {
  if (!seconds) return '—';
  return new Date(seconds * 1000).toISOString().slice(0, 16).replace('T', ' ');
}

function Row({ label, value }) {
  return (
    <div className="flex justify-between gap-3 py-1 border-b border-border text-sm">
      <span className="text-text-secondary">{label}</span>
      <span className="font-mono text-text-primary break-all text-right">{value ?? '—'}</span>
    </div>
  );
}

export default function AdminAddressCheck() {
  const { user, isAuthenticated, loading: authLoading } = useAuth();
  const isAdmin = !!(isAuthenticated && user?.is_admin);
  const [state, setState] = useState({ status: 'loading' });
  useNoIndex(isAdmin);

  useEffect(() => {
    if (authLoading || !isAdmin) return;
    let live = true;
    // One after the other: the API client merges identical GETs in flight,
    // and the two differ only in headers.
    getClientAddress()
      .then(plain => getClientAddress({ 'X-Forwarded-For': FAKE_XFF, 'X-Real-IP': FAKE_REAL })
        .then(faked => ({ plain, faked })))
      .then(({ plain, faked }) => { if (live) setState({ status: 'ok', plain, faked }); })
      .catch(err => {
        if (live) setState({ status: err?.response?.status === 404 ? 'missing' : 'error' });
      });
    return () => { live = false; };
  }, [authLoading, isAdmin]);

  if (authLoading || (isAdmin && state.status === 'loading')) {
    return <div className="flex items-center justify-center min-h-[60vh]"><LoadingSpinner size="lg" /></div>;
  }
  if (!isAdmin || state.status === 'missing') return <NotFound />;

  if (state.status === 'error') {
    return (
      <div className="max-w-xl mx-auto px-4 py-6">
        <h1 className="text-xl font-bold text-accent mb-2">Address check</h1>
        <p className="text-text-secondary">Could not load. Try again in a minute.</p>
      </div>
    );
  }

  const { plain, faked } = state;
  const v = addressVerdict(plain, faked);
  const budget = plain.budget || {};
  const data = plain.data_budget || {};
  const calls = plain.calls_budget || {};
  const depth = plain.account_depth || {};
  const brake = depth.brake || {};

  return (
    <div className="max-w-xl mx-auto px-4 py-6">
      <Link to="/admin/companies" className="text-sm text-accent hover:underline">← Admin</Link>
      <h1 className="text-xl font-bold text-accent mt-2 mb-4">Address check</h1>

      <div className={`rounded-lg border p-4 mb-6 ${v.pick ? 'border-positive' : 'border-negative'}`}>
        <p className="font-semibold text-text-primary mb-1">
          {v.pick ? `Safe setting: RATE_LIMIT_IP_SOURCE=${v.pick}` : 'No safe setting found. Do not switch.'}
        </p>
        <p className="text-sm text-text-secondary">
          {v.fakeable
            ? 'Today a caller can pick its own address with a made-up header.'
            : 'Today a made-up header did not change the address used.'}
          {' '}Now in use: <span className="font-mono">{plain.source_in_use}</span>.
        </p>
        <p className="text-xs text-text-secondary mt-2">Send a screenshot of this page.</p>
      </div>

      <h2 className="font-semibold text-text-primary mb-1">This phone, as the API sees it</h2>
      <Row label="Normal request" value={v.mine} />
      {['xff-first', 'xff-last', 'x-real-ip'].map(src => (
        <Row key={src} label={`${src} (made-up headers sent)`} value={faked.candidates?.[src]} />
      ))}
      <Row label="Entries (normal / made-up)" value={`${plain.candidates?.xff_entries} / ${faked.candidates?.xff_entries}`} />

      <h2 className="font-semibold text-text-primary mt-6 mb-1">Hourly read budget</h2>
      <Row label="Mode" value={budget.mode} />
      <Row label="Requests per visitor per hour" value={budget.per_hour || 'off'} />
      <Row label="Visitors over it this hour" value={budget.visitors_over ?? budget.visitors_at_or_over} />
      {(budget.busiest_this_hour || []).map((b, i) => (
        <Row key={i} label={`Busiest #${i + 1}: ${b.who}${b.bot ? ` (${b.bot})` : ''}`} value={b.requests} />
      ))}

      {data.mode && (
        <>
          <h2 className="font-semibold text-text-primary mt-6 mb-1">Call data per visitor</h2>
          <p className="text-xs text-text-secondary mb-2">
            Megabytes of calls one address took this hour from expert lists, firm lists and single calls. One expert page is about 0.05 MB.
          </p>
          <Row label="Mode" value={data.mode} />
          <Row label="MB per visitor per hour" value={data.mb_per_hour || 'off'} />
          {(data.busiest_this_hour || []).map((b, i) => (
            <Row key={i} label={`Most data #${i + 1}: ${b.who}${b.bot ? ` (${b.bot})` : ''}`} value={`${b.data_mb} MB`} />
          ))}
        </>
      )}

      {(depth.anon_profile_rows > 0 || brake.bar > 0) && (
        <>
          <h2 className="font-semibold text-text-primary mt-6 mb-1">Older calls and deep reads</h2>
          <Row label="Calls without an account (per expert)" value={depth.anon_profile_rows || 'off'} />
          <Row label="Older calls per account per day (new accounts)"
               value={`${depth.account_daily_calls || 'off'} (${depth.account_new_daily_calls || 'same'}) · ${depth.account_mode}`} />
          <Row label="Deep reads this hour, this server part"
               value={`${brake.deep_this_hour ?? 0} (bar ${brake.bar || 'off'}) · brake ${brake.brake_on ? 'on' : 'off'} · ${brake.mode}`} />
        </>
      )}

      {calls.mode && calls.mode !== 'off' && (
        <>
          <h2 className="font-semibold text-text-primary mt-6 mb-1">Forecasts per visitor</h2>
          <p className="text-xs text-text-secondary mb-2">
            Forecasts one address received from expert lists, firm lists and single calls. An expert page shows 25.
          </p>
          <Row label="Mode" value={calls.mode} />
          <Row label="Per hour / per day" value={`${calls.per_hour || 'off'} / ${calls.per_day || 'off'}`} />
          {(calls.busiest || []).map((b, i) => (
            <Row key={i} label={`Most forecasts #${i + 1}: ${b.who}`} value={`${b.calls_hour} this hour · ${b.calls_today} today`} />
          ))}
        </>
      )}

      {budget.hours?.length > 0 && (
        <>
          <h2 className="font-semibold text-text-primary mt-6 mb-1">Last 24 hours</h2>
          <p className="text-xs text-text-secondary mb-2">
            {budget.hours_saved
              ? 'Hours are saved, so a server restart no longer clears them. An hour marked "restart" adds two parts (visitors may count twice).'
              : `Counting since ${fmtUtc(budget.counting_since)} UTC (each server restart starts it again).`}
            {' '}Busiest = the most requests one visitor made in that hour. Deep = requests past the first page of a list.
          </p>
          <div className="grid grid-cols-5 gap-x-2 text-xs text-text-secondary border-b border-border py-1">
            <span>Hour (UTC)</span><span className="text-right">Visitors</span>
            <span className="text-right">Busiest</span><span className="text-right">Deep</span>
            <span className="text-right">Over</span>
          </div>
          {budget.hours.map(h => (
            <div key={h.hour_start} className={`border-b border-border py-1 ${h.over || h.data_over || h.calls_over ? 'text-negative' : 'text-text-primary'}`}>
              <div className="grid grid-cols-5 gap-x-2 text-sm font-mono">
                <span>{fmtUtc(h.hour_start).slice(11)}{h.current ? ' now' : ''}</span>
                <span className="text-right">{h.visitors}</span>
                <span className="text-right">{h.busiest}</span>
                <span className="text-right">{h.deep ?? '—'}</span>
                <span className="text-right">{h.over}</span>
              </div>
              {(h.busiest_who || h.parts > 1 || h.bots > 0 || h.data_mb != null || h.calls != null) && (
                <div className="text-xs text-text-secondary font-mono break-all">
                  {[
                    h.busiest_who && `busiest ${h.busiest_who}${h.busiest_bot ? ` (${h.busiest_bot})` : ''}`,
                    h.requests != null && `${h.requests} requests`,
                    h.bots > 0 && `${h.bots} from crawlers`,
                    h.data_mb != null && `call data ${h.data_mb} MB, most ${h.busiest_data_mb} MB${h.busiest_data_who ? ` (${h.busiest_data_who})` : ''}`,
                    h.data_over > 0 && `${h.data_over} over data limit`,
                    h.calls != null && `${h.calls} forecasts, most ${h.busiest_calls}`,
                    h.calls_over > 0 && `${h.calls_over} over forecast limit`,
                    h.plugin_calls > 0 && `${h.plugin_calls} via plug-in`,
                    h.parts > 1 && 'restart',
                  ].filter(Boolean).join(' · ')}
                </div>
              )}
            </div>
          ))}
        </>
      )}
    </div>
  );
}
