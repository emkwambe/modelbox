/** Separation of duties, never shown without its three limits. */

import { DUTIES_LIMITS } from '@/lib/duties';
import { color, space, type } from '@/styles/tokens';

export default function DutiesLimits({ rule }: { rule: string }) {
  return (
    <section aria-label="Separation of duties" style={box}>
      <p style={{ margin: 0 }}>
        <strong>Separation of duties.</strong> {rule} Its limits:
      </p>
      <ul style={{ margin: 0, paddingLeft: space.lg, listStyle: 'disc' }}>
        {DUTIES_LIMITS.map((limit) => (
          <li key={limit}>{limit}</li>
        ))}
      </ul>
    </section>
  );
}

const box: React.CSSProperties = {
  display: 'flex',
  flexDirection: 'column',
  gap: space.xs,
  fontSize: type.uiSmall.size,
  lineHeight: type.uiSmall.lineHeight,
  color: color.neutral[600],
};
