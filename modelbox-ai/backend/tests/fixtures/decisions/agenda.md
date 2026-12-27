# Workshop agenda, open decisions: Riverbend_Core (merger)

- Exported: 2026-11-12T08:00:00Z
- ModelBox version: 9.9.9
- Workspace ID: 00000000-0000-4000-8000-0000000000d0
- Decisions: 3, blocking first, then oldest first

## 1. Which date closes a disputed charge?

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

## 2. Which system owns the customer record, per region?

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

## 3. What is a dormant account?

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

## Limits of separation of duties

- People are compared by account: one person with two unlinked accounts counts as two.
- Model sign-off is not subject to separation of duties.
- A single-operator exception exists: where nobody else in the workspace could settle a decision, the one approver may, and the act is recorded and labelled "not an independent sign-off".

Text that people entered is shown on one line. The JSON export carries it exactly as entered.
