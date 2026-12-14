import { ExternalLink, Play } from 'lucide-react';
import { getProofLink } from '../utils/proofLink';

// Small always-visible link to where the call was made (video at the right
// second, the post, or the article). Renders nothing when we have no link
// that shows this exact call. Clicks don't toggle the row it sits in.
export default function SourceLink({ prediction, className = '' }) {
  const link = getProofLink(prediction);
  if (!link) return null;
  const Icon = link.kind === 'youtube' ? Play : ExternalLink;
  return (
    <a
      href={link.href}
      target="_blank"
      rel="noopener noreferrer"
      onClick={e => e.stopPropagation()}
      className={`inline-flex items-center gap-1 text-[11px] text-accent hover:underline whitespace-nowrap ${className}`}
      title="Open where this call was made"
    >
      <Icon className="w-3 h-3" aria-hidden="true" />
      {link.label}
    </a>
  );
}
