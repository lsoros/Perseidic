"""OpenEnv HTTP / WebSocket server entrypoint.

`python -m perseidic` and the server console script start this app.
"""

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
    """Parse optional host and port, then run the OpenEnv app.

    Purpose:
        Start the HTTP and WebSocket server for local play and Docker.

    Usage:
        Call as a module or console script. Default host is 0.0.0.0 and default port is 8000 unless flags override them.

    Args:
        host: Default bind host when --host is omitted.
        port: Default bind port when --port is omitted.

    Returns:
        none

    Raises:
        SystemExit: If argv is invalid.

    Side effects:
        Parses argv, then blocks in uvicorn.run serving the app. Raises SystemExit when argparse rejects the flags.
    """
    import argparse

    import uvicorn

    parser = argparse.ArgumentParser(description="Run Perseidic OpenEnv server")
    parser.add_argument("--host", default=host)
    parser.add_argument("--port", type=int, default=port)
    args = parser.parse_args()
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
