# Getting Started

This guide takes you from a fresh checkout to a finished episode, then shows how to connect your own agent, where to customize Perseidic, and why it is built the way it is. For every command and flag, see the [command-line reference](cli.md).

Commands appear once when they work everywhere. Where they differ, **Unix** covers Linux, macOS, and WSL, and **Windows** covers PowerShell. Run all commands from the repository root.

## What Perseidic is

Perseidic is a walking and photography environment for studying how agents explore. An agent moves through a small map of Bushwick, Brooklyn, built from OpenStreetMap streets and Mapillary street photos. Each turn it sees the view in front of it and picks one action.

The agent has a limited number of steps (120 by default) and an album that holds five photos. The episode ends when the agent submits its album or runs out of steps.

## Setup

You need Git and Python 3.10, 3.11, or 3.12. Docker and Godot are optional.

Create and activate a virtual environment in `.venv`, which Git ignores.

Unix:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
```

Windows:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

If PowerShell refuses to run the activation script, allow local scripts for your user with `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, then try again.

Install Perseidic with its test tools and check that everything works:

```bash
pip install -e ".[dev]"
pytest
```

The install can take a while because OpenEnv brings in many dependencies. One Docker test is skipped by default. [`packages.md`](packages.md) explains what each dependency is for.

## Your first episode

Run the built-in greedy explorer. It walks the map, takes one photo at each new place, and submits when its album is full.

```bash
python scripts/run_episode.py --agent greedy --seed 0
```

The output lists each photo and ends with the path of a saved album file. Turn the newest album into a web page and open it.

Unix:

```bash
python scripts/view_album.py "$(ls -t logs/*.album.json | head -n 1)"
xdg-open "$(ls -t logs/*.html | head -n 1)"
```

On macOS, use `open` in place of `xdg-open`.

Windows:

```powershell
python scripts/view_album.py (Get-ChildItem logs\*.album.json | Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName
Invoke-Item (Get-ChildItem logs\*.html | Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName
```

Try `--agent random` to see an agent that picks actions at random. Its episodes are usually short and often end with an empty album.

## What an agent sees and does

### Actions

| Action | Extra field | Effect |
| --- | --- | --- |
| `move_forward` | | Walk to the next place in the direction faced. Fails if there is no path. |
| `rotate_left` | | Turn 90 degrees counterclockwise. |
| `rotate_right` | | Turn 90 degrees clockwise. |
| `take_photo` | `caption` | Store the current view in the first free album slot. Fails if the album is full. |
| `delete_photo` | `slot` (0–4) | Remove a photo. Fails if the slot is empty. |
| `submit` | | End the episode and hand in the album. |

By default a failed action still costs a step, and the agent is not told that it failed. It can infer failure when its position or album does not change. Set `expose_step_errors: true` in the config to report failures directly.

### Observations

| Field | Contents |
| --- | --- |
| `mode_preamble` | Fixed text describing the kind of observation. |
| `task_brief` | The task written by the author. |
| `status.budget_remaining` | Steps left. |
| `status.album_used`, `status.album_capacity` | Album usage. |
| `status.captions` | The `slot` and `caption` of each stored photo. |
| `status.pose_node_id`, `status.pose_facing` | Current place and facing in degrees clockwise from north. |
| `frame_base64` | The current view as base64 image bytes in `rgb` mode. |
| `frame_format` | Encoding of that image: `jpeg` or `png`. Empty when there is no image. |
| `glyph_frame` | A coarse ASCII brightness map in `glyph` mode. |
| `reward`, `done` | Reward for the last step and whether the episode is over. |

The agent never receives the map itself or the images stored in its album.

### Reward

The default scheme, `captioned_photos_submitted`, gives one point per submitted photo with a non-empty caption when the episode ends. It does not judge what the caption says, so five photos taken on the spot earn the top score. Treat the reward as a simple signal. The intended evaluation is a person looking at the album. Other schemes are listed in the [command-line reference](cli.md).

## Connecting an LLM

### In-process agent (recommended)

The simplest route is a subclass of `Policy` in `src/perseidic/agents/`. The skeleton below shows the structure. It will not run until you fill in the parts marked `TODO`, and it leaves out the project's docstring style for brevity.

```python
# src/perseidic/agents/llm_policy.py
import base64, io
from PIL import Image
from perseidic.agents.base import Policy
from perseidic.models import PerseidicAction

class LLMPolicy(Policy):
    def __init__(self):
        self.client = make_client()  # TODO: your provider's client; read the API key from the environment
        self.history = []

    def reset(self, seed=None):
        self.history = []

    def act(self, obs):
        image = Image.open(io.BytesIO(base64.b64decode(obs.frame_base64))).convert("RGB")
        image.thumbnail((768, 768))
        buf = io.BytesIO()
        image.save(buf, format="JPEG", quality=85)

        s = obs.status
        captions = [(c.slot, c.caption) for c in s.captions]
        prompt = build_prompt(obs.task_brief, s.budget_remaining, captions, self.history)  # TODO
        reply = call_model(self.client, prompt, buf.getvalue())  # TODO: send text and image, return text
        action = parse_action(reply)  # TODO: return a PerseidicAction

        self.history.append(f"{s.pose_node_id}@{s.pose_facing}: {action.name}")
        return action

    def close(self):
        self.client.close()
```

Register the class in `src/perseidic/agents/__init__.py`:

```python
from perseidic.agents.llm_policy import LLMPolicy

register_policy("llm", LLMPolicy)
```

Then run it:

```bash
python scripts/run_episode.py --agent llm
```

Filling in the placeholders:

- **Prompt.** Include the task brief, the steps left, the stored captions with their slot numbers, and recent history. List the six actions and the reply format you expect. Adding the current place and facing helps the model notice blocked moves. Keep only the last several history entries so prompts stay small. If you set `task_brief_policy: reset_only`, save the brief from the first observation.
- **Model call.** Use a model that accepts images. Frames from older packs can be several megabytes, so shrink them first. The skeleton assumes the default `rgb` mode.
- **Reply format.** Ask for one JSON object, such as `{"name": "take_photo", "caption": "A shaded bench outside the bakery"}` or `{"name": "delete_photo", "slot": 2}`. Use your provider's structured output or tool calling if it has one.
- **Parsing.** Build the action with `PerseidicAction.model_validate(...)`. It rejects unknown action names, extra fields, and slots outside 0–4. Strip code fences and drop any extra fields, such as reasoning, before validating.
- **Invalid replies.** Retry a few times and include the error in the retry prompt. After that, fall back to a safe action such as `rotate_right`, or stop the run. An exception that escapes `act` ends the episode without saving an album.
- **Cost.** Each step is one model call, up to 120 per episode. Lower `max_steps` in `configs/default.yaml` while experimenting.

To pass settings such as a model name, skip the registry and call the loop from your own script:

```python
from perseidic.agents import run_episode
from perseidic.environment import PerseidicEnvironment

result = run_episode(PerseidicEnvironment(), MyPolicy(model="your-model"))
print(result.total_reward, result.album_path)
```

### Over the network with OpenEnv

To drive the environment from another process, start the server:

```bash
python -m perseidic --host 127.0.0.1
```

Then connect with OpenEnv's generic client:

```python
from openenv.core import GenericEnvClient

with GenericEnvClient(base_url="http://127.0.0.1:8000").sync() as env:
    result = env.reset()
    print(result.observation["task_brief"])
    result = env.step({"name": "take_photo", "caption": "First look"})
    result = env.step({"name": "submit"})
    print(result.done, result.reward)
```

Here `result.observation` is a dictionary, and `reward` and `done` sit beside it. You write the loop yourself, because `run_episode` only drives an in-process environment. The server handles one session at a time and has no authentication, so keep it on your own machine. Use the WebSocket connection that this client opens. Plain HTTP `/reset` and `/step` calls do not share an episode.

The same server can run in Docker. With Docker running:

```bash
docker compose up --build
```

The container reads your maps from `data/locales/` and uses the one named in `configs/default.yaml`. Logs and albums from the container appear in `logs/`.

Known gaps in LLM and server support are tracked in the [todo list](todo.md).

## Reviewing results

Each episode writes two files to `logs/` with matching names:

- `<time>_<id>.jsonl` records every action and its outcome, including failures the agent did not see. Times in file names are UTC.
- `<time>_<id>.album.json` records the submitted photos, where and when each was taken, how the episode ended, and the total reward.

Both files point to images in the locale pack and store a checksum for each. `scripts/view_album.py` checks those checksums and warns if an image has changed or gone missing. The HTML page links to the original images, so render it again if you move it. It also shows who took each photo and under which license, so keep those credits if you share the page.

## Where to make changes

| To change | Edit |
| --- | --- |
| Budget, reward scheme, observation mode, error reporting, logging | `configs/default.yaml` |
| The task given to the agent | A YAML file in `examples/tasks/`, named by `task` in the config |
| Which map is played | `locale.path` in `configs/default.yaml` |
| Agents | `src/perseidic/agents/` |
| Reward schemes | `src/perseidic/rewards.py` and `RewardScheme` in `src/perseidic/config.py` |
| What the agent observes | `src/perseidic/agent_obs.py` and `src/perseidic/models.py` |
| Album output formats | `src/perseidic/viewers/` |
| Image and map credits | `src/perseidic/locale_fetch/attribution.py` and `src/perseidic/credits.py` |
| Movement and album rules | `src/perseidic/sim/inprocess.py` and `godot/perseidic_sim/scripts/still_graph_world.gd` together |

`examples/episode_bushwick.yaml` is a spare copy of the config to experiment with. The runner and server read only `configs/default.yaml`, so load other files from Python with `PerseidicEnvironment(config_path="...")`. Some tests in `tests/test_inprocess_env.py` check the default task and map, and will need updating if you change those.

### Building another map

`scripts/fetch_locale.py` builds a new locale pack for an area you choose. Install the extra tools with `pip install -e ".[fetch]"` and get a [Mapillary](https://www.mapillary.com/dashboard/developers) access token. Copy `.env.example` to `.env` and fill in the token.

Unix:

```bash
cp .env.example .env
```

Windows:

```powershell
Copy-Item .env.example .env
```

Edit `.env` in a text editor and save it as UTF-8. Then fetch a pack, replacing the placeholders with coordinates in decimal degrees:

```bash
python scripts/fetch_locale.py --out data/locales/my_map --bbox=SOUTH,WEST,NORTH,EAST
```

The `=` form also works when the first coordinate is negative.

Fetch looks for each image in 50 m rings around its place, out to 300 m, and stops if a direction has no image in range. It saves images as JPEGs at most 1024 px on the longer side. Adjust this with `--still-ring-width`, `--still-max-distance`, and `--still-max-size`, or in a config like `configs/fetch_locale.example.yaml`. See the [command-line reference](cli.md#still-selection).

Point `locale.path` at the new folder when it finishes. Fetching does not switch maps for you. If you share the map, include its `credits.json`, `DATA_ATTRIBUTION.md`, and logo. See [Credits](cli.md#credits).

## Why it is built this way

- **Discrete steps over an RL interface.** OpenEnv's reset and step loop lets the world wait while a model thinks, and gives every agent the same contract.
- **A small action set on a four-direction grid.** Six actions and four facings keep the space easy for agents and easy to test. Every link works in both directions, so an agent can always walk back.
- **Budgets on steps and photos.** Limited steps force choices about where to go. A five-photo album forces choices about what to keep.
- **Configuration in files.** Settings live in YAML so experiments can change without code edits, and the project can grow in small, checkable pieces.
- **Task text apart from reward.** The brief describes what a person wants. The reward is a separate, swappable signal, useful for example to bootstrap an agent. Keeping them in different files lets you change either one alone.
- **Filtered observations.** The agent sees what a walker would plausibly know. Engine events and image paths stay in the logs for the researcher.
- **Opaque place names.** Places are called `n00`, `n01`, and so on, and coordinates stay out of the playable map. This encourages agents to rely on what they see.
- **Maps built ahead of time.** Fetching is a separate offline step. Play needs no network or token, stays repeatable, and avoids the heavier mapping dependencies. The map path must be stated explicitly so nothing silently loads or overwrites the wrong map.
- **Missing images are errors.** Play stops when an image is missing. Both backends then behave the same, and no agent is shown a made-up view.
- **`mst` as the default map builder.** A minimum spanning tree is a simple way to get a connected, walkable map. `s2` and `s3` offer other layouts for comparison, and all three produce the same format.
- **Godot with a Python twin.** Godot is meant to become the simulation authority for richer worlds later. The in-process Python version follows the same rules, so you can develop and test without Godot.
- **Image pointers with checksums.** Logs and albums reference the original images to stay small. Checksums reveal when a map image changed after the episode.
- **Baseline agents.** Random and greedy agents exercise the whole loop cheaply and give experimenters reference points. Comparing their scores is left to you.

## Troubleshooting

- **`No module named perseidic`:** Activate `.venv` and rerun `pip install -e ".[dev]"`.
- **`pip` says the Python version is unsupported:** Recreate `.venv` with Python 3.10–3.12.
- **The server cannot find its config:** Start it from the repository root.
- **`No Mapillary still fits ... within 300 m`:** Raise `--still-max-distance` or choose an area with more street imagery.
- **`credits.json is missing` or credits disagree:** Run `python scripts/fetch_locale.py --out PACK --stage attribution` to rebuild the credits.
- **`Named pack is missing still`:** Check `locale.path` and that the pack's `stills/` folder is complete.
- **Images are broken in the HTML page:** Render the album again from its current location.
- **A second client cannot start:** Close the other session. The server allows one at a time.

## Next steps

- Write your own task in `examples/tasks/`. See [`examples/README.md`](../examples/README.md).
- Look up options in the [command-line reference](cli.md).
- See what is planned or missing in the [todo list](todo.md).
