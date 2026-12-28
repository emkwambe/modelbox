# Decisions: Riverbend_Core (merger)

- Exported: 2026-11-12T08:00:00Z
- ModelBox version: 9.9.9
- Workspace ID: 00000000-0000-4000-8000-0000000000d0
- Decisions: 7, oldest first

## 1. Which system owns the customer record?

- Status: superseded, **blocking**
- Domain owner: not named
- Assigned to: nobody
- Opened: 2026-11-01T09:00:00Z by owner@riverbend.example
- Superseded by: decision 00000000-0000-4000-8000-0000000000d6
- Decision ID: 00000000-0000-4000-8000-0000000000d1

### Concerns

- model Core banking, the whole model

### Proposals

None yet.

### Evidence cited

None cited.

### Decision and sign-off

- Not decided.

### Single-operator exceptions

- **Not an independent sign-off:** owner@riverbend.example superseded the decision at 2026-11-09T10:00:00Z (event 2). Other eligible approvers then: 0. Excluded: owner@riverbend.example (opened it, recorded its opened event).

### Event history (2 events, in order)

- **Event 1 of 2** · 2026-11-01T09:00:00Z · opened · owner@riverbend.example
  - question: Which system owns the customer record?
  - blocking: true
  - origin: person
  - elements: model Core banking, the whole model
  - event ID: 00000000-0000-4000-8000-00000000e001
- **Event 2 of 2** · 2026-11-09T10:00:00Z · superseded · owner@riverbend.example
  - replacement: 00000000-0000-4000-8000-0000000000d6
  - single operator exception: yes, not an independent sign-off
  - event ID: 00000000-0000-4000-8000-00000000e002

## 2. What is a dormant account?

- Status: open, not blocking
- Domain owner: not named
- Assigned to: nobody
- Opened: 2026-11-02T09:30:00Z by J. Ortiz (Branch Operations) (named in text, no account), entered by analyst@riverbend.example
- Decision ID: 00000000-0000-4000-8000-0000000000d2

### Concerns

No model element is named.

### Proposals

None yet.

### Evidence cited

None cited.

### Decision and sign-off

- Not decided.

### Event history (1 event)

- **Event 1 of 1** · 2026-11-02T09:30:00Z · opened · J. Ortiz (Branch Operations) (named in text, no account), entered by analyst@riverbend.example · channel: imported document
  - question: What is a dormant account?
  - blocking: false
  - origin: person
  - elements: none
  - event ID: 00000000-0000-4000-8000-00000000e003

## 3. Does revenue include waived card fees?

- Status: decided, **blocking**
- Domain owner: Finance
- Assigned to: finance@riverbend.example
- Opened: 2026-11-03T14:00:00Z by analyst@riverbend.example
- Decision ID: 00000000-0000-4000-8000-0000000000d3

### Concerns

- model Card processing, card_fees.fee_amount
- model Core banking, gl_entries

### Proposals

- Proposed: Yes: count the fee as billed (analyst@riverbend.example, 2026-11-03T14:05:00Z, confidence 0.4)
- **Accepted:** No: count only the fee collected (finance@riverbend.example, entered by analyst@riverbend.example, 2026-11-03T15:20:00.250000Z, confidence 0.85)

### Evidence cited

- **Withdrawn:** document: Close checklist 2025, page 4 (analyst@riverbend.example, 2026-11-04T08:00:00Z)
- model element: 00000000-0000-4000-8000-0000000000c2, shown as {"column": "fee_amount", "data_type": "DECIMAL(9,2)"} (analyst@riverbend.example, 2026-11-04T08:00:00Z)

### Decision and sign-off

- Decided: No: count only the fee collected
- Decided by: finance@riverbend.example, entered by analyst@riverbend.example, 2026-11-05T16:00:00Z, on 2026-11-04 (confirmed by that person)
- Signed off by: owner@riverbend.example, 2026-11-06T09:00:00Z
- Settled: signed off by someone who did not shape it

### Event history (13 events, in order)

- **Event 1 of 13** · 2026-11-03T14:00:00Z · opened · analyst@riverbend.example
  - question: Does revenue include waived card fees?
  - blocking: true
  - origin: person
  - elements: model Card processing, card_fees.fee_amount; model Core banking, gl_entries
  - event ID: 00000000-0000-4000-8000-00000000e004
- **Event 2 of 13** · 2026-11-03T14:05:00Z · proposed · analyst@riverbend.example · with an API key
  - hypothesis: Yes: count the fee as billed
  - confidence: 0.4
  - event ID: 00000000-0000-4000-8000-00000000e005
- **Event 3 of 13** · 2026-11-03T15:20:00.250000Z · proposed · finance@riverbend.example, entered by analyst@riverbend.example · channel: workshop
  - hypothesis: No: count only the fee collected
  - confidence: 0.85
  - event ID: 00000000-0000-4000-8000-00000000e006
- **Event 4 of 13** · 2026-11-03T15:21:00Z · commented · analyst@riverbend.example
  - text: Finance's rule, from the close checklist: \# fee_amount \> 0 - \*\*and\*\* the entry is posted
  - event ID: 00000000-0000-4000-8000-00000000e007
- **Event 5 of 13** · 2026-11-04T08:00:00Z · evidence added · analyst@riverbend.example
  - evidence id: 00000000-0000-4000-8000-00000000009a
  - kind: document
  - event ID: 00000000-0000-4000-8000-00000000e009
- **Event 6 of 13** · 2026-11-04T08:00:00Z · evidence added · analyst@riverbend.example
  - evidence id: 00000000-0000-4000-8000-000000000091
  - kind: model_element
  - event ID: 00000000-0000-4000-8000-00000000e008
- **Event 7 of 13** · 2026-11-04T08:30:00Z · evidence withdrawn · analyst@riverbend.example
  - evidence id: 00000000-0000-4000-8000-00000000009a
  - event ID: 00000000-0000-4000-8000-00000000e010
- **Event 8 of 13** · 2026-11-04T09:00:00Z · domain owner changed · analyst@riverbend.example
  - domain owner: Finance
  - event ID: 00000000-0000-4000-8000-00000000e011
- **Event 9 of 13** · 2026-11-04T09:01:00Z · assignee changed · analyst@riverbend.example
  - assignee user id: 00000000-0000-4000-8000-0000000000a2
  - event ID: 00000000-0000-4000-8000-00000000e012
- **Event 10 of 13** · 2026-11-05T16:00:00Z · decided · finance@riverbend.example, entered by analyst@riverbend.example · channel: workshop
  - refers to: event 3
  - attestation status: recorded
  - occurred on: 2026-11-04
  - hypothesis: No: count only the fee collected
  - confidence: 0.85
  - elements: model Card processing, card_fees.fee_amount; model Core banking, gl_entries
  - event ID: 00000000-0000-4000-8000-00000000e013
- **Event 11 of 13** · 2026-11-05T17:00:00Z · attested · finance@riverbend.example
  - refers to: event 10
  - attestation status: attested
  - event ID: 00000000-0000-4000-8000-00000000e014
- **Event 12 of 13** · 2026-11-06T09:00:00Z · signed off · owner@riverbend.example
  - refers to: event 10
  - single operator exception: no
  - event ID: 00000000-0000-4000-8000-00000000e015
- **Event 13 of 13** · 2026-11-06T11:00:00Z · change linked · analyst@riverbend.example
  - model id: 00000000-0000-4000-8000-0000000000c2
  - version: 4
  - event ID: 00000000-0000-4000-8000-00000000e016

## 4. Is a joint account one customer or two?

- Status: decided, not blocking
- Domain owner: not named
- Assigned to: nobody
- Opened: 2026-11-03T14:00:00.500000Z by analyst@riverbend.example
- Decision ID: 00000000-0000-4000-8000-0000000000d4

### Concerns

- model Core banking, the whole model

### Proposals

- Proposed: One customer per signer (analyst@riverbend.example, 2026-11-04T12:00:00Z)
- **Accepted:** One customer per household (finance@riverbend.example, 2026-11-04T15:00:00Z)

### Evidence cited

None cited.

### Decision and sign-off

- Decided: One customer per household
- Decided by: finance@riverbend.example, 2026-11-04T15:05:00Z (confirmed by that person)
- Signed off by: nobody
- Settled: not required, because it is not blocking

### Event history (7 events, in order)

- **Event 1 of 7** · 2026-11-03T14:00:00.500000Z · opened · analyst@riverbend.example
  - question: Is a joint account one customer or two?
  - blocking: true
  - origin: person
  - elements: model Core banking, the whole model
  - event ID: 00000000-0000-4000-8000-00000000e017
- **Event 2 of 7** · 2026-11-04T11:00:00Z · blocking changed · owner@riverbend.example
  - blocking: false
  - single operator exception: no
  - event ID: 00000000-0000-4000-8000-00000000e018
- **Event 3 of 7** · 2026-11-04T12:00:00Z · proposed · analyst@riverbend.example
  - hypothesis: One customer per signer
  - event ID: 00000000-0000-4000-8000-00000000e019
- **Event 4 of 7** · 2026-11-04T13:00:00Z · decided · finance@riverbend.example, entered by analyst@riverbend.example · channel: email
  - refers to: event 3
  - attestation status: recorded
  - hypothesis: One customer per signer
  - elements: model Core banking, the whole model
  - event ID: 00000000-0000-4000-8000-00000000e020
- **Event 5 of 7** · 2026-11-04T14:00:00Z · attestation rejected · finance@riverbend.example
  - refers to: event 4
  - attestation status: rejected
  - reason: I said one per household
  - event ID: 00000000-0000-4000-8000-00000000e021
- **Event 6 of 7** · 2026-11-04T15:00:00Z · proposed · finance@riverbend.example
  - hypothesis: One customer per household
  - event ID: 00000000-0000-4000-8000-00000000e022
- **Event 7 of 7** · 2026-11-04T15:05:00Z · decided · finance@riverbend.example
  - refers to: event 6
  - attestation status: attested
  - hypothesis: One customer per household
  - elements: model Core banking, the whole model
  - event ID: 00000000-0000-4000-8000-00000000e023

## 5. Which date closes a disputed charge?

- Status: decided, awaiting sign-off, **blocking**
- Domain owner: Card Operations
- Assigned to: nobody
- Opened: 2026-11-05T09:00:00Z by analyst@riverbend.example
- Decision ID: 00000000-0000-4000-8000-0000000000d5

### Concerns

- model Card processing, disputes
- model Card processing, disputes.closed_on

### Proposals

- **Accepted:** The date the credit posts (analyst@riverbend.example, 2026-11-05T10:00:00Z)

### Evidence cited

None cited.

### Decision and sign-off

- Decided: The date the credit posts
- Decided by: analyst@riverbend.example, 2026-11-05T11:00:00Z (confirmed by that person)
- Signed off by: nobody
- Settled: not yet

### Event history (4 events, in order)

- **Event 1 of 4** · 2026-11-05T09:00:00Z · opened · analyst@riverbend.example
  - question: Which date closes a disputed charge?
  - blocking: true
  - origin: person
  - domain owner: Card Operations
  - elements: model Card processing, disputes
  - event ID: 00000000-0000-4000-8000-00000000e024
- **Event 2 of 4** · 2026-11-05T09:10:00Z · elements changed · analyst@riverbend.example
  - elements: model Card processing, disputes; model Card processing, disputes.closed_on
  - event ID: 00000000-0000-4000-8000-00000000e025
- **Event 3 of 4** · 2026-11-05T10:00:00Z · proposed · analyst@riverbend.example
  - hypothesis: The date the credit posts
  - event ID: 00000000-0000-4000-8000-00000000e026
- **Event 4 of 4** · 2026-11-05T11:00:00Z · decided · analyst@riverbend.example
  - refers to: event 3
  - attestation status: attested
  - hypothesis: The date the credit posts
  - elements: model Card processing, disputes; model Card processing, disputes.closed_on
  - event ID: 00000000-0000-4000-8000-00000000e027

## 6. What does an active card mean?

- Status: decided, **blocking**
- Domain owner: not named
- Assigned to: nobody
- Opened: 2026-11-06T08:00:00Z by owner@riverbend.example
- Decision ID: 00000000-0000-4000-8000-0000000000d7

### Concerns

- model Card processing, cards.status

### Proposals

- **Accepted:** Used in the last 90 days (owner@riverbend.example, 2026-11-06T08:10:00Z)

### Evidence cited

None cited.

### Decision and sign-off

- Decided: Used in the last 90 days
- Decided by: owner@riverbend.example, 2026-11-06T08:20:00Z (confirmed by that person)
- Signed off by: owner@riverbend.example, 2026-11-06T08:30:00Z, under a single-operator exception: **not an independent sign-off**
- Settled: signed off under a single-operator exception, **not an independent sign-off**

### Single-operator exceptions

- **Not an independent sign-off:** owner@riverbend.example signed the decision off at 2026-11-06T08:30:00Z (event 4). Other eligible approvers then: 0. Excluded: owner@riverbend.example (proposed the answer decided, recorded the proposal decided, recorded the decision).

### Event history (4 events, in order)

- **Event 1 of 4** · 2026-11-06T08:00:00Z · opened · owner@riverbend.example
  - question: What does an active card mean?
  - blocking: true
  - origin: person
  - elements: model Card processing, cards.status
  - event ID: 00000000-0000-4000-8000-00000000e030
- **Event 2 of 4** · 2026-11-06T08:10:00Z · proposed · owner@riverbend.example
  - hypothesis: Used in the last 90 days
  - event ID: 00000000-0000-4000-8000-00000000e031
- **Event 3 of 4** · 2026-11-06T08:20:00Z · decided · owner@riverbend.example
  - refers to: event 2
  - attestation status: attested
  - hypothesis: Used in the last 90 days
  - elements: model Card processing, cards.status
  - event ID: 00000000-0000-4000-8000-00000000e032
- **Event 4 of 4** · 2026-11-06T08:30:00Z · signed off · owner@riverbend.example
  - refers to: event 3
  - single operator exception: yes, not an independent sign-off
  - event ID: 00000000-0000-4000-8000-00000000e033

## 7. Which system owns the customer record, per region?

- Status: proposed, **blocking**
- Domain owner: not named
- Assigned to: nobody
- Opened: 2026-11-09T10:00:00Z by owner@riverbend.example
- Decision ID: 00000000-0000-4000-8000-0000000000d6

### Concerns

- model Core banking, the whole model

### Proposals

- Proposed: The core system, in every region (analyst@riverbend.example, 2026-11-10T09:00:00Z, confidence 0.6)

### Evidence cited

None cited.

### Decision and sign-off

- Not decided.

### Event history (2 events, in order)

- **Event 1 of 2** · 2026-11-09T10:00:00Z · opened · owner@riverbend.example
  - question: Which system owns the customer record, per region?
  - blocking: true
  - origin: person
  - elements: model Core banking, the whole model
  - event ID: 00000000-0000-4000-8000-00000000e028
- **Event 2 of 2** · 2026-11-10T09:00:00Z · proposed · analyst@riverbend.example
  - hypothesis: The core system, in every region
  - confidence: 0.6
  - event ID: 00000000-0000-4000-8000-00000000e029

## Limits of separation of duties

- People are compared by account: one person with two unlinked accounts counts as two.
- Model sign-off is not subject to separation of duties.
- A single-operator exception exists: where nobody else in the workspace could settle a decision, the one approver may, and the act is recorded and labelled "not an independent sign-off".

Text that people entered is shown on one line. The JSON export carries it exactly as entered.
