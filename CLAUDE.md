@AGENTS.md

In each session, consult the [project brief](docs/project-1-description.pdf),
[database schema](docs/peyda.dbml) and [task plan](docs/Tasks.pdf) as needed
for the current ticket.

For backend work, follow the [FastAPI patterns](AGENTS.md#fastapi-patterns)
and consult the installed FastAPI skill. Reuse `SessionDep` and typed
dependencies, document response schemas, and mark credential handlers with
`@private_validation` from [app/errors.py](backend/app/errors.py). Check nested
routes and the preview boundary with [route tests](backend/tests/test_routes.py).
