"""OpenEnv HTTP / WebSocket server entrypoint."""

from __future__ import annotations

from openenv.core.env_server.http_server import create_app

from perseidic.environment import PerseidicEnvironment
from perseidic.models import PerseidicAction, PerseidicObservation

app = create_app(
    PerseidicEnvironment,
    PerseidicAction,
    PerseidicObservation,
    env_name="perseidic",
    max_concurrent_envs=1,
)


def main(host: str = "0.0.0.0", port: int = 8000) -> None:
    import argparse

    import uvicorn

    parser = argparse.ArgumentParser(description="Run Perseidic OpenEnv server")
    parser.add_argument("--host", default=host)
    parser.add_argument("--port", type=int, default=port)
    args = parser.parse_args()
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
