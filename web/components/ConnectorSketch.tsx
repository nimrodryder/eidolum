// A line drawing of Claude's "Add custom connector" box, filled in for
// Eidolum. A drawing, not a screenshot: it shows which two fields matter and
// stays right when Claude changes its colours. Ink only (currentColor).
export function ConnectorSketch({ url }: { url: string }) {
  return (
    <svg
      viewBox="0 0 400 236"
      role="img"
      aria-label={`Drawing of the Add custom connector box: Name Eidolum, address ${url}, and the Add button`}
      className="h-auto w-full max-w-md text-ink"
    >
      <g fill="none" stroke="currentColor">
        <rect x="1" y="1" width="398" height="234" rx="4" strokeWidth="2" />
        <rect x="20" y="76" width="360" height="34" rx="4" strokeWidth="1.5" />
        <rect x="20" y="142" width="360" height="34" rx="4" strokeWidth="1.5" />
      </g>
      <g fill="currentColor" fontFamily="inherit">
        <text x="20" y="36" fontSize="18" fontWeight="800">
          Add custom connector
        </text>
        <text x="20" y="66" fontSize="16">Name</text>
        <text x="32" y="99" fontSize="18" fontWeight="600">Eidolum</text>
        <text x="20" y="132" fontSize="16">MCP server URL</text>
        <text x="30" y="165" fontSize="15.5" fontWeight="600">{url}</text>
        <rect x="300" y="190" width="80" height="34" rx="4" />
      </g>
      <text x="340" y="212" fontSize="17" fontWeight="800" textAnchor="middle" className="fill-page">
        Add
      </text>
    </svg>
  );
}
