# Todo

Perseidic is an early prototype. This page lists known gaps and possible next steps. The items are unscheduled, and their order does not indicate priority. For what works today, see the [command-line reference](cli.md).

## LLM agents

- Provide an example LLM agent built on the `Policy` interface in `src/perseidic/agents/`.
- Add shared helpers for building prompts, parsing model output into actions, retrying invalid output, and keeping conversation history.
- Let play resize frames for model input. Fetch now caps stills at 1024 px by default, but frames from older packs can be several megabytes each.
- Let registered agents accept settings, such as a model name, from the command line.
- Support running a `Policy` against the server. `run_episode` currently works only in-process.

## Environment and agent interface

- Give agents a way to record their reasoning alongside their photos and captions.
- Consider letting agents review the images in their album or see which directions are open.
- Allow `scripts/run_episode.py` and the server to load a config file other than `configs/default.yaml`.

## Server and OpenEnv

- Add a Perseidic client for the server, or a documented example using OpenEnv's generic client.
- Support more than one session at a time.
- Review server exposure before any hosted use. The server has no authentication and listens on all network interfaces by default.
- Keep internal engine events out of the state that WebSocket clients can request.
- Document or address the limits of connecting over the network: HTTP `/reset` and `/step` do not keep a session, and raw WebSocket clients need a larger message limit than the common 1 MiB default.
- Consider exposing actions as MCP tools and adding an `openenv.yaml` manifest.

## Platform support

- Verify setup and play on native Windows with PowerShell, including the locale-fetch dependencies and launching Godot.
- Handle non-ASCII captions safely when output is redirected on Windows.
- Accept, or clearly reject, `.env` files saved as UTF-16.
