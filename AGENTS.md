# Working agreement for every coding agent

Read this file, README.md, CONTRIBUTING.md and docs/contracts.md before editing.
Find the ticket in docs/contracts.md and its owner in docs/team.md. Tell the
developer the HTTP method, path, allowed role and one failure to test first.
Use docs/peyda.dbml and the existing migration for the data model. Tell the owner
if their ticket conflicts with an agreed contract before changing that contract.

## Project references

In each session, consult the relevant sources as needed for the current ticket:

- [Project brief](docs/project-1-description.pdf) for requirements and user flows.
- [Database ERD](docs/Peyda-ERD.zip) for diagrams of tables and relationships.
- [Task plan](docs/Tasks.pdf) for owners, priorities, dependencies and acceptance criteria.

## One ticket at a time

- Start from an up-to-date main on feat/<ticket>-<slug>, fix/... or chore/...
  Work only on the assigned branch. Keep unrelated work and user edits intact.
  Never push to main, force-push, merge, approve, deploy or change credentials.
  Commit or open a PR only when the owner asks.
- Restate acceptance criteria, list touched files and identify dependencies.
  Write the smallest failing test first. Run it and verify the reason.
  Implement just enough to pass, then refactor and run make check.
  For docs-only work, validate commands and links. Report skipped checks and why.
- Show a human how to reproduce the result and explain the request path,
  authorization, transaction boundary and failure behavior in plain language.
  Only a different human may approve a PR. Do not invent results, identity or data.
- Keep secrets out of prompts, commits, examples, browser bundles, logs and PRs.
  Use synthetic data. Never run a test, seed, reset or downgrade against a live DB.

## Shared conventions

- Python 3.12, type hints, Ruff, async FastAPI and SQLAlchemy. Routes parse
  Pydantic input, call one service and return explicit output schemas.
  Keep authorization and business rules in services. Own the transaction at
  the use-case boundary. Never commit partway through a repository helper.
- Keep features in backend/app/<domain>/ and frontend/src/features/<domain>/.
  Use English snake_case for Python and JSON, camelCase for TS values, PascalCase
  for React components, and Persian RTL for UI copy. Keep API calls typed.
  No any, broad exception swallowing, debug payload logs or disabled tests.
- Replace the existing handler in backend/app/<domain>/router.py in place.
  Remove status_code=501 and Pending when implementing it. Never register the
  same method and path twice. The six routers already share /api/v1 in main.py.
  Keep the preview boundary intact. For a route change, update docs/contracts.md,
  the router and frontend/src/api/paths.ts together, with the consumer.
- Use apiPaths, apiJson<T> and TanStack React Query v5 for JSON requests.
  Use useQuery for reads (forward signal) and useMutation for writes. Key private
  data by account, resource ID and filters. Never cache tokens in query keys.
  Invalidate affected queries after a successful write. Use abortable fetch for
  streams. Reuse ApiProvider at the root and a fresh provider per test.
- Coordinate before editing shared files, introducing dependencies or changing
  contracts. Include updated lockfiles.
  Add an Alembic revision for schema changes. Never edit a merged migration.
  Check a single head, update DBML and test upgrading a blank database.
- Integrate via /api/v1. Verify account, role, owner and current assignment on
  every operation, including streams. A passenger or model must never see notes,
  driver reports or private marks. Do not serialize ORM objects wholesale.
- Use DB constraints and transactions for races. Use stable IDs across retries.
  Cancel by reservation ID. Make delivery, closure, event and system message
  atomic and replay-safe. No network calls inside open write transactions.
- Ignore stale UI responses by case and version. Keep drafts per account,
  case and composer. Abort outdated streams. Only summary input is capped at
  180 tokens. Keep raw model text distinct from reviewed text.
- Tests use real PostgreSQL and HTTP calls against the app. Mock only the model
  in backend acceptance tests. Never call a paid service from tests or CI.
  See RESULTS.md for the required scenarios. Keep the starter checks green.
