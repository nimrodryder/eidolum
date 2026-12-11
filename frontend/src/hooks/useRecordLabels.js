import { useEffect, useRef, useState } from 'react';
import { getRecordLabels } from '../api';

/**
 * Locked-record labels for a list of rendered calls: ONE /record/labels
 * request per new page of ids (same pattern as useCommentCounts).
 * Returns { [predictionId]: 'locked' | 'corrected' }; ids that are not
 * locked yet (newer than the last seal) are simply absent.
 */
export default function useRecordLabels(ids) {
  const [labels, setLabels] = useState({});
  const requestedRef = useRef(new Set());
  const idsKey = (ids || []).filter(x => x != null).join(',');

  useEffect(() => {
    const list = idsKey ? idsKey.split(',') : [];
    const missing = list.filter(id => !requestedRef.current.has(id));
    if (missing.length === 0) return;
    missing.forEach(id => requestedRef.current.add(id));
    const chunks = [];
    for (let i = 0; i < missing.length; i += 200) chunks.push(missing.slice(i, i + 200));
    Promise.all(chunks.map(c => getRecordLabels(c).catch(() => ({ labels: {} }))))
      .then(results => {
        const merged = {};
        results.forEach(r => Object.assign(merged, r?.labels || {}));
        setLabels(prev => ({ ...prev, ...merged }));
      });
  }, [idsKey]);

  return labels;
}
