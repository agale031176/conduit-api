# Conduit API

Local Django backend with PostgreSQL for development.

## Prerequisites

- Python 3.10+
- Docker Desktop (or Docker Engine with Compose)

## Setup

1. Create an environment file:

   ```bash
   cp .env.example .env
   ```

2. Replace `SECRET_KEY` in `.env` with a long random value. Start PostgreSQL:

   ```bash
   docker compose up -d postgres
   ```

3. Create a virtual environment and install dependencies:

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

4. Run migrations:

   ```bash
   python manage.py migrate
   ```

5. Start the development server:

   ```bash
   python manage.py runserver
   ```

The API will be available at `http://127.0.0.1:8000/`.

## Create a user

Create a tenant and an administrator user for local testing:

```bash
python manage.py create_dev_user --password "change-me"
```

This creates the `Dev Tenant` tenant and the `dev` user with the `admin` role.
Override the defaults with `--tenant`, `--username`, `--email`, and `--role`
(`admin` or `member`). If the user already exists, the command leaves it
unchanged.

Users belong to a tenant, so `createsuperuser` is not supported; use
`create_dev_user` instead.

## Authentication API

All endpoints accept JSON. Obtain a token pair with
`POST /api/auth/login/` and `{"username": "alice", "password": "..."}`.
Send the access token as `Authorization: Bearer <access>` for protected
endpoints (`me` and `logout`):

- `GET /api/auth/me/` returns the user's `id`, `username`, and `email`.
- `POST /api/auth/token/refresh/` with `{"refresh": "<refresh>"}` returns a new
  access and refresh token. The previous refresh token is blacklisted.
- `POST /api/auth/logout/` with the bearer access token and
  `{"refresh": "<refresh>"}` blacklists that user's refresh token and returns
  HTTP 204. Existing access tokens remain valid until they expire.

The defaults are a 15-minute access token, a one-day refresh token, and five
login attempts per minute per IP. Override these using
`JWT_ACCESS_TOKEN_LIFETIME_MINUTES`, `JWT_REFRESH_TOKEN_LIFETIME_DAYS`, and
`LOGIN_THROTTLE_RATE` respectively. The default local-memory cache makes the
login throttle per process; configure a shared cache for multi-process
deployments. DRF throttling is approximate and is not a substitute for
dedicated brute-force protection. Run migrations after installing dependencies
to create the refresh-token blacklist tables.

## Tuya connector

Tuya linking requires `CREDENTIAL_ENCRYPTION_KEY`, `TUYA_CLIENT_ID`,
`TUYA_CLIENT_SECRET`, `TUYA_AUTHORIZE_URL`, and `TUYA_OAUTH_REDIRECT_URI`.
Access and refresh tokens are Fernet-encrypted before they are stored in
`ProviderLink`. Tuya requests are retried inline (`TUYA_MAX_ATTEMPTS` attempts
with exponential backoff) for timeouts, network errors, and 5xx responses.
Permanent failures and exhausted retries are written to the `DeadLetter` table.

- `GET /api/integrations/tuya/authorize/` returns the Tuya `authorize_url`
  with a signed `state` that identifies the tenant.
- `GET /api/integrations/tuya/callback/?code=...&state=...` exchanges the code
  and stores the link. This endpoint is called by Tuya, not by the client.
- `POST /api/integrations/tuya/sync/` discovers switch devices (categories `kg`
  and `cz`) and upserts `Device` rows.
- `GET /api/devices/` lists the tenant's devices.
- `POST /api/devices/<id>/command/` with `{"on": true|false}` sends the command
  and returns the device with its resulting state. A Tuya auth failure returns
  409, and other provider failures return 502.

Device commands are routed by the device's provider through the registry in
`apps/connectors/providers.py`. A new provider implements the `DeviceProvider`
switch interface and registers an adapter there; provider failures use
`ProviderError` or `ProviderAuthenticationError`. This interface currently
supports switch on/off only.

Tests mock Tuya HTTP calls and need no live credentials.

## Real-time device state

Device state changes are pushed over a WebSocket. Changes are published to the
tenant's group, so a client only receives its own tenant's devices.

- Connect to `ws://<host>/ws/devices/?token=<access token>`. The access token is
  passed in the query string because browsers cannot set an `Authorization`
  header on a WebSocket handshake. Unauthenticated connections are closed with
  code 4401.
- Pass `last_sync=<ISO 8601 timestamp>` to receive a `devices.snapshot` message
  first, containing devices changed since that time plus a `server_time` value
  to use as the next `last_sync`. URL-encode `+` as `%2B` in timestamp offsets.
  An invalid value closes the connection with code 4400.
- Live changes arrive as `{"type": "device.state", "device": {...}}`.
- `GET /api/devices/?last_sync=<ISO 8601 timestamp>` returns the same changed
  devices over HTTP.

The channel layer uses Redis at `CHANNEL_REDIS_URL` (default
`redis://localhost:6379/2`). Tests use an in-memory layer and need no Redis.
Run the server with `python manage.py runserver`, which serves WebSockets via
`daphne`.

## Tests

Tests use an in-memory SQLite database:

```bash
pytest
```

## Lint and format

```bash
ruff check .
ruff format --check .
```

To format source files:

```bash
ruff format .
```

## Stop PostgreSQL

```bash
docker compose down
```

Use `docker compose down -v` only when you also want to delete the database volume.
