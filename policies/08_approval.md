# APR — Action Approval
Effective: 2026-01-01

## APR.1 Human approval
Every refund or shipment-changing operation requires an explicit approval click tied to the exact order, reason and amount. A text message is not an approval.

## APR.2 Idempotency
A unique approval idempotency key guards against repeated requests. The database also enforces one completed refund per order.

## APR.3 Changed request
If the customer changes the order or request after a proposal is made, invalidate the pending proposal and recompute eligibility before seeking fresh approval.
