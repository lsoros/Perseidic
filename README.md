# Perseidic
This repository is a prototype of an RL environment that serves as an interface for exploring how agents (in the LLM sense) explore. v0.5 is a walking sim based on Bushwick, which is a neighborhood in New York City. The current version uses open street view images from Mapillary on a map derived from OpenStreetMap. (The code that is currently visible was built minimally for the purposes of incremental testing). v1.0, which was the original goal, will be more artistic and is based on a poem I wrote on the subway.

Please note that the rest of this README is AI-augmented with helpful links, etc. 

Looking for a tutorial? Start with [Getting Started](docs/getting-started.md). Known gaps and possible next steps are in the [todo list](docs/todo.md). Additionally, the [AI Usage Declaration](docs/ai-usage.md) documents the author's AI design practices and process. 

The environment is meant to provide a substrate for exploring embodiment using game design concepts. This environment is a Myst-like walking simulator with photography game elements. The action space consists of the following verbs:
```
- move_forward
- rotate_right
- rotate_left
- take_photo (with caption)
- delete_photo
- submit (ends episode and returns the photo album)
```

On episode end, a script can be run to generate a HTML photo album that can be rendered in your favorite web browser. See the tutorials and docs for more information.

The overall aim is to have agents explore the environment, with a fixed action/step budget serving as the main constraint on exploration. There is an additional constraint via a limited photo album size; if the agent wants to take additional photos beyond this limit, it must first delete something to make room. 

It may be obvious at this point that this environment is not a typical RL environment even though it uses RL environment infrastructure (OpenEnv + Docker). The step & observation infrastructure is used to control a light Godot simulation engine in a way that advances time at the asynchronous pace of LLM decision-making, as depicted below:

```mermaid
sequenceDiagram
  participant Agent
  participant OpenEnv
  participant Godot
  Agent->>OpenEnv: step(action)
  OpenEnv->>Godot: apply action, advance one tick
  Godot->>Godot: update physical environment (v1.0), camera (v2.0)
  Godot-->>OpenEnv: state plus optional frames
  OpenEnv-->>Agent: observation (mode-filtered)
```

OpenEnv/Docker architecture (v0.5):

```mermaid
flowchart LR
  Agent[Agent_client]
  Env[Python_env_facade]
  Godot[Godot_sim_authority]
  Pack[Locale_pack_stills_OSM]

  Agent -->|reset_step_submit| Env
  Env -->|versioned_RPC| Godot
  Godot --> Pack
  Env -->|logs_reward_config| Logs[Episode_logs]
  Godot -->|raw_state_plus_frame| Env
```

While the original aims of the project are rooted in subjective evaluation, with a human sifting through the output photo archives, this project was also designed to support objective evaluation, and reward schemes can be configured/selected via YAML files. This might be useful for the purposes of, e.g., bootstrapping an agent to learn the action space. This codebase was intentionally designed with a configuration-forward strategy, so that the base infrastructure can be extended on an as-needed basis and easily validated and verified incrementally.

`python scripts/run_episode.py --agent greedy` plays an episode with a baseline agent. When an episode ends, the environment saves a small JSON record of the submitted album under `logs/`. `python scripts/view_album.py ALBUM` turns that record into an HTML page showing each photo beside its caption.

Command-line options, fetch stages, Docker, tests, and venv recreate steps are in [`docs/cli.md`](docs/cli.md). What each test checks, coverage gaps, and manual checks are in [`docs/testing.md`](docs/testing.md). Declared package purposes are in [`docs/packages.md`](docs/packages.md). Example episode and task YAML files are in [`examples/README.md`](examples/README.md).

## License and credits

- **Code** is under the [MIT license](LICENSE).
- **Map data** in fetched locale packs is derived from [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright) and is available under the [Open Database License (ODbL) 1.0](https://opendatacommons.org/licenses/odbl/1-0/).
- **Street images** in fetched locale packs come from [Mapillary](https://www.mapillary.com/) contributors and are licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).

Each fetched pack's `DATA_ATTRIBUTION.md`, such as [the one for `bushwick_mst`](data/locales/bushwick_mst/DATA_ATTRIBUTION.md), names the photographer of every image, links to the original, and describes the changes made. Keep those credits with the data if you share it.

<a href="https://www.mapillary.com/"><img src="src/perseidic/assets/mapillary_logo.png" alt="Mapillary logo" height="48"></a>

The Mapillary logo is a trademark of Mapillary and is not covered by the MIT license.
