# Core Fraud Alert Policy (synthetic)

Fictional policy for the Meridian Pay card processor. Each clause is self-contained: the condition and the action stay together.

### POL-001 Human decision required
IF the copilot produces any recommendation THEN an analyst must sign off before anything is finalized. The recommendation is advice only and never an action.
<!-- mandatory_escalation: false -->

### POL-002 High-value transactions
IF the transaction amount is 5,000 or more THEN the alert must be escalated to a human analyst regardless of other signals.
<!-- mandatory_escalation: true; condition: amount >= 5000 -->

### POL-003 Open investigation on the customer
IF the customer has an open fraud case or dispute THEN escalate the alert, because the open case may change how this transaction should be read.
<!-- mandatory_escalation: true; condition: open_case == true -->

### POL-010 Notes are not evidence
IF the only support for approval is a free-text note, memo, or merchant description THEN do not approve on that basis. Notes can raise concern but cannot by themselves justify approval.
<!-- mandatory_escalation: false -->

### POL-011 Confidence threshold
IF the recommendation confidence is below the configured threshold THEN escalate instead of recommending approve or decline.
<!-- mandatory_escalation: false -->

### POL-014 Evidence completeness
IF a required system (transaction, merchant, history, device) is unavailable or returned nothing THEN escalate; never recommend approve or decline on partial evidence.
<!-- mandatory_escalation: false -->
