/** A decision's record, in words. Reads what the server says; decides nothing. */

import type { BadgeTone } from '@/components/ui';
import { NOT_INDEPENDENT } from '@/lib/duties';
import type { Decision, DecisionElement, DecisionEvent } from '@/types/decision';

/** How a decision stands beyond its status: settled, by whom, or waiting for what. */
export function standing(d: Decision): { text: string; tone: BadgeTone } | null {
  if (d.settled_by === 'sign_off') return { text: 'signed off', tone: 'validated' };
  if (d.settled_by === 'attestation') return { text: 'settled by the person who decided', tone: 'validated' };
  if (d.settled_by === 'single_operator_exception') return { text: NOT_INDEPENDENT, tone: 'preview' };
  if (d.status !== 'decided') return null;
  return d.blocking ? { text: 'awaiting sign-off', tone: 'breaking' } : { text: 'not signed off', tone: 'neutral' };
}

export function elementLabel(e: DecisionElement): string {
  if (e.relationship_ref) return e.relationship_ref;
  if (!e.entity_name) return 'the whole model';
  return e.column_name ? `${e.entity_name}.${e.column_name}` : e.entity_name;
}

/** The canvas, at the table and column if there is one. */
export function canvasHref(modelId: string, entity?: string | null, column?: string | null): string {
  if (!entity) return `/canvas/${modelId}`;
  const at = new URLSearchParams({ table: entity, ...(column ? { column } : {}) });
  return `/canvas/${modelId}?${at.toString()}`;
}

/** Who said it, and who entered it when that was someone else. */
export function whoSaid(e: DecisionEvent): string {
  const actor = e.actor_kind === 'ai' ? 'ModelBox AI' : (e.actor_email ?? e.actor_name ?? 'someone unnamed');
  const own = e.actor_kind === 'person' && e.actor_user_id === e.recorder_user_id;
  const entered = own ? '' : `, entered by ${e.recorder_email}`;
  const channel = e.channel === 'portal' ? '' : `, by ${e.channel.replace(/_/g, ' ')}`;
  return `${actor}${channel}${entered}${e.credential === 'api_key' ? ', through an API key' : ''}`;
}

const text = (value: unknown): string => (typeof value === 'string' ? value : '');

/** What an event records: a title, and the words entered with it if any. */
export function eventText(e: DecisionEvent): { title: string; detail?: string } {
  const p = e.payload;
  const exception = p.single_operator_exception === true ? ` under a single-operator exception: ${NOT_INDEPENDENT}` : '';
  switch (e.kind) {
    case 'opened':
      return { title: p.blocking ? 'Opened, blocking' : 'Opened', detail: text(p.question) };
    case 'proposed':
      return {
        title: typeof p.confidence === 'number' ? `Proposed, confidence ${p.confidence.toFixed(2)}` : 'Proposed',
        detail: text(p.hypothesis),
      };
    case 'commented':
      return { title: 'Commented', detail: text(p.text) };
    case 'decided':
      return { title: e.occurred_on ? `Decided on ${e.occurred_on}` : 'Decided', detail: text(p.hypothesis) };
    case 'attested':
      return { title: 'Confirmed by the person who decided' };
    case 'attestation_rejected':
      return { title: 'Rejected by the person recorded as deciding', detail: text(p.reason) };
    case 'signed_off':
      return { title: `Signed off${exception}` };
    case 'blocking_changed':
      return { title: `${p.blocking ? 'Made blocking' : 'Blocking turned off'}${exception}` };
    case 'assignee_changed':
      return { title: p.assignee_user_id ? 'Assigned to a member' : 'Assigned to nobody' };
    case 'domain_owner_changed':
      return p.domain_owner
        ? { title: 'Domain owner named', detail: text(p.domain_owner) }
        : { title: 'Domain owner cleared' };
    case 'elements_changed':
      return { title: `Governed elements changed${exception}` };
    case 'evidence_added':
      return { title: `Evidence cited: ${text(p.kind).replace(/_/g, ' ')}` };
    case 'evidence_withdrawn':
      return { title: 'Evidence withdrawn' };
    case 'change_linked':
      return { title: `Change landed in model version ${String(p.version)}` };
    case 'superseded':
      return { title: `Superseded by another decision${exception}` };
    default:
      return { title: e.kind.replace(/_/g, ' ') };
  }
}
