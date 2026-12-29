/**
 * What a validation report says, in one line: whether the structure is valid,
 * and how much was found beside that. A model whose structure is valid can
 * still have missing descriptions and other findings, and the line says both.
 */

import type { ValidationReport } from '@/types/schema';

const count = (n: number, one: string) => `${n} ${one}${n === 1 ? '' : 's'}`;

/** `Structure valid · 3 findings`, or `Structure not valid · 1 error, 3 findings`. */
export function validationHeadline({ is_valid, issues }: ValidationReport): string {
  const errors = issues.filter((i) => i.severity === 'error').length;
  const findings = count(issues.length - errors, 'finding');
  return is_valid ? `Structure valid · ${findings}` : `Structure not valid · ${count(errors, 'error')}, ${findings}`;
}
