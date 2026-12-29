'use client';

/**
 * ValidationPanel: what the validator found, in a bar under the canvas (FR-2.3).
 *
 * The bar has a place of its own rather than floating over the canvas, where
 * it covered tables and the zoom controls and was covered by the column
 * editor. It opens to the list, which scrolls inside it; a structure that is
 * not valid opens it unasked, except on a phone. A finding selects and centres its table.
 */

import { useState } from 'react';
import { useReactFlow } from '@xyflow/react';

import { Badge, Button } from '@/components/ui';
import { validationHeadline } from '@/lib/findings';
import { useCanvasStore } from '@/store/canvasStore';
import { color, semantic, space, type } from '@/styles/tokens';

/** Solid pills, white on the on-light tone. A severity with no tone is grey. */
const SEVERITY_TONE = { error: 'breaking', warning: 'preview' } as const;

const toneOf = (severity: string) => SEVERITY_TONE[severity as keyof typeof SEVERITY_TONE] ?? 'neutral';

export default function ValidationPanel() {
  const validation = useCanvasStore((s) => s.validation);
  const validating = useCanvasStore((s) => s.validating);
  const validateModel = useCanvasStore((s) => s.validateModel);
  const modelId = useCanvasStore((s) => s.modelId);
  const nodes = useCanvasStore((s) => s.nodes);
  const selectNode = useCanvasStore((s) => s.selectNode);
  const reactFlow = useReactFlow();
  /** What the reader chose; until then the report decides. */
  const [chosen, setChosen] = useState<boolean | null>(null);

  if (!validation) return null;

  const { is_valid: isValid, issues } = validation;
  // On a phone the list would take the drawing's room, so there it waits to be asked for.
  const narrow = window.matchMedia('(max-width: 900px)').matches;
  const open = issues.length > 0 && (chosen ?? (!isValid && !narrow));

  function focusEntity(entityName: string) {
    selectNode(entityName);
    const node = nodes.find((n) => n.id === entityName);
    if (node) {
      reactFlow.setCenter(node.position.x + 120, node.position.y + 90, {
        zoom: 1.2,
        duration: 400,
      });
    }
  }

  return (
    <section aria-label="Validation" className="mb-page" style={panel}>
      <div style={bar}>
        <strong style={{ color: isValid ? semantic.validated.onLight : semantic.breaking.onLight }}>
          {validationHeadline(validation)}
        </strong>
        <div style={{ display: 'flex', gap: space.sm }}>
          {issues.length > 0 && (
            <Button size="sm" aria-expanded={open} onClick={() => setChosen(!open)}>
              {open ? 'Hide findings' : 'Show findings'}
            </Button>
          )}
          <Button size="sm" loading={validating} disabled={!modelId} onClick={() => void validateModel()}>
            {validating ? 'Checking…' : 'Re-validate'}
          </Button>
        </div>
      </div>
      {open && (
        <ul aria-label="Findings" style={list}>
          {issues.map((issue, idx) => {
            const target = issue.entities[0];
            const pill = (
              <Badge variant="solid" tone={toneOf(issue.severity)}>
                {issue.code}
              </Badge>
            );
            return (
              <li key={`${issue.code}-${idx}`} style={{ borderTop: `1px solid ${color.neutral[100]}` }}>
                {target ? (
                  <button type="button" onClick={() => focusEntity(target)} style={{ ...finding, cursor: 'pointer' }}>
                    {pill}
                    <span>{issue.message}</span>
                  </button>
                ) : (
                  <div style={finding}>
                    {pill}
                    <span>{issue.message}</span>
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

const panel: React.CSSProperties = {
  flexShrink: 0,
  maxHeight: '40%',
  display: 'flex',
  flexDirection: 'column',
  background: color.white,
  borderTop: `1px solid ${color.neutral[200]}`,
  fontSize: type.uiSmall.size,
};

const bar: React.CSSProperties = {
  display: 'flex',
  flexWrap: 'wrap',
  alignItems: 'center',
  justifyContent: 'space-between',
  gap: space.sm,
  padding: `${space.sm}px ${space.md}px`,
};

const list: React.CSSProperties = { listStyle: 'none', margin: 0, padding: 0, overflowY: 'auto', minHeight: 0 };

const finding: React.CSSProperties = {
  display: 'flex',
  flexWrap: 'wrap',
  alignItems: 'baseline',
  gap: space.sm,
  width: '100%',
  padding: `${space.xs}px ${space.md}px`,
  border: 'none',
  background: 'transparent',
  color: color.neutral[700],
  font: 'inherit',
  textAlign: 'left',
};
