# Rehearsal of the signed-receipt run (2026-12-01)

This pair is a rehearsal, not a pilot run. On 2026-12-01 11:09 (China time) the receipt tool, the daily
wrapper and the runner's key were deployed on the cloud host, and the wrapper was executed end to end with a
stub check program standing in for the real one, as if the date were 2026-12-14. The stub wrote the bundle
below (212 bytes, `run_id` `dry-run-20261201`); the wrapper then signed it with the runner's private key and
checked its own receipt.

- `a2a_readonly_2026-12-14.json`: the stub bundle. It contains no gateway data.
- `a2a_pilot_receipt_20261214.json`: the receipt, signed with the production key `186c8a1066086600`.

Readings from the deployment: wrapper run with default paths on 2026-12-01 skipped as outside the window
(exit 0); with the stub the wrapper produced both files and exited 0; the receipt verifies on the cloud, and
again on the laptop with the published key file from this repository, both through `ops/a2a_receipt.py` and
through a direct Ed25519 check that rebuilds the signed message without the tool.

Use this pair to try the one-line check from the repository root:

    python ops/a2a_receipt.py verify --receipt docs/evidence/a2a_pilot/rehearsal_20261201/a2a_pilot_receipt_20261214.json --bundle docs/evidence/a2a_pilot/rehearsal_20261201/a2a_readonly_2026-12-14.json --key docs/evidence/a2a_pilot/keys/a2a_pilot_ed25519_public.json

Expected output: `VALID: ok`. The daily audit skips this folder; only bundles at the top level of
`docs/evidence/a2a_pilot/` are pilot evidence.

Rollback on the cloud host, if ever needed: the previous wrapper is kept as
`/home/ubuntu/compass-ops/a2a_pilot_daily.sh.bak-20261201`; the pilot crontab line itself did not change.
