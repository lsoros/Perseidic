# Packages

This project declares its Python packages in `pyproject.toml`. There is no separate requirements or lock file.

Install groups match that file:

```text
pip install -e .
pip install -e ".[dev]"
pip install -e ".[fetch]"
```

The base install covers play, the server, and placeholder stills. The `dev` extra adds the test tools. The `fetch` extra adds the locale-authoring tools used by `scripts/fetch_locale.py`.

## Build

- `hatchling`: build backend that packages and installs Perseidic; the running app does not import it.

## Required

These packages come with `pip install -e .`.

- `openenv`: provides the Environment interface, action, observation, and state types, and the HTTP/WebSocket app factory used by play and `perseidic-server`.
- `pydantic`: defines episode configuration, protocol messages, exported album records, and extra observation models.
- `PyYAML`: loads episode, task, and optional fetch YAML files; Python imports it as `yaml`.
- `Pillow`: opens, converts, draws, and checks JPEG and PNG stills for play, placeholder generation, fetch conversion, and pack validation; Python imports it as `PIL`.
- `uvicorn`: runs the OpenEnv server for `perseidic-server` and `python -m perseidic`.

## Dev extra

These packages come with `pip install -e ".[dev]"`.

- `pytest`: runs the test suite configured in `pyproject.toml`; the Docker smoke tests also import it.
- `httpx`: declared for HTTP test clients, but this repository does not import it. Current HTTP tests use FastAPI `TestClient`, and the Docker smoke test uses the standard-library `urllib` client.
- `websockets`: Docker smoke-test client for an OpenEnv `/ws` session.

## Fetch extra

These packages come with `pip install -e ".[fetch]"`.

- `osmnx`: downloads and simplifies the OpenStreetMap walk network used to author a locale graph.
- `mapillary`: Mapillary Python SDK that searches tiles, reads image fields, and downloads stills during fetch.

## Used through other packages

- `networkx`: fetch graph repair imports NetworkX, which arrives with the `osmnx` fetch extra rather than as its own declared dependency.
- `fastapi`: the OpenEnv HTTP tests import FastAPI `TestClient`, which arrives with `openenv` rather than as its own declared dependency.
