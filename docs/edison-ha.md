# Edison in Home Assistant

In Utility Bills → Configure → Edison · Manage accounts, select + Edison.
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
An access token alone cannot renew. Optional OAuth refresh requires a public
client registered with the Edison issuer and a grant issued to that client.
Leave both optional fields empty otherwise. On rejection or uncertain rotation,
reauthorize via Manage accounts. The website's credentials are not supported.
Real-account refresh is unverified.
