# Signing key for the A2A pilot receipts

From 2026-12-14 every daily evidence bundle in this folder (`a2a_readonly_YYYY-MM-DD.json`) is
accompanied by a receipt (`a2a_pilot_receipt_YYYYMMDD.json`): an Ed25519 signature made by the cloud
runner that performed the check. The private key never leaves that machine.

- Published key: `a2a_pilot_ed25519_public.json` in this folder. It carries the raw 32-byte public key
  as hex, its fingerprint (`key_id`, the first 16 hex digits of the key's SHA-256), a PEM copy and the
  creation date. The runner's key pair was generated on the cloud host on 2026-12-01 11:07 (China time);
  its `key_id` is `186c8a1066086600` and the private key file there is readable by its owner only.
- Tool: `ops/a2a_receipt.py` (commands `keygen`, `sign`, `verify`). The module docstring states exactly
  which bytes are signed, so the check can be repeated with any Ed25519 library.
- One-line check, from the repository root:

      python ops/a2a_receipt.py verify --receipt docs/evidence/a2a_pilot/a2a_pilot_receipt_20261214.json --bundle docs/evidence/a2a_pilot/a2a_readonly_2026-12-14.json --key docs/evidence/a2a_pilot/keys/a2a_pilot_ed25519_public.json

  Exit code 0 means the bundle is byte-identical to the signed one and the signature is the published
  key's; 1 means something does not match and the reason is printed. Before the first real receipt exists,
  the same command works on the rehearsal pair in `../rehearsal_20261201/`.

Bundles from the first week (12/07–12/13) carry no receipt by design. If the key ever has to be
replaced, a new key file with a new `key_id` is added here and the old one stays, so earlier receipts
remain verifiable.
