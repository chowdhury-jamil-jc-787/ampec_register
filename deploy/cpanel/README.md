See [the current release guide](../../DEPLOYMENT_UPDATE.md) before upgrading.

# cPanel production deployment

The current Ampec server uses cPanel Application Manager / Passenger. FastAPI
is ASGI, so `passenger_wsgi.py` adapts the app through `a2wsgi`.

## Application Manager values

- Application name: `ampec_register`
- Deployment domain: `register.ampecportal.com`
- Base application URL: `/`
- Application path: `register.ampecportal.com`
- Environment: `Production`

The production directory is:

`/home/ampecportal/register.ampecportal.com`

## One-time server preparation

```bash
cd ~/register.ampecportal.com
python3.11 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
# Preserve the private .env already supplied with this package.
```

Edit `.env`, then:

```bash
chmod 600 .env
python -m alembic upgrade head
mkdir -p tmp
touch tmp/restart.txt
```

## GitHub Actions secrets

Required:

- `CPANEL_HOST=server-618351.ampectech.com`
- `CPANEL_USER=ampecportal`
- `CPANEL_PORT=22`
- `CPANEL_SSH_KEY=<private deployment key>`

Recommended:

- `CPANEL_KNOWN_HOSTS=<pinned known_hosts line>`

Generate the pinned host line from a trusted machine:

```bash
ssh-keyscan -p 22 server-618351.ampectech.com
```

Compare its fingerprint to the SSH host key you already trusted before saving
it as the secret.

## Important scaling note

Passenger + ASGI-to-WSGI is a compatibility deployment. It is suitable for the
current cPanel constraint, but native ASGI/Uvicorn workers are the preferred
runtime when traffic grows enough to require horizontal application scaling.
