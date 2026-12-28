/**
 * What separation of duties does not do, in the words every decision export
 * uses (`decision_export.LIMITS`); `test_screen_actions.py` holds the two
 * equal. Shown wherever the rule is mentioned.
 */

/** What an act under a single-operator exception is called, everywhere. */
export const NOT_INDEPENDENT = 'not an independent sign-off';

export const DUTIES_LIMITS = [
  'People are compared by account: one person with two unlinked accounts counts as two.',
  'Model sign-off is not subject to separation of duties.',
  `A single-operator exception exists: where nobody else in the workspace could settle a decision, the one approver may, and the act is recorded and labelled "${NOT_INDEPENDENT}".`,
] as const;
