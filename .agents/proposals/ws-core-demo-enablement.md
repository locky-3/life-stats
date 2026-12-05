# Demo auto mode and passive connectors

`Connector.is_configured` returns true for connectors with no required fields. The manual and webhook
connectors specify no fields, so using that predicate alone would disable demo mode on a fresh install,
even though there is no real source configured and token-authenticated push is disabled.

Specify that demo auto mode ignores manual entry and treats a passive PUSH connector as a configured
source when it has resolved settings, appears on the explicit allowlist, or (for the generic webhook)
has a webhook token. Configured PULL and STREAM connectors continue to count automatically. This
clarifies the core decision and lets docs describe the initial demo state without changing the
connector ABC, engine, or frontend models.

Core uses this interpretation for demo detection. Passive connectors retain their existing enablement
rules, including the general allowlist and push authentication.
