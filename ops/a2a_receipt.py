#!/usr/bin/env python3
"""Ed25519 receipts for the A2A-X402 #198 pilot evidence bundles (week 2, from 2026-12-14).

A receipt ties one evidence bundle (the JSON written by ops/a2a_readonly_check.py) to the key that
signed it, so a third party can check two things without trusting us: the bundle is byte-identical to
the one that was signed, and it was signed by the holder of the published key.

What is signed. The message is the ASCII bytes of one JSON object with keys sorted, no whitespace and
all non-ASCII escaped, i.e. json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True),
with exactly these fields:
  bundle           file name of the evidence bundle as signed
  bundle_sha256    SHA-256 hex of the bundle file bytes
  key_id           first 16 hex digits of SHA-256 over the raw 32-byte public key
  program_sha256   taken from the bundle (hash of the check program that produced it)
  program_version  taken from the bundle
  run_id           taken from the bundle
  schema           "nautilus-compass.a2a-pilot-receipt/1"
  signed_at        UTC time of signing, "YYYY-MM-DDTHH:MM:SSZ"
  signer           "nautilus-compass cloud runner"
  verdict          taken from the bundle (summary.verdict)
The receipt file carries those ten fields plus three that are not part of the message by definition:
public_key (raw 32-byte key, hex), signature (64 bytes, base64) and verify_command. Verification
rebuilds every statement field from the bundle itself except signed_at and signer, which the
signature covers, and rejects receipts with any other field.

To verify without this script: rebuild the message as above from the receipt (dropping public_key,
signature, verify_command), then check the base64 signature with an Ed25519 verifier against the hex
public key, for example in Node
  crypto.verify(null, Buffer.from(message), Buffer.from(public_key_hex, "hex"), Buffer.from(signature_b64, "base64"))
and in Python with cryptography.hazmat.primitives.asymmetric.ed25519 (see verify_bytes below).

Commands: keygen, sign, verify. Exit codes: 0 done or valid, 1 refused or invalid, 2 I/O or usage
error. Needs the "cryptography" package.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

try:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519
except ImportError as exc:  # pragma: no cover
    raise SystemExit("ops/a2a_receipt.py needs the 'cryptography' package (pip install cryptography)") from exc

VERSION, SCHEMA, KEY_SCHEMA = "1.0.0", "nautilus-compass.a2a-pilot-receipt/1", "nautilus-compass.a2a-pilot-key/1"
SIGNER = "nautilus-compass cloud runner"
PRIVATE_NAME, PUBLIC_NAME = "a2a_pilot_ed25519_private.pem", "a2a_pilot_ed25519_public.json"
PUBLIC_KEY_REPO_PATH = "docs/evidence/a2a_pilot/keys/" + PUBLIC_NAME
# 2026-12-15: the first signed receipts named the receipt and the bundle by bare file name, so the line
# printed inside them did not run as written. It is now written to run verbatim from the root of the
# repository that publishes them. verify_command is not part of the signed statement, so receipts
# signed before this change still verify.
PUBLISHED_DIR = "docs/evidence/a2a_pilot"
VERIFY_COMMAND = ("python ops/a2a_receipt.py verify --receipt " + PUBLISHED_DIR + "/{receipt} --bundle "
                  + PUBLISHED_DIR + "/{bundle} --key " + PUBLIC_KEY_REPO_PATH)
BUNDLE_NAME = re.compile(r"^a2a_readonly_(\d{4})-(\d{2})-(\d{2})\.json$")
STATEMENT_KEYS = ("bundle", "bundle_sha256", "key_id", "program_sha256", "program_version", "run_id",
                  "schema", "signed_at", "signer", "verdict")
RECEIPT_KEYS = STATEMENT_KEYS + ("public_key", "signature", "verify_command")
BUNDLE_FIELDS = ("run_id", "program_sha256", "program_version")


class ReceiptError(Exception):
    """Refused input: not a signable bundle, not a well-formed receipt, key or receipt already present."""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def key_id(public_raw: bytes) -> str:
    return hashlib.sha256(public_raw).hexdigest()[:16]


def sign_bytes(seed: bytes, message: bytes) -> bytes:
    """Deterministic Ed25519 signature from a 32-byte seed (RFC 8032)."""
    return ed25519.Ed25519PrivateKey.from_private_bytes(seed).sign(message)


def verify_bytes(public_raw: bytes, signature: bytes, message: bytes) -> bool:
    try:
        ed25519.Ed25519PublicKey.from_public_bytes(public_raw).verify(signature, message)
        return True
    except InvalidSignature:
        return False


def signed_message(statement: dict) -> bytes:
    """The exact bytes a receipt's signature covers."""
    ordered = {key: statement[key] for key in STATEMENT_KEYS}
    return json.dumps(ordered, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def raw_public_bytes(key) -> bytes:
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def bundle_facts(name: str, data: bytes) -> dict:
    """run_id, program hash and version, and the overall verdict, read from one evidence bundle's bytes."""
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ReceiptError(f"cannot read evidence bundle {name}: {type(exc).__name__}") from exc
    if not isinstance(doc, dict):
        raise ReceiptError("evidence bundle is not a JSON object")
    facts = {}
    for field in BUNDLE_FIELDS:
        value = doc.get(field)
        if not isinstance(value, str) or not value:
            raise ReceiptError(f"evidence bundle lacks a usable {field!r}")
        facts[field] = value
    verdict = doc.get("summary").get("verdict") if isinstance(doc.get("summary"), dict) else None
    if not isinstance(verdict, str) or not verdict:
        raise ReceiptError("evidence bundle lacks summary.verdict")
    return dict(facts, verdict=verdict)


def build_statement(bundle: Path, public_raw: bytes, signed_at: str) -> dict:
    bundle = Path(bundle)
    data = bundle.read_bytes()  # a file that cannot be read is an I/O error; a bad bundle is a refusal
    return {"schema": SCHEMA, "signer": SIGNER, "signed_at": signed_at, "bundle": bundle.name,
            "bundle_sha256": hashlib.sha256(data).hexdigest(), "key_id": key_id(public_raw),
            **bundle_facts(bundle.name, data)}


def keygen(out_dir, label: str = "") -> dict:
    """Create the Ed25519 key pair for the runner. Never replaces an existing key."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    private, public = out_dir / PRIVATE_NAME, out_dir / PUBLIC_NAME
    if private.exists() or public.exists():
        raise ReceiptError(f"key files already exist in {out_dir}; refusing to replace them")
    key = ed25519.Ed25519PrivateKey.generate()
    raw = raw_public_bytes(key)
    descriptor = os.open(private, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()))
    document = {"schema": KEY_SCHEMA, "algorithm": "Ed25519", "key_id": key_id(raw), "label": label,
                "created_at": utc_now_iso(), "public_key": raw.hex(),
                "public_key_pem": key.public_key().public_bytes(
                    serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode("ascii").strip(),
                "purpose": "signs A2A-X402 #198 pilot evidence receipts (docs/evidence/a2a_pilot)"}
    public.write_text(json.dumps(document, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return {"private": str(private), "public": str(public), "key_id": key_id(raw), "public_key_hex": raw.hex()}


def receipt_path_for(bundle: Path) -> Path:
    match = BUNDLE_NAME.match(bundle.name)
    if not match:
        raise ReceiptError("bundle name carries no date; pass an explicit output path")
    return bundle.with_name("a2a_pilot_receipt_{}.json".format("".join(match.groups())))


def sign(bundle, key, out=None, signed_at: str | None = None) -> Path:
    """Sign one evidence bundle with the runner's private key and write the receipt next to it."""
    bundle, key = Path(bundle), Path(key)
    target = Path(out) if out is not None else receipt_path_for(bundle)
    if target.exists():
        raise ReceiptError(f"{target.name} already exists; remove it before signing again")
    private_key = serialization.load_pem_private_key(key.read_bytes(), password=None)
    public_raw = raw_public_bytes(private_key)
    statement = build_statement(bundle, public_raw, signed_at or utc_now_iso())
    receipt = dict(statement,
                   public_key=public_raw.hex(),
                   signature=base64.b64encode(private_key.sign(signed_message(statement))).decode("ascii"),
                   verify_command=VERIFY_COMMAND.format(receipt=target.name, bundle=bundle.name))
    target.write_text(json.dumps(receipt, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return target


def load_receipt(path) -> dict:
    try:
        receipt = json.loads(Path(path).read_bytes().decode("utf-8"))
    except ValueError as exc:
        raise ReceiptError("receipt is not valid JSON") from exc
    if not isinstance(receipt, dict):
        raise ReceiptError("receipt is not a JSON object")
    missing = sorted(set(RECEIPT_KEYS) - set(receipt))
    extra = sorted(set(receipt) - set(RECEIPT_KEYS))
    if missing or extra:
        raise ReceiptError(f"receipt fields missing {missing}, unexpected {extra}")
    if receipt["schema"] != SCHEMA:
        raise ReceiptError(f"unknown receipt schema {receipt['schema']!r}")
    return receipt


def _check(receipt_path, bundle_path, trusted) -> tuple[bool, str]:
    receipt = load_receipt(receipt_path)
    try:
        public_raw = bytes.fromhex(receipt["public_key"])
        signature = base64.b64decode(receipt["signature"], validate=True)
    except ValueError as exc:
        raise ReceiptError("receipt key or signature is not valid hex or base64") from exc
    if len(public_raw) != 32 or len(signature) != 64:
        raise ReceiptError(f"unexpected key or signature length ({len(public_raw)}, {len(signature)})")
    statement = build_statement(Path(bundle_path), public_raw, receipt["signed_at"])
    for field in STATEMENT_KEYS:
        if receipt[field] != statement[field]:
            return False, f"receipt {field} does not match the bundle"
    if trusted is not None:
        published = json.loads(Path(trusted).read_text(encoding="utf-8")).get("public_key")
        if published != receipt["public_key"]:
            return False, "receipt was not signed by the trusted key"
    if not verify_bytes(public_raw, signature, signed_message(statement)):
        return False, "signature does not verify"
    return True, "ok"


def verify(receipt_path, bundle_path, trusted=None) -> tuple[bool, str]:
    """Check that the receipt describes exactly this bundle and carries a valid signature.

    Anything wrong with the receipt, or any difference between receipt and bundle, is a failed check
    returned as (False, reason). A file that cannot be read at all raises OSError.
    """
    try:
        return _check(receipt_path, bundle_path, trusted)
    except ReceiptError as exc:
        return False, str(exc)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Ed25519 receipts for A2A pilot evidence bundles.")
    commands = parser.add_subparsers(dest="command", required=True)
    maker = commands.add_parser("keygen", help="create the key pair in a directory")
    maker.add_argument("--out-dir", required=True)
    maker.add_argument("--label", default="")
    signer = commands.add_parser("sign", help="sign one evidence bundle")
    signer.add_argument("--bundle", required=True)
    signer.add_argument("--key", required=True, help="private key PEM")
    signer.add_argument("--out", help="receipt path (default: next to the bundle, named after its date)")
    checker = commands.add_parser("verify", help="check a receipt against a bundle")
    checker.add_argument("--receipt", required=True)
    checker.add_argument("--bundle", required=True)
    checker.add_argument("--key", help="published public key JSON the receipt must match")
    args = parser.parse_args(argv)
    try:
        if args.command == "keygen":
            made = keygen(args.out_dir, args.label)
            print(f"key_id {made['key_id']}\nprivate key (keep on the runner, never publish): {made['private']}\n"
                  f"public key (publish this one): {made['public']}")
        elif args.command == "sign":
            print(f"receipt written: {sign(args.bundle, args.key, out=args.out)}")
        else:
            ok, reason = verify(args.receipt, args.bundle, args.key)
            print(f"{'VALID' if ok else 'INVALID'}: {reason}")
            return 0 if ok else 1
    except ReceiptError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
