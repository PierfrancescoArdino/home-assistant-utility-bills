# Edison in Home Assistant

In Utility Bills → Configure → Edison · Accounts and supplies, select an existing account or add another.
Use a valid access token for your account, without the Bearer prefix.
Select individual contracts and map new supply points to properties.
A zero reimbursement share means no reimbursement. Existing mappings remain unchanged.
Confirm to save and start. Disconnect removes credentials but keeps history and supply rules.

The initial range defaults to 90 days. The account follows the ledger's 15-minute
schedule, with up to 25 new documents per pass. The connector checks the contract
list, reads history only for selected active registry entries, downloads summary
PDFs and checks supply point, number and amount. Unverified documents are held
for manual review. Payment and reimbursement are never inferred from one another.
Configured Drive rules apply. This flow does not import meter measurements.

Credentials are stored separately in private local HA storage, not encrypted by
this component. Protect backups. Disconnect before uninstalling.
For portal renewal, enter the access token, refresh token and matching client ID
from the latest private state of the local probe, then enable automatic renewal
via the Edison portal. Keep that state local. Stop renewing this grant in Chrome
or with the probe once Home Assistant takes over. Each successful response
replaces the preceding refresh token. The next poll renews after expiration and
exposes the time of successful renewal in source health after synchronization.
On rejection or uncertain rotation, reconnect the existing account.
Portal renewal is optional. If the toggle is off, paired credentials use the
registered-client issuer flow. An access token alone supports manual renewal.
