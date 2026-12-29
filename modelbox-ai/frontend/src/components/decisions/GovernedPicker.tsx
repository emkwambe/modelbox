'use client';

/**
 * What a question is about: one model, and if wanted one of its tables and one
 * of that table's columns. The choices are read from the saved model, so a
 * question cannot be opened about a table that is not there.
 */

import { useCallback } from 'react';

import { Button, Field, Select, StatusText } from '@/components/ui';
import { getModel } from '@/lib/api';
import { useLoaded } from '@/lib/useLoaded';
import { color, radius, space } from '@/styles/tokens';
import type { GovernedElement } from '@/types/decision';
import type { ModelInfo } from '@/types/schema';

/** One picker's state: an empty string is a choice not made. */
export interface Choice {
  model: string;
  table: string;
  column: string;
}

export const NOTHING: Choice = { model: '', table: '', column: '' };

/** The choices that name a model, each once, as the request states them. */
export function governed(choices: readonly Choice[]): GovernedElement[] {
  const distinct = new Map(
    choices.filter((c) => c.model).map((c) => [JSON.stringify([c.model, c.table, c.column]), c]),
  );
  return [...distinct.values()].map((c) => ({
    model_id: c.model,
    entity_name: c.table || null,
    column_name: c.column || null,
  }));
}

interface GovernedPickerProps {
  /** From 1. It names the group. */
  position: number;
  models: readonly ModelInfo[];
  choice: Choice;
  onChange: (choice: Choice) => void;
  onRemove?: () => void;
}

export default function GovernedPicker({ position, models, choice, onChange, onRemove }: GovernedPickerProps) {
  const chosen = choice.model;
  const [model] = useLoaded(useCallback(() => (chosen ? getModel(chosen) : Promise.resolve(null)), [chosen]));
  const tables = (model.state === 'ready' && model.value?.entities) || [];
  const columns = tables.find((t) => t.entity_name === choice.table)?.columns ?? [];

  return (
    <fieldset style={group}>
      <legend style={{ padding: `0 ${space.xs}px` }}>Governs {position}</legend>
      <Field label="Model">
        <Select value={chosen} onChange={(e) => onChange({ ...NOTHING, model: e.target.value })}>
          <option value="">No model</option>
          {models.map((m) => (
            <option key={m.model_id} value={m.model_id}>
              {m.title}
            </option>
          ))}
        </Select>
      </Field>
      <Field label="Table">
        <Select
          value={choice.table}
          disabled={tables.length === 0}
          onChange={(e) => onChange({ ...choice, table: e.target.value, column: '' })}
        >
          <option value="">The whole model</option>
          {tables.map((t) => (
            <option key={t.entity_name} value={t.entity_name}>
              {t.entity_name}
            </option>
          ))}
        </Select>
      </Field>
      <Field label="Column">
        <Select
          value={choice.column}
          disabled={columns.length === 0}
          onChange={(e) => onChange({ ...choice, column: e.target.value })}
        >
          <option value="">The whole table</option>
          {columns.map((c) => (
            <option key={c.name} value={c.name}>
              {c.name}
            </option>
          ))}
        </Select>
      </Field>
      {onRemove && (
        <div>
          <Button size="sm" onClick={onRemove} aria-label={`Remove governs ${position}`}>
            Remove
          </Button>
        </div>
      )}
      {model.state === 'failed' && (
        <StatusText tone="breaking">The model&apos;s tables could not be read. {model.message}</StatusText>
      )}
    </fieldset>
  );
}

const group: React.CSSProperties = {
  display: 'grid',
  gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))',
  gap: space.md,
  alignItems: 'end',
  minWidth: 0,
  margin: 0,
  padding: space.md,
  border: `1px solid ${color.neutral[200]}`,
  borderRadius: radius.lg,
};
