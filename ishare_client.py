import argparse
import base64
import json
import os
import sys
import time
import uuid
from pathlib import Path

import requests

try:
    import jwt as pyjwt
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.serialization import pkcs12, Encoding
except ImportError:
    pyjwt = None

CFG = json.loads((Path(__file__).parent / "config.json").read_text())
DMI = CFG["dmi"]
DS = DMI["approved_datasets"]["streetSenseAirSense"]

CLIENT_EORI       = DMI["saxion_eori"]
AR_EORI           = DMI["ishare_satellite_eori"]
AR_TOKEN_URL      = f"{DMI['ar_api_url']}/connect/token"
AR_DELEGATION_URL = f"{DMI['ar_api_url']}/delegation"
DATASTATION_URL   = DS["datastation_url"]
DATASET_ID        = DS["dataset_id"]
POLICY_ISSUER     = DS["publisher_eori"]
SERVICE_PROVIDER  = DS["connector_provider_eori"]

def load_credentials():
    if pyjwt is None:
        print("[!] PyJWT/cryptography not installed. Run: pip install -r requirements.txt")
        return None, None

    p12_path = os.environ.get("SAXION_P12_PATH")
    key_path = os.environ.get("SAXION_KEY_PATH")

    if p12_path and Path(p12_path).exists():
        password = os.environ.get("SAXION_P12_PASSWORD", "").encode() or None
        key, cert, chain = pkcs12.load_key_and_certificates(
            Path(p12_path).read_bytes(), password)
        key_pem = key.private_bytes(
            Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption())
        certs = [cert] + (chain or [])
        x5c = [base64.b64encode(c.public_bytes(Encoding.DER)).decode() for c in certs]
        return key_pem, x5c

    cert_path = os.environ.get("SAXION_CERT_PATH")
    if key_path and cert_path and Path(key_path).exists() and Path(cert_path).exists():
        key_pem = Path(key_path).read_bytes()
        from cryptography.x509 import load_pem_x509_certificates
        certs = load_pem_x509_certificates(Path(cert_path).read_bytes())
        x5c = [base64.b64encode(c.public_bytes(Encoding.DER)).decode() for c in certs]
        return key_pem, x5c

    return None, None

def build_client_assertion(key_pem, x5c, audience):
    now = int(time.time())
    headers = {"alg": "RS256", "typ": "JWT", "x5c": x5c}
    payload = {
        "iss": CLIENT_EORI,
        "sub": CLIENT_EORI,
        "aud": audience,
        "jti": str(uuid.uuid4()),
        "iat": now,
        "exp": now + 30,
    }
    return pyjwt.encode(payload, key_pem, algorithm="RS256", headers=headers)

def describe_assertion():
    now = int(time.time())
    return {
        "header": {"alg": "RS256", "typ": "JWT", "x5c": ["<base64 DER leaf>", "<chain...>"]},
        "payload": {
            "iss": CLIENT_EORI, "sub": CLIENT_EORI, "aud": AR_EORI,
            "jti": str(uuid.uuid4()), "iat": now, "exp": now + 30,
        },
        "signed_with": "Saxion iSHARE private key (RS256)",
    }

def get_access_token(assertion):
    data = {
        "grant_type": "client_credentials",
        "scope": "iSHARE",
        "client_id": CLIENT_EORI,
        "client_assertion_type":
            "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
        "client_assertion": assertion,
    }
    r = requests.post(AR_TOKEN_URL, data=data, timeout=15)
    r.raise_for_status()
    return r.json()["access_token"]

def get_delegation_evidence(access_token):
    mask = {
        "delegationRequest": {
            "policyIssuer": POLICY_ISSUER,
            "target": {"accessSubject": CLIENT_EORI},
            "policySets": [{
                "policies": [{
                    "target": {
                        "resource": {
                            "type": "DMI.DataAccess",
                            "identifiers": [DATASET_ID],
                            "attributes": ["*"],
                        },
                        "actions": ["READ"],
                        "serviceProviders": [SERVICE_PROVIDER],
                    },
                    "rules": [{"effect": "Permit"}],
                }],
            }],
        }
    }
    r = requests.post(AR_DELEGATION_URL, json=mask,
                      headers={"Authorization": f"Bearer {access_token}"},
                      timeout=15)
    r.raise_for_status()
    return r.json()

def fetch_dataset(access_token, out_dir="streetsense_data"):
    headers = {"Authorization": f"Bearer {access_token}"}
    meta = requests.get(f"{DATASTATION_URL}/api/datasets/{DATASET_ID}",
                        headers=headers, timeout=20)
    meta.raise_for_status()
    Path(out_dir).mkdir(exist_ok=True)
    info = meta.json()
    (Path(out_dir) / "dataset_metadata.json").write_text(json.dumps(info, indent=2))
    files = requests.get(f"{DATASTATION_URL}/api/datasets/{DATASET_ID}/files",
                         headers=headers, timeout=20).json()
    saved = []
    for f in files.get("files", files if isinstance(files, list) else []):
        name = f.get("name") or f.get("filename") or "download.bin"
        fid = f.get("id") or name
        blob = requests.get(
            f"{DATASTATION_URL}/api/datasets/{DATASET_ID}/files/{fid}",
            headers=headers, timeout=60)
        (Path(out_dir) / name).write_bytes(blob.content)
        saved.append(name)
    return saved

def main():
    ap = argparse.ArgumentParser(description="iSHARE M2M client for DMI StreetSense data")
    ap.add_argument("--dry-run", action="store_true",
                    help="Build and print the assertion only; no live calls")
    args = ap.parse_args()

    print("=" * 64)
    print("iSHARE M2M client - DMI StreetSense/AirSense (Apeldoorn)")
    print(f"  consumer (access subject): {CLIENT_EORI}")
    print(f"  policy issuer (owner)    : {POLICY_ISSUER}")
    print(f"  service provider         : {SERVICE_PROVIDER}")
    print(f"  dataset                  : {DATASET_ID}")
    print(f"  AR token endpoint        : {AR_TOKEN_URL}")
    print("=" * 64)

    key_pem, x5c = load_credentials()

    if args.dry_run or key_pem is None:
        if key_pem is None and not args.dry_run:
            print("\n[i] No certificate found (SAXION_P12_PATH / SAXION_KEY_PATH+SAXION_CERT_PATH).")
            print("    Falling back to --dry-run: showing the assertion structure only.\n")
        print(json.dumps(describe_assertion(), indent=2))
        print("\nProvide Saxion's iSHARE certificate to execute the live flow.")
        return

    print("\n[1/4] Building RS256 client assertion (x5c header)...")
    assertion = build_client_assertion(key_pem, x5c, AR_EORI)
    print(f"      assertion length: {len(assertion)} chars")

    print("[2/4] Requesting iSHARE access token...")
    token = get_access_token(assertion)
    print(f"      access_token acquired ({len(token)} chars)")

    print("[3/4] Requesting delegation evidence...")
    evidence = get_delegation_evidence(token)
    print(f"      delegation evidence: {json.dumps(evidence)[:120]}...")

    print("[4/4] Fetching dataset from Datastation...")
    saved = fetch_dataset(token)
    print(f"      saved files: {saved}")
    print("\nDone.")

if __name__ == "__main__":
    main()
