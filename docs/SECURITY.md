# Security notes

## Secrets

Never commit `.env`, MySQL passwords, JWT secrets or SSH private keys.
Production secrets stay in cPanel/GitHub encrypted secrets.

## JWT

- Access tokens are short-lived.
- Refresh tokens rotate.
- Refresh-token hashes, not raw tokens, are stored in MySQL.
- Guest tokens are scoped to one guest visit.

## Passwords

Passwords are hashed; plaintext passwords are never stored or logged.
Administrator-created passwords have a minimum length of 12 characters.

## Geofence trust boundary

Flutter obtains GPS, but FastAPI performs the authoritative distance check.
The server also stores location accuracy and calculated distance as evidence.

GPS can still be spoofed by a compromised device. If attendance becomes a
high-assurance security control, add device attestation/Wi-Fi/network signals
rather than pretending GPS alone is impossible to fake.

## Audit logging

Security and attendance state changes are written to `audit_events`. Passwords,
raw JWTs and refresh tokens must never be added to audit metadata.

## Reverse proxy IPs

`TRUST_PROXY_HEADERS=false` by default. Only enable it if clients cannot bypass
the trusted Cloudflare/reverse-proxy path; otherwise forwarded IP headers can
be spoofed.

## CORS

`CORS_ORIGINS=*` is convenient for development. For any browser production
client, replace it with the exact allowed origins.

## SSH deployment

Use a dedicated GitHub Actions SSH key. cPanel holds only its authorized public
key. GitHub stores the corresponding private key as `CPANEL_SSH_KEY`.
