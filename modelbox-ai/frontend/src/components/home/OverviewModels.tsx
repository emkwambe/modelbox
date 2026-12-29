/**
 * The workspace's models: whether each import matched its file, and what label
 * an export of it carries today, with the reason.
 */

import Link from 'next/link';

import { link, meta, stack, subheading } from '@/components/decisions/styles';
import { Badge, StatusText } from '@/components/ui';
import { color } from '@/styles/tokens';
import type { OverviewModel } from '@/types/overview';

/** The models listed here; the rest are on /models. */
export const MODELS_SHOWN = 10;

export default function OverviewModels({ models }: { models: readonly OverviewModel[] }) {
  return (
    <section aria-label="Models" style={stack}>
      <h2 style={subheading}>Models</h2>
      {models.length === 0 ? (
        <StatusText>No models in this workspace yet.</StatusText>
      ) : (
        // Reached by keyboard too, so that a narrow screen can be scrolled without a pointer.
        <div className="mb-table-box" role="group" aria-label="Models table" tabIndex={0}>
          <table className="mb-table" style={{ minWidth: 720 }}>
            <thead>
              <tr>
                {['Model', 'Dialect', 'Version', 'Import', 'Export label'].map((name) => (
                  <th key={name} scope="col">
                    {name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {models.slice(0, MODELS_SHOWN).map((m) => (
                <tr key={m.model_id}>
                  <td>
                    <Link href={`/canvas/${m.model_id}`} style={{ color: color.navy }}>
                      {m.title}
                    </Link>
                  </td>
                  <td>{m.dialect}</td>
                  <td>{m.version}</td>
                  <td>
                    {m.import_status ?? 'not imported from a file'}, {m.tables} {m.tables === 1 ? 'table' : 'tables'}
                  </td>
                  <td>
                    <Badge tone={m.export_final ? 'validated' : 'neutral'}>{m.export_final ? 'Final' : 'Draft'}</Badge>
                    <div style={meta}>{m.export_reason}</div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {models.length > MODELS_SHOWN && (
        <Link href="/models" style={link}>
          {models.length - MODELS_SHOWN} more models
        </Link>
      )}
    </section>
  );
}
