# LifeLink

LifeLink is a Flask web application for coordinating voluntary blood donors and blood requests. Donors can manage their profiles and self-reported availability; requesters can search, submit requests, and track donor responses; administrators can moderate and review platform activity.

LifeLink is a coordination tool, not a medical service. Donor availability is self-reported and does not establish medical eligibility or blood compatibility. Qualified medical professionals must perform screening and compatibility testing.

## Features

- Separate donor and requester registration, login, password change, and role-based access.
- Donor profiles with blood group, location, availability, privacy settings, and donation history.
- Donor search by blood group, province, city, and availability, with pagination and privacy-conscious public profiles.
- Public or direct blood requests, emergency listings, donor acceptance or rejection, request tracking, cancellation, and expiry.
- In-app notifications and contact-sharing consent.
- Donation records with donor/requester confirmation.
- Administrative dashboards, user/donor/request moderation, reports, analytics, audit logs, and CSV exports.
- CSRF protection, login/request rate limits, security headers, password hashing, and production secret-key validation.
- SQLite migrations, health endpoint, Docker configuration, and SQLite backup/restore scripts.

## Technology and architecture

- Python 3.11 or newer; Flask, Flask-SQLAlchemy, Flask-Migrate, Flask-Login, Flask-WTF, Werkzeug, and python-dotenv.
- SQLAlchemy models live in `app/models/`; feature-specific Flask blueprints live in `app/blueprints/`.
- Reusable business operations are in `app/services/`; shared security, validation, and constants are in `app/utils/`.
- Jinja templates and locally hosted styles, scripts, and vendor assets are in `app/templates/` and `app/static/`.
- Flask-Migrate/Alembic revisions are in `migrations/`. SQLite is the local default. PostgreSQL needs a compatible SQLAlchemy URL and the optional `psycopg` driver.
- `run.py` loads local dotenv settings and creates the development app; `wsgi.py` is the WSGI entry point.

## Project structure

```text
.
├── app/
│   ├── blueprints/       # auth, donor, requester, search, requests, admin, etc.
│   ├── models/           # users, donors, requests, responses, donations, etc.
│   ├── services/         # search, requests, notifications, analytics, donations
│   ├── static/           # CSS, JavaScript, icons, images, vendored assets
│   ├── templates/        # public, account, dashboard, and error pages
│   └── utils/
├── migrations/           # Alembic environment and schema revisions
├── scripts/              # SQLite backup and restore (PowerShell)
├── tests/                # Flask feature, security, and CLI tests
├── .env.example
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── requirements-dev.txt
```

## Local installation and configuration (Windows PowerShell)

From the repository root:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
```

Set a unique secret in `.env`. Generate one with:

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```

Replace `SECRET_KEY` in `.env` with the generated value. The default local database is `instance\lifelink.db`; the `sqlite:///lifelink.db` example is normalized to that location by the app. Keep `.env` and production credentials private.

Apply the database migration and create an administrator:

```powershell
flask --app run.py db upgrade
flask --app run.py create-admin
```

The administrator command prompts for name, email, phone, and a hidden password. To read the password from an environment variable instead of entering it interactively, use `flask --app run.py create-admin --password-env LIFELINK_ADMIN_PASSWORD` after setting that variable securely. Public registration cannot create administrator accounts.

Start the development server:

```powershell
flask --app run.py run
```

Open `http://127.0.0.1:5000`. The `/health` endpoint reports application/database health. Optional fictional development records can be created only with the explicit `seed-demo --confirm-fictional` command and a strong `LIFELINK_DEMO_PASSWORD`; do not use demo data in production.

## Database maintenance

Use Alembic migrations rather than creating production schemas with `db.create_all()`:

```powershell
flask --app run.py db upgrade
flask --app run.py db current
```

For the default SQLite database, create a transaction-safe backup while the app is running:

```powershell
.\scripts\backup_sqlite.ps1
```

Restore only after stopping the app; the script asks for explicit confirmation because it overwrites the target:

```powershell
.\scripts\restore_sqlite.ps1 -BackupFile backups\lifelink_YYYYMMDD_HHMMSS.db
```

Store backups securely, restrict access, and test restore procedures before relying on them. These scripts are for SQLite; use database-native backup procedures for PostgreSQL.

## Tests and code quality

```powershell
python -m pytest --cov=app --cov-report=term-missing
ruff check .
```

The test suite uses an isolated in-memory SQLite database. Tests cover authentication and roles, donor management/search, requests and responses, notifications, donation workflows, administration, security, pages, and CLI behavior.

## Deployment

The Docker image runs Gunicorn as a non-root user. Prepare a production `.env` with a strong `SECRET_KEY`, production database URL, and appropriate support/contact settings. Apply migrations before starting the web service:

```powershell
docker compose build
docker compose run --rm web flask --app wsgi db upgrade
docker compose up -d
```

Terminate TLS at a trusted reverse proxy or load balancer and set `SESSION_COOKIE_SECURE=true` and `PREFERRED_URL_SCHEME=https` when HTTPS is in use. Do not expose the service directly to the public internet without deployment-specific network, TLS, logging, backup, and operational controls. On Windows, Waitress is available as a WSGI server; the included container uses Gunicorn on Linux.

The Compose file includes an optional PostgreSQL service profile, but the web image does not install the optional PostgreSQL driver by default. Configure/install `psycopg` and set `DATABASE_URL` appropriately before using PostgreSQL. Review the Compose defaults and production security settings for the target environment.

## Security, privacy, and medical considerations

- The development secret is not suitable for production; production startup rejects missing or weak secrets.
- Use HTTPS, secure cookies, a strong secret, protected database/backups, least-privilege access, and a reviewed operational configuration in production.
- Donor availability is self-reported and can become stale. Search results do not confirm that a person can or should donate.
- Public pages avoid exposing private contact details. Contact details are shared only through the consent-based request workflow.
- Do not enter unnecessary patient-identifying or sensitive medical information. Use the patient reference field instead of patient names.
- The application does not perform clinical screening, determine compatibility, verify hospitals, or guarantee donor response.
- Email, SMS, GPS/radius search, and hospital/blood-bank verification providers are not configured. Notifications are in-app only; no external delivery is claimed.
- This software has not undergone healthcare/legal compliance certification or independent production security review. Obtain appropriate professional review before real-world deployment.

## Troubleshooting

- **Missing tables:** run `flask --app run.py db upgrade` with the same environment/database URL used by the app.
- **Production refuses to start:** set a strong `SECRET_KEY` (at least 24 characters; a 64-character random hex value is recommended).
- **Form submission returns 400:** refresh the form to obtain a current CSRF token, then submit again.
- **SQLite locked or permission errors:** ensure the app can write to `instance\`, avoid concurrent restore operations, and stop the app before restoring a backup.
- **Docker cannot read `.env`:** create it from `.env.example` in the Compose working directory and provide actual values.
- **Email/SMS messages are not sent:** external delivery is intentionally unconfigured; only in-app notifications are implemented.

## License

No license has been declared in this repository. Obtain the project owner's licensing decision before redistributing it.
"# Life-Link" 
