# Secure File Hosting Web Application

A web application for account registration, authenticated file uploads,
owner-managed folders, public/private file sharing, and file management.

This is a AI pair programming converted ComSci project.

## Current Stack

- **Backend:** Python, FastAPI, Pydantic validation, and OpenAPI
- **Database:** PostgreSQL with SQLAlchemy 2.0 and Alembic migrations
- **Authentication:** JWT bearer tokens and Argon2 password hashing
- **File storage:** Private local storage; PostgreSQL stores file metadata only
- **Frontend:** React, TypeScript, and Vite
- **API types:** Generated from FastAPI's OpenAPI schema with
  `openapi-typescript`, consumed through `openapi-fetch`

## Initial Stack

- **Backend**: Node.js & Express 5
- **Database**: DuckDB + UUID (Uniquie Identifier)
- **Auth**: JWT (jsonwebtoken) & bcryptjs for password hashing
- **File Uploads**: Multer
- **Frontend**: HTML, CSS, JavaScript

## Run locally

Requirements: Python 3.12+, Node.js 20+, npm, and Docker Compose (or a
separately running PostgreSQL instance).

1. Configure the application and generate a signing secret:

   ```sh
   cp .env.example .env
   openssl rand -base64 48
   ```

   Put the generated value on the `JWT_SECRET=` line in `.env`. The example
   database credentials are for local development only. Do not commit `.env`.

2. Start the branch's PostgreSQL database:

   ```sh
   docker compose up -d db
   docker compose ps
   ```

   This branch uses its own Compose data volume, separate from the Fastify
   branch's database. If another local PostgreSQL container is already using
   port `5432`, stop that container before starting this one.

3. Install the backend and apply its database migration from the repository
   root:

   ```sh
   python3 -m venv .venv
   source .venv/bin/activate
   python -m pip install -e "backend[dev]"
   python -m alembic -c backend/alembic.ini upgrade head
   ```

4. Start the API in one terminal:

   ```sh
   uvicorn app.main:app --app-dir backend --reload --host 0.0.0.0 --port 8000
   ```

5. In another terminal, install the frontend, generate its API types from the
   running FastAPI schema, and start Vite:

   ```sh
   cd frontend
   npm ci
   npm run generate:api
   npm run dev -- --host 0.0.0.0
   ```

   Open `http://localhost:5173`. FastAPI's interactive docs are at
   `http://localhost:8000/docs`; its OpenAPI schema is at
   `http://localhost:8000/openapi.json`.

The local Vite server proxies API calls to FastAPI. For a production deployment,
serve the built frontend through a host or same-origin reverse proxy that also
routes `/api` to FastAPI.

## Folders, files, and access

- Accounts are registered with a username, email, and password. Passwords are
  stored as Argon2 hashes; login returns a short-lived JWT.
- Users can create nested folders. Folder ownership is private to the account;
  another account cannot list, use, or delete those folders.
- Empty folders can be deleted. A folder containing files or child folders
  must be emptied first.
- Uploads accept PDF, MP4, JPG/JPEG, and PNG files up to 20 MB. The backend
  checks the file signature as well as the extension and declared MIME type.
- Files are private by default. The owner can change a file to public or back
  to private, and can delete only their own uploads.
- Signed-in users can list and download public files. Private files are
  downloadable only by their owner.
- PostgreSQL stores accounts, folder relationships, access visibility, file
  size, MIME type, and a generated storage key. Raw file bytes stay under
  `uploads/`, outside the frontend's public assets.

This branch uses a new SQLAlchemy schema and does not migrate existing Fastify
database records. The Compose database volume is separate; existing Fastify
data is not modified.

When finished, stop both development servers with `Ctrl+C`. Stop PostgreSQL
without deleting its saved data with:

```sh
docker compose down
```

## Commands

| Command | Purpose |
|---|---|
| `python -m alembic -c backend/alembic.ini upgrade head` | Apply database migrations |
| `python -m pytest` | Run backend tests |
| `uvicorn app.main:app --app-dir backend --reload` | Run the FastAPI development server |
| `cd frontend && npm run generate:api` | Regenerate TypeScript types from the running API |
| `cd frontend && npm run build` | Type-check and build the React frontend |
| `cd frontend && npm run dev` | Run the Vite development server |

## API

All API routes are under `/api`. Routes marked **Bearer JWT** require the
`Authorization: Bearer <token>` header.

| Method | Route | Auth | Description |
|---|---|---|---|
| POST | `/api/auth/register` | No | Create an account |
| POST | `/api/auth/login` | No | Authenticate and receive a JWT |
| GET | `/api/me` | Bearer JWT | Get the current account |
| GET | `/api/folders` | Bearer JWT | List the current user's folders |
| POST | `/api/folders` | Bearer JWT | Create a folder or nested folder |
| DELETE | `/api/folders/{folder_id}` | Bearer JWT | Delete an empty owned folder |
| GET | `/api/files/public` | Bearer JWT | List public files |
| GET | `/api/files/mine` | Bearer JWT | List the current user's files |
| POST | `/api/files` | Bearer JWT | Upload a file, optionally into an owned folder |
| GET | `/api/files/{file_id}/content` | Bearer JWT | Download a public file or one owned by the user |
| PATCH | `/api/files/{file_id}/visibility` | Bearer JWT | Set visibility for an owned file |
| DELETE | `/api/files/{file_id}` | Bearer JWT | Delete an owned file |

`DATABASE_URL` and a `JWT_SECRET` of at least 32 bytes are required. Keep local
`.env` files and production secrets out of Git. For production, use HTTPS, a
managed PostgreSQL service, and durable private object storage with backups
rather than relying on the local `uploads/` directory.
