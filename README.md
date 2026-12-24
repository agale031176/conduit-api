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

Create an administrator:

```bash
python manage.py createsuperuser
```

Or create a normal Django user through Django shell:

```bash
python manage.py shell
```

```python
from django.contrib.auth.models import User
User.objects.create_user(username="alice", email="alice@example.com", password="change-me")
```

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
