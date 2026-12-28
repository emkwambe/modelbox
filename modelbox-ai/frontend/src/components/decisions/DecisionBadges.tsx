import { Badge } from '@/components/ui';
import type { Decision } from '@/types/decision';

import { row } from './styles';
import { standing } from './wording';

/** A decision's status, whether it blocks, and how it is settled. */
export default function DecisionBadges({ decision }: { decision: Decision }) {
  const settled = standing(decision);
  return (
    <div style={row}>
      <Badge tone="accent">{decision.status}</Badge>
      {decision.blocking && <Badge tone={decision.is_open ? 'breaking' : 'neutral'}>blocking</Badge>}
      {settled && <Badge tone={settled.tone}>{settled.text}</Badge>}
      {decision.status === 'decided' && decision.attestation_status === 'recorded' && (
        <Badge tone="preview">not yet confirmed by the person who decided</Badge>
      )}
      {decision.origin === 'ai' && <Badge>raised by ModelBox AI</Badge>}
    </div>
  );
}
