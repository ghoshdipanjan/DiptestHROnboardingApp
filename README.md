# People onboarding

A lightweight Python HR workspace for employees and contractors. It stores a
central directory with departments, managers, roles, and start dates; offers a
responsive web interface and a simple, local chat assistant; and exposes JSON
APIs for connecting payroll and identity services.

## Run locally

Requires Python 3.10 or later.

```sh
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export HR_USERNAME="your-hr-username"
export HR_PASSWORD="your-strong-password"
python app.py
```

Open http://127.0.0.1:5000 and sign in with those credentials. The development
server listens only on localhost. Records are stored in `instance/onboarding.sqlite3`;
set `ONBOARDING_DATABASE` to use another path. Back up and restrict access to
this file: it contains personal information.

## Integration services

The app is one source-of-truth service with API adapters for independently
deployed payroll and identity services; it does not include vendor-specific
connectors. Configure the receiving services before using the send buttons:

| Environment variable | Purpose |
| --- | --- |
| `PAYROLL_URL` | HTTPS endpoint for payroll |
| `PAYROLL_TOKEN` | Optional authorization credential sent to payroll |
| `IDENTITY_URL` | HTTPS endpoint for identity |
| `IDENTITY_TOKEN` | Optional authorization credential sent to identity |

Each endpoint receives an HTTPS POST with JSON fields `id`, `name`, `email`,
`worker_type`, `department`, `manager`, `job_title`, and `start_date`. The
receiving service should use `id` to upsert records, since an HR user may send
the same person more than once. Redirects are not followed. A 2xx response marks
the record as **sent**; this indicates acceptance, not completed provisioning.
Failures leave the status unchanged. Editing a record resets both statuses so
the updated details can be sent again. No data is sent automatically.

The authenticated API provides `GET /api/people`, `POST /api/people`,
`PUT /api/people/<id>`, `POST /api/people/<id>/sync/payroll`,
`POST /api/people/<id>/sync/identity`, and `POST /api/assistant`. Mutations
require JSON; sync calls take an empty object. The assistant is rule-based and
runs locally: it can give guidance and count records, but does not make changes
or use an external AI service.

## Security and deployment

This is a starting point, not a production-ready HR system. It uses one shared
HTTP Basic credential and has no individual accounts, roles, audit trail,
rate limiting, deletion/retention workflow, or production server. Before
handling real employee data, add appropriate access controls, auditing,
retention, encrypted storage and backups, and deploy behind HTTPS with a
production WSGI server and a trusted reverse proxy. Configure the WSGI server
to recognize the external HTTPS scheme and host from that proxy so same-origin
checks work correctly; trust forwarded headers only from your own proxy.
Never expose the development
server publicly or commit credentials. Restrict access to integration tokens and
configure only trusted endpoints. Browser requests must use the same origin.

## Tests

```sh
python -m unittest discover -s tests -v
```
