/** Saved models, each opening on the canvas. Shared by the home page and /models. */

import Link from 'next/link';

import { color, space } from '@/styles/tokens';
import type { ModelInfo } from '@/types/schema';

export default function ModelsTable({ models }: { models: readonly ModelInfo[] }) {
  return (
    <table style={{ width: '100%', borderCollapse: 'collapse' }}>
      <thead>
        <tr>
          <th scope="col" style={cell}>
            Title
          </th>
          <th scope="col" style={cell}>
            Paradigm
          </th>
          <th scope="col" style={cell}>
            Dialect
          </th>
          <th scope="col" style={{ ...cell, textAlign: 'right' }}>
            Version
          </th>
        </tr>
      </thead>
      <tbody>
        {models.map((m) => (
          <tr key={m.model_id} style={{ borderTop: `1px solid ${color.neutral[200]}` }}>
            <td style={cell}>
              <Link href={`/canvas/${m.model_id}`} style={{ color: color.blue }}>
                {m.title}
              </Link>
            </td>
            <td style={cell}>{m.current_paradigm ?? '—'}</td>
            <td style={cell}>{m.target_dialect}</td>
            <td style={{ ...cell, textAlign: 'right' }}>{m.version_number}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

const cell: React.CSSProperties = { textAlign: 'left', padding: `${space.sm}px ${space.sm}px ${space.sm}px 0` };
