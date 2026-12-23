# CLAUDE.md

## Project

This repository contains a Django backend for the Conduit API. Django code is at the repository root.

## Environment

- Copy `.env.example` to `.env` for local configuration.
- PostgreSQL is the development target.
- Tests use SQLite in memory through `TESTING=True` in `conftest.py`.
- `DEBUG` defaults to `False`; set `DEBUG=True` in `.env` only for local development.
- Never commit `.env` or real credentials.

## Commands

- Install dependencies: `pip install -r requirements.txt`
- Start PostgreSQL: `docker compose up -d postgres`
- Run migrations: `python manage.py migrate`
- Run the server: `python manage.py runserver`
- Run tests: `pytest`
- Lint: `ruff check .`
- Format check: `ruff format --check .`
- Format code: `ruff format .`

## Conventions

- Keep configuration in environment variables.
- Put reusable Django apps in top-level directories.
- Add focused tests under `tests/`.
- Run pytest and Ruff before completing changes.
