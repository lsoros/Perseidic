# Perseidic
This repository is a prototype of an RL environment that serves as an interface for exploring how agents (in the LLM sense) explore. v0.5 is a walking sim based on Bushwick, which is a neighborhood in New York City. The current version has placeholders for open source street view images, which will soon be replaced by those images themselves. (The code that is currently visible was built minimally for the purposes of incremental testing). v1.0, which was the original goal, will be more artistic and is based on a poem I wrote on the subway.

The environment is meant to provide a substrate for exploring embodiment using game design concepts. This environment is a Myst-like walking simulator with photography game elements. The action space consists of the following verbs:
```
- move_forward
- rotate_right
- rotate_left
- take_photo (with caption)
- delete_photo
- submit (ends episode and returns the photo album)
```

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
