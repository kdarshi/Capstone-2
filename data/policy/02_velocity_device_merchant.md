# Velocity, Device and Merchant Signals (synthetic)

### POL-004 Card-testing velocity
IF five or more card transactions occur within 60 minutes, especially small amounts at a high-risk merchant, THEN treat the pattern as card testing and recommend decline unless the customer has verified the activity.
<!-- mandatory_escalation: false -->

### POL-005 Geographic mismatch
IF the transaction country differs from the customer's usual country AND the amount is large relative to the customer's typical spend THEN raise risk; recommend decline when the merchant is also high risk or the device is unfamiliar.
<!-- mandatory_escalation: false -->

### POL-006 New device
IF the device has never been associated with the customer THEN require verification: escalate when other signals are clean, decline when the device is also linked to many accounts or carries risk flags.
<!-- mandatory_escalation: false -->

### POL-007 Shared device
IF a device is linked to four or more accounts or carries emulator or VPN flags THEN treat it as a likely account-takeover or testing farm and raise risk sharply.
<!-- mandatory_escalation: false -->

### POL-008 High-risk merchant
IF the merchant risk score is 80 or higher THEN raise risk; recommend decline when combined with velocity or an unfamiliar device.
<!-- mandatory_escalation: false -->

### POL-009 Recent confirmed fraud
IF the customer had a confirmed fraud case in the last 90 days THEN raise scrutiny on new-device and unusual-amount activity.
<!-- mandatory_escalation: false -->

### POL-016 Low-risk approval
IF the merchant risk is below 30 AND the amount is within about twice the customer's typical spend AND the device is known AND the country is usual THEN approval is acceptable.
<!-- mandatory_escalation: false -->

### POL-017 Genuine travel
IF the transaction is in a foreign country AND the device is known to the customer AND the customer spent in that country in the previous seven days THEN treat the geography as explained and approval is acceptable.
<!-- mandatory_escalation: false -->
