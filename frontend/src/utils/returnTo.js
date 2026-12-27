// Where to send a visitor after sign-in. Set just before leaving for the
// sign-in page (for example by the "sign in to see older calls" line), read
// once by the sign-in pages. Only same-site paths are kept.
const KEY = 'eidolum_return_to';

function safe(path) {
  return typeof path === 'string' && path.startsWith('/') && !path.startsWith('//') && !path.startsWith('/\\');
}

export function setReturnTo(path) {
  try { if (safe(path)) sessionStorage.setItem(KEY, path); } catch { /* storage off */ }
}

export function takeReturnTo(fallback = '/') {
  try {
    const path = sessionStorage.getItem(KEY);
    sessionStorage.removeItem(KEY);
    return safe(path) ? path : fallback;
  } catch {
    return fallback;
  }
}
