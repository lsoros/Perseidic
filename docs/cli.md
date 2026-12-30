# Command-line reference

Run these commands from the repository root after activating the virtualenv in `.venv` and installing the package. Paths below are relative to that root. [Getting Started](getting-started.md) covers first-time setup. Declared package purposes are in [`packages.md`](packages.md).

A command shown once works in every shell. Where commands differ, **Unix** covers Linux, macOS, and WSL, and **PowerShell** covers Windows.

## Overview

```text
Perseidic commands
├── Setup
│   ├── pip install -e TARGET
│   │   ├── .              base install
│   │   ├── ".[dev]"       adds test tools
│   │   ├── ".[fetch]"     adds locale-fetch tools
│   │   └── ".[fetch,dev]" adds both
│   └── python -m venv [--clear] .venv
├── Play
│   ├── python scripts/run_episode.py
│   │   ├── --agent NAME
│   │   │   ├── random
│   │   │   └── greedy
│   │   └── --seed N
│   ├── python scripts/view_album.py ALBUM
│   │   ├── --viewer NAME
│   │   │   └── html
│   │   ├── --out PATH
│   │   └── --repo-root PATH
│   ├── perseidic-server  (or python -m perseidic)
│   │   ├── --host HOST
│   │   └── --port PORT
│   └── godot --path godot/perseidic_sim --headless
│       └── GODOT_BIN (environment variable)
├── Locale packs
│   ├── python scripts/fetch_locale.py
│   │   ├── --out PACK
│   │   ├── --bbox SOUTH,WEST,NORTH,EAST
│   │   ├── --locale-id ID
│   │   ├── --graph-mode MODE
│   │   │   ├── mst
│   │   │   ├── s2
│   │   │   └── s3
│   │   │       ├── --lattice-spacing METERS
│   │   │       └── --lattice-nodes COUNT
│   │   ├── --config PATH
│   │   ├── --still-ring-width METERS
│   │   ├── --still-max-distance METERS
│   │   ├── --still-max-size PIXELS
│   │   ├── --stage STAGE
│   │   │   ├── all
│   │   │   ├── graph
│   │   │   ├── stills
│   │   │   ├── attribution
│   │   │   └── validate
│   │   └── MAPILLARY_ACCESS_TOKEN (environment variable or .env)
│   └── python scripts/generate_placeholder_stills.py
│       └── --locale PACK
├── Docker
│   ├── docker build -t TAG .
│   ├── docker run --rm -p 8000:8000 -v HOST_PATH:/app/data/locales:ro TAG
│   └── docker compose up --build
└── Tests
    └── pytest [PATH ...] [-m MARKER] [-rs]
        ├── default run (Docker test skipped)
        └── PERSEIDIC_DOCKER_TEST=1 (environment variable)
```

Every Perseidic command on this page also accepts `-h` or `--help`.

## Before you start

Activate the virtualenv before the Python commands on this page.

Unix:

```text
source .venv/bin/activate
```

PowerShell:

```text
.\.venv\Scripts\Activate.ps1
```

The prompt should show `(.venv)`.

Play reads the finished locale pack named by `locale.path` in the episode YAML. Fetch writes whatever directory `--out` names. Those two paths are set separately. `configs/default.yaml` currently points play at `data/locales/bushwick_mst`. Play does not run the fetch `validate` stage. On both the in-process simulator and the Godot backend, play fails when the named pack is missing a still image for the current pose facing.

Play reward comes from `reward_scheme` in the episode YAML. Allowed values are `none`, `neg_failed_actions`, `photos_taken`, `photos_submitted`, and `captioned_photos_submitted`. `configs/default.yaml` currently uses `captioned_photos_submitted`: each submitted slot with a non-empty caption scores 1 when the episode ends, including auto-submit, up to 5. Steps before the end score 0. Deleted photos do not count. Caption wording is not graded.

## Install

```text
pip install -e TARGET
```

| Argument | Required | Default | Meaning |
| --- | --- | --- | --- |
| `-e` | No | off | Installs in editable mode, so source changes apply without reinstalling. |
| `TARGET` | Yes | none | `.` for the base install. Add `[dev]`, `[fetch]`, or `[fetch,dev]` for extras. Quote the value when it has brackets. |

The base install is enough for play, the server, and placeholder stills. The `dev` extra adds pytest and HTTP test clients. The `fetch` extra adds osmnx and the Mapillary SDK used by `scripts/fetch_locale.py`.

### Examples

```text
pip install -e .
pip install -e ".[dev]"
pip install -e ".[fetch]"
pip install -e ".[fetch,dev]"
```

## Recreate the virtualenv

Use these steps from a shell at the repository root when the virtualenv is missing, broken, or no longer imports the project packages. They replace the contents of `.venv`. Perseidic requires Python 3.10, 3.11, or 3.12.

| Argument | Required | Default | Meaning |
| --- | --- | --- | --- |
| `--clear` | No | off | Deletes the existing contents of the directory first. |
| `.venv` | Yes | none | Directory for the virtualenv. Git ignores this name. |

### Examples

Unix:

```text
deactivate
python3.12 -m venv --clear .venv
source .venv/bin/activate
pip install -e ".[fetch,dev]"
```

PowerShell:

```text
deactivate
py -3.12 -m venv --clear .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[fetch,dev]"
```

`deactivate` leaves any current virtualenv. If no virtualenv is active, skip that line. The `venv --clear` command creates a fresh virtualenv in `.venv` from Python 3.12. You can use Python 3.10 or 3.11 in its place. The activate command puts that virtualenv first on `PATH`. `pip install -e ".[fetch,dev]"` installs Perseidic with the fetch and test extras.

## `scripts/run_episode.py`

Runs one in-process episode with a chosen agent on the pack named by `configs/default.yaml`. That file currently points play at `data/locales/bushwick_mst`. The script forces `sim.backend` to `inprocess`, so it does not start Godot or the HTTP server. It keeps the other settings from that file, including album export.

```text
python scripts/run_episode.py --agent NAME [--seed N]
```

| Argument | Required | Default | Meaning |
| --- | --- | --- | --- |
| `--agent NAME` | Yes | none | Registered agent to run: `random` or `greedy`. |
| `--seed N` | No | unseeded | Integer that makes the agent's choices repeatable. |
| `-h`, `--help` | No | off | Prints help and exits. |

### Agents

**`random`** chooses uniformly among `move_forward`, `rotate_left`, `rotate_right`, `take_photo`, `delete_photo`, and `submit`. Every photo is captioned `random still`, and every delete names a random slot. Because `submit` is one of six equally likely choices, episodes average about six steps and often end with an empty album.

**`greedy`** takes one photo at each new node and explores toward nodes it has not visited. It learns the map as it walks, treats a move that leaves its node unchanged as blocked, and backtracks out of dead ends. It submits when the album is full. If the budget is nearly spent or nothing reachable is left to explore, it fills the remaining slots where it stands. Captions look like `view from n03 facing 90`. It uses only pose, budget, and album status, ignores the images, and assumes 90-degree turns and two-way edges. The seed only breaks ties between equally near directions.

Failed actions still spend budget when the episode YAML says so. The loop stops when the agent submits or the budget reaches 0 and the sim auto-submits.

### Output and failures

It prints `steps:`, `end reason:`, and `reward:`. Under `photos:` it lists each submitted photo's slot, caption, node, facing, the step it was taken on, its image path, and its SHA-256 checksum, or `none` when the album is empty. The last line, `album:`, gives the path of the saved album JSON, or says that export is off. Default `reward_scheme` is `captioned_photos_submitted`, so the reward is the count of submitted slots whose caption is non-empty. See [Episode logs and albums](#episode-logs-and-albums).

The command fails if `--agent` is missing or unknown, `--seed` is not an integer, `configs/default.yaml` cannot be loaded, the named task file is missing, the pack is missing a still image for the current facing, or the output files cannot be written.

### Examples

Random agent:

```text
python scripts/run_episode.py --agent random --seed 0
```

Greedy agent, which produces a full album to view:

```text
python scripts/run_episode.py --agent greedy --seed 0
```

To add an agent, subclass `Policy` from `src/perseidic/agents/base.py`, implement `act`, and override `reset` and `close` when needed. Register it in `src/perseidic/agents/__init__.py`, and its name then works with `--agent`. In Python, `run_episode(env, policy, seed)` from `perseidic.agents` plays the same loop.

## `scripts/view_album.py`

Renders an exported album for viewing. The default `html` viewer writes one page that shows each original locale-pack image beside its caption and details.

```text
python scripts/view_album.py ALBUM [--viewer NAME] [--out PATH] [--repo-root PATH]
```

| Argument | Required | Default | Meaning |
| --- | --- | --- | --- |
| `ALBUM` | Yes | none | Path to an album JSON file. |
| `--viewer NAME` | No | `html` | Registered output format. `html` is the only one so far. |
| `--out PATH` | No | beside `ALBUM` | Output file. The default replaces `.album.json` with the viewer's extension. Missing parent directories are created, and an existing file is overwritten. |
| `--repo-root PATH` | No | this repository | Root used to resolve relative image paths. |
| `-h`, `--help` | No | off | Prints help and exits. |

### Output and failures

The command prints `wrote PATH`. The page links to the images in the locale pack and holds no image data of its own. Moving the page or the pack afterward breaks those links, so render it again. Captions are escaped.

The viewer compares each image with its recorded checksum when it renders. A changed image is shown with a warning, a missing image is replaced by a warning, and an image with no recorded checksum is marked unverified. Each of these also prints a warning in the terminal. The check is not repeated when the page is opened later.

When the album's locale pack has a `credits.json`, the page shows each photo's creator, license, and changes beneath it, with links to the original. A footer shows the image source, its logo, and the map data credit. These credits are part of the page. The viewer warns when an image has no credit, or when an older pack has only `DATA_ATTRIBUTION.md`.

The command fails if the album file is missing or invalid, has an unsupported `schema_version`, the pack's `credits.json` is invalid, the viewer is unknown, `--out` is the album file itself, or the output cannot be written.

### Examples

Render a named album to a chosen file:

```text
python scripts/view_album.py ALBUM --viewer html --out logs/album.html
```

Render the newest album and open it. Unix:

```text
python scripts/view_album.py "$(ls -t logs/*.album.json | head -n 1)"
xdg-open "$(ls -t logs/*.html | head -n 1)"
```

On macOS, use `open` in place of `xdg-open`.

PowerShell:

```text
python scripts/view_album.py (Get-ChildItem logs\*.album.json | Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName
Invoke-Item (Get-ChildItem logs\*.html | Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName
```

To add another format, subclass `AlbumViewer` from `src/perseidic/viewers/base.py` and register an instance in `src/perseidic/viewers/__init__.py`. The new name then works with `--viewer`.

## `perseidic-server` and `python -m perseidic`

Starts the OpenEnv HTTP and WebSocket server. Both commands call the same entry point.

```text
perseidic-server [--host HOST] [--port PORT]
python -m perseidic [--host HOST] [--port PORT]
```

| Argument | Required | Default | Meaning |
| --- | --- | --- | --- |
| `--host HOST` | No | `0.0.0.0` | Bind address. The default listens on all network interfaces. Use `127.0.0.1` to accept only local connections. |
| `--port PORT` | No | `8000` | Bind port, as an integer. |
| `-h`, `--help` | No | off | Prints help and exits. |

The server loads `configs/default.yaml` from the repository root. That file must name `locale.path`. The current default is `data/locales/bushwick_mst`. The server has no flag for the locale pack, the config file, or the backend. It handles one session at a time. Play does not run fetch `validate`. If the named pack is missing a still image for the current facing, play fails instead of inventing a frame.

### Examples

```text
perseidic-server
perseidic-server --host 127.0.0.1 --port 8000
python -m perseidic --host 0.0.0.0 --port 8000
```

## Godot sim

When `sim.backend` is `godot`, the still-graph authority is the Godot project. `sim.godot.auto_launch` is off by default, so start Godot yourself before play. With `auto_launch` on, play runs the same command when it cannot connect.

```text
godot --path godot/perseidic_sim --headless
```

| Argument | Required | Default | Meaning |
| --- | --- | --- | --- |
| `--path DIR` | Yes, from the repo root | current directory | Godot project directory. Auto-launch uses `sim.godot.project_dir`, which defaults to `godot/perseidic_sim`. |
| `--headless` | No | off | Runs Godot without a window. Auto-launch always passes it. |
| `GODOT_BIN` | No | `godot` | Environment variable naming the executable that auto-launch starts. |

The Godot process listens on `127.0.0.1:8765`. It has no project-specific options. Reset payloads must include `locale_path`; the sim rejects a missing path. On reset and step, Godot also fails when the named pack is missing the still image for the current facing. It does not return an empty frame. Godot reports the same still path and capture details as the in-process sim, so logs and albums match. Restart a Godot process that was started before these fields were added or before `frame_png_base64` was renamed to `frame_base64`.

Play still reads `locale.path` from the episode YAML and sends that path to the sim. Play does not run fetch `validate`.

### Examples

Manual launch:

```text
godot --path godot/perseidic_sim --headless
```

Auto-launch with a custom executable, after setting `sim.backend: godot` and `sim.godot.auto_launch: true` in `configs/default.yaml`. Unix:

```text
GODOT_BIN=/path/to/godot python -m perseidic --host 127.0.0.1
```

PowerShell:

```text
$env:GODOT_BIN = "C:\path\to\godot.exe"
python -m perseidic --host 127.0.0.1
```

## `scripts/fetch_locale.py`

Authors a locale pack from an OpenStreetMap walk network and Mapillary stills. Play never calls this script. It needs the `fetch` extra.

```text
python scripts/fetch_locale.py --out PACK --bbox SOUTH,WEST,NORTH,EAST [options]
```

| Argument | Required | Default | Meaning |
| --- | --- | --- | --- |
| `--out PACK` | Yes | none | Pack directory to write or read. Use a separate directory for each pack you want to keep. |
| `--bbox SOUTH,WEST,NORTH,EAST` | For `graph`, `stills`, and `all` | none | Authoring box in WGS84 degrees. Write `--bbox=...` when the first number is negative. |
| `--locale-id ID` | No | `bushwick` | Identifier written into `graph.json` during the graph stage. |
| `--graph-mode MODE` | No | `mst` | Graph builder: `mst`, `s2`, or `s3`. Overrides `--config`. |
| `--config PATH` | No | none | YAML file. Reads `graph_mode`, `still_ring_width_m`, `still_max_distance_m`, and `still_max_size_px`. Other keys are ignored. |
| `--still-ring-width METERS` | No | `50` | Width of each still search ring around a pose, greater than 0. Overrides `--config`. |
| `--still-max-distance METERS` | No | `300` | Farthest a still may be from its pose, inclusive and greater than 0. Overrides `--config`. |
| `--still-max-size PIXELS` | No | `1024` | Longest side of each saved still, a whole number greater than 0. Overrides `--config`. |
| `--lattice-spacing METERS` | One size flag for `s3` with `graph` or `all` | none | `s3` lattice spacing in meters, greater than 0. Cannot be combined with `--lattice-nodes`. |
| `--lattice-nodes COUNT` | One size flag for `s3` with `graph` or `all` | none | `s3` target pose count, an integer greater than 0. Cannot be combined with `--lattice-spacing`. |
| `--stage STAGE` | No | `all` | `graph`, `stills`, `attribution`, `validate`, or `all` four in that order. |
| `MAPILLARY_ACCESS_TOKEN` | For `stills` and `all` | none | Mapillary client credential, read from the environment and then from `.env` at the repository root. There is no flag for it. |
| `-h`, `--help` | No | off | Prints help and exits. |

The script prints `token loaded` or `token missing` and never prints the credential. `.env.example` shows the format of `.env`.

### Graph modes

**`mst`** (default). Downloads the walk network, simplifies an S2 street skeleton, then keeps a facing-aware Kruskal tree. Each kept hop is a two-way pose edge. A hop is kept only when both ends can take a cardinal facing toward the other. If Kruskal cannot join every pose into one tree, the graph stage fails.

**`s2`**. Uses the same street-skeleton simplification and projects cardinal edges onto the simplified walk graph. S2 graph construction requires a connected skeleton.

Both `mst` and `s2` fail in the graph stage when the skeleton has fewer than 12 or more than 25 nodes.

**`s3`**. Lays a lattice over the bbox, snaps each lattice point to the nearest walk node, and connects lattice neighbors that have a walk path. With `--stage graph` or `all`, S3 needs exactly one size flag. `--lattice-spacing` must be a positive number of meters. `--lattice-nodes` must be a positive integer; fetch then chooses a spacing from the bbox area. S3 node count is not bounded by the S2/MST range.

### Still selection

For each pose and facing, fetch considers Mapillary images inside the bbox whose camera heading is within 45° of that facing and that lie within `--still-max-distance` of the pose. It divides that area into rings `--still-ring-width` wide, by default 0–50 m, 50–100 m, and so on up to 300 m. It takes the nearest ring with a candidate and picks the image whose heading best matches the facing. Distance and then recency break ties.

Fetch prefers images not yet used in the pack, even when that means a farther ring. It reuses an image only when every candidate in range is taken. If no candidate is in range, the stage fails. A ring width at least as large as the limit gives a single ring. `authoring.json` records the settings under `still_search` and each still's `distance_m`.

### Still format and size

Fetch saves each still as `stills/<id>_<facing>.jpg`. It applies the camera's rotation metadata, shrinks the image so its longer side is at most `--still-max-size`, and drops the remaining metadata. Smaller images keep their size. `authoring.json` records the cap as `still_max_size_px`.

Fetch downloads the smallest Mapillary thumbnail (256, 1024, or 2048 px wide) that covers the cap, or the original above 2048. Downloads are cached in `raw/stills/`, and a cached thumbnail is reused only when it is large enough. Files named `<id>.jpg`, including those from older fetches, are always reused as they are.

Older packs with PNG stills still play, and validate once `attribution` has been rerun. Running `stills` on one switches its paths in `graph.json` to `.jpg` and leaves the old PNG files on disk. Stills marked curated keep their file and format.

### Credits

The `attribution` stage turns the creator and image id saved for each still in `authoring.json` into files meant to be shared with the pack:

- `credits.json` holds the credits in machine-readable form. Terms shared by many images, such as the license, link patterns, and changes made, appear once per source. Each image then needs only its source, creator, and id.
- `DATA_ATTRIBUTION.md` is generated from `credits.json`. It states the shared terms once and lists the files under each creator, linking each file to its original.
- `mapillary_logo.png` is copied in for the Markdown file to show.

Fetched images are credited under CC BY-SA 4.0, and `graph.json` under ODbL 1.0 as data derived from OpenStreetMap. These files contain no coordinates, although anyone can follow an image link to see where it was taken. Agents are not given credits.

To credit a curated still, add a `credit` object to its slot in `authoring.json`. `creator` and `license` are required. `license_url`, `url` (the original image), and `changes` are optional.

Rerun `attribution` after rerunning `stills`. The `attribution` and `validate` stages work offline and need neither the `fetch` extra nor a token.

### Stages

`--stage all` runs graph, then stills, then attribution, then validate. A later stage can be run alone after the earlier files exist.

**`graph`**. Requires `--out` and `--bbox`. Downloads the walk network into `--out/raw` and `--out/cache`, builds the chosen pose graph, and writes `graph.json` and `authoring.json` only after the playability check passes. Prints `wrote graph with N nodes`. This stage does not load a Mapillary credential. A failed playability check writes neither of those two files.

**`stills`**. Requires `--out`, `--bbox`, an existing `graph.json`, and an existing `authoring.json`. The bbox must match the box stored in `authoring.json`. Loads the Mapillary credential, searches imagery, writes JPEG stills under `--out/stills`, caches downloads under `--out/raw/stills`, and updates `graph.json` and `authoring.json`. A facing with no still in range fails the stage. Graph mode and lattice flags are unused, except that `mst` and `s2` still reject lattice flags on every stage.

**`attribution`**. Requires `--out` and an existing `authoring.json`. Writes the files described under [Credits](#credits) and prints `wrote credits.json and DATA_ATTRIBUTION.md`. `--bbox` is optional. If it is passed, it is parsed and then unused.

**`validate`**. Requires `--out` and a finished pack: `graph.json`, `authoring.json`, `credits.json`, `DATA_ATTRIBUTION.md`, and every still named by the graph. Writes nothing. Prints `validation passed` on success. `--bbox` is optional and unused after parsing. Validate checks the pose schema, opaque ids, JPEG or PNG stills whose contents match their file suffix, a credit for every still, credits files that are current, agreement with `authoring.json`, walkability from the start node, and, for `mst` and `s2`, that the node count is inside 12–25. Play does not run this stage. Play still fails, on in-process and Godot, when a named still is missing.

### Required combinations

- `--out` is always required.
- `graph`, `stills`, and `all` require `--bbox`.
- `--bbox` must be four finite numbers with `south < north` and `west < east`. Latitudes must lie in `[-90, 90]`. Longitudes must lie in `[-180, 180]`.
- `mst` and `s2` reject `--lattice-spacing` and `--lattice-nodes` on every stage.
- `s3` with `graph` or `all` requires exactly one lattice size flag.
- `s3` with `stills`, `attribution`, or `validate` does not require a lattice flag. A lattice flag passed then is unused.
- `--graph-mode` overrides `graph_mode` in `--config`. The config file is still read when both are given.
- Each still search or size flag overrides only its own config key. These settings are checked on every stage and used only by `stills` and `all`.
- Attribution and validate need the files those stages read. They do not need `--bbox`.

### Failures

Argparse exits if `--out` is missing, a flag is unknown, `--graph-mode` or `--stage` is not one of the listed choices, a lattice or still search value is not a number, or `--still-max-size` is not a whole number.

Fetch then exits with a message if:

- `--bbox` is missing, malformed, non-finite, unordered, or out of range, when the stage needs it or when it is supplied.
- `--config` is missing, unreadable, or not a mapping.
- The resolved graph mode is not `mst`, `s2`, or `s3`.
- Lattice flags violate the mode rules above.
- A still search setting is not a finite number greater than 0.
- The still size cap is not a whole number greater than 0.
- osmnx or the Mapillary SDK is missing on a stage that needs it.
- The walk extract is empty, or S2/MST/S3 graph construction cannot produce a playable pose graph. Playability fails when the start node is missing, start has no edge, a node is isolated, or the pose graph is disconnected from start.
- Stills has no credential, the bbox disagrees with `authoring.json`, a required pack file is missing, a tile search fails, a download or JPEG conversion fails, a facing has no usable still within `--still-max-distance`, or graph image metadata has no `creator.username`.
- Attribution cannot read `authoring.json`, a still slot has no path, a Mapillary still slot has no `image_id` or `creator.username`, or a curated still has an incomplete `credit`.
- Validate finds a missing or illegal pack file, a placeholder attribution note, missing or outdated credits, a schema error, a missing still or one in the wrong format, or an unplayable graph.

### Examples

These examples write to new folders such as `data/locales/my_map`. Choose an unused folder for each pack, because fetching into an existing one, such as the shipped `data/locales/bushwick_mst`, overwrites it.

Default `mst` pack, all stages:

```text
python scripts/fetch_locale.py --out data/locales/my_map --bbox SOUTH,WEST,NORTH,EAST
```

Same pack, one stage at a time:

```text
python scripts/fetch_locale.py --out data/locales/my_map --bbox SOUTH,WEST,NORTH,EAST --stage graph
python scripts/fetch_locale.py --out data/locales/my_map --bbox SOUTH,WEST,NORTH,EAST --stage stills
python scripts/fetch_locale.py --out data/locales/my_map --stage attribution
python scripts/fetch_locale.py --out data/locales/my_map --stage validate
```

S2 pack:

```text
python scripts/fetch_locale.py --out data/locales/my_map_s2 --bbox SOUTH,WEST,NORTH,EAST --graph-mode s2
```

S3 pack with a spacing in meters:

```text
python scripts/fetch_locale.py --out data/locales/my_map_s3 --bbox SOUTH,WEST,NORTH,EAST --graph-mode s3 --lattice-spacing 80
```

S3 pack with 200 m lattice spacing. `--out` is required. S3 requires exactly one of `--lattice-spacing` or `--lattice-nodes`.

```text
python scripts/fetch_locale.py --graph-mode s3 --lattice-spacing 200 --bbox 40.696944,-73.939528,40.707556,-73.911139 --out data/locales/my_map_s3
```

S3 pack with a target node count:

```text
python scripts/fetch_locale.py --out data/locales/my_map_s3 --bbox SOUTH,WEST,NORTH,EAST --graph-mode s3 --lattice-nodes 20
```

Settings from the example config, with the command line left free to override them:

```text
python scripts/fetch_locale.py --out data/locales/my_map --bbox SOUTH,WEST,NORTH,EAST --config configs/fetch_locale.example.yaml
```

Narrower search rings and a wider limit, for example after a facing had no still in range:

```text
python scripts/fetch_locale.py --out data/locales/my_map --bbox SOUTH,WEST,NORTH,EAST --still-ring-width 25 --still-max-distance 500
```

Larger stills, up to 2048 px on the longer side:

```text
python scripts/fetch_locale.py --out data/locales/my_map --bbox SOUTH,WEST,NORTH,EAST --still-max-size 2048
```

Write a pack, then point play at that same directory in the episode YAML `locale.path`. Fetch `--out` does not update play.

## `scripts/generate_placeholder_stills.py`

Writes a placeholder image for each still path named in a locale `graph.json` when that file is absent, in the format its suffix names. Existing images are left in place. This is a stub helper for local setup. Run it on the host before serving such a pack from Docker, which mounts packs read-only. It does not fetch Mapillary imagery.

```text
python scripts/generate_placeholder_stills.py --locale PACK
```

| Argument | Required | Default | Meaning |
| --- | --- | --- | --- |
| `--locale PACK` | Yes | none | Locale directory that contains `graph.json`. |
| `-h`, `--help` | No | off | Prints help and exits. |

The script creates `PACK/stills` as needed. For each node facing whose still path is set, it keeps an existing file or writes a labeled placeholder image. It prints `keep existing PATH` or `wrote PATH`.

It fails if `--locale` is missing, or if `PACK/graph.json` is missing or is not valid JSON with the expected `nodes` list.

### Examples

```text
python scripts/generate_placeholder_stills.py --locale data/locales/bushwick
```

Play still uses the episode YAML path. Generating placeholders in one directory does not change which pack play opens.

## Local Docker

Docker must be running before `docker build`, `docker compose`, or the Docker smoke test. If the Docker daemon is stopped, those commands can fail immediately or appear stuck while they wait for the engine.

The image contains the server, `configs/`, `scripts/`, and `examples/`. Locale packs stay out of the image and are mounted read-only when the container starts, so switching or refetching a pack needs no rebuild. `.dockerignore` sends Docker only the files the image copies, which also keeps logs, virtualenvs, and `.env` out of the build.

To fill missing stills in a stub pack, run `scripts/generate_placeholder_stills.py` on the host first.

### `docker build`

Builds the image by installing the base package and checking that the server imports.

| Argument | Required | Default | Meaning |
| --- | --- | --- | --- |
| `-t TAG` | No | untagged | Name for the image. |
| `.` | Yes | none | Build context, the repository root. |

```text
docker build -t perseidic-env:local .
```

### `docker run`

Starts the server from a built image. The server reads the copy of `configs/default.yaml` in the image, so rebuild after changing that file or mount `configs/` too. Without a mounted pack the server starts, but resetting an episode fails.

| Argument | Required | Default | Meaning |
| --- | --- | --- | --- |
| `--rm` | No | off | Removes the container when it stops. |
| `-p 8000:8000` | Yes, to reach the server | none | Publishes the server on host port `8000`. |
| `-v HOST_PATH:/app/data/locales:ro` | Yes | none | Mounts the host's `data/locales` folder read-only. `HOST_PATH` must be absolute. |
| `TAG` | Yes | none | Image to run. |

Unix:

```text
docker run --rm -p 8000:8000 -v "$PWD/data/locales:/app/data/locales:ro" perseidic-env:local
```

PowerShell:

```text
docker run --rm -p 8000:8000 -v "${PWD}/data/locales:/app/data/locales:ro" perseidic-env:local
```

### `docker compose up`

Compose builds the image if needed and publishes the server. This is the simplest way to run it.

| Argument | Required | Default | Meaning |
| --- | --- | --- | --- |
| `--build` | No | off | Rebuilds the image before starting the container. Use it after code changes. |

```text
docker compose up --build
```

`docker-compose.yml` maps host port `8000` to the container server and mounts `./logs`, `./configs`, and `./data/locales`. `locale.path` in `configs/default.yaml` chooses the pack and must point inside `data/locales`. Albums written in the container can be rendered on the host with `scripts/view_album.py`.

## Tests

Activate the virtualenv, as shown at the top of this page, before pytest. `pytest` has no project-specific options beyond pytest itself. The table lists the ones used here. The [testing guide](testing.md) describes each test, lists coverage gaps, and gives manual checks.

| Argument | Required | Default | Meaning |
| --- | --- | --- | --- |
| `PATH ...` | No | `tests` | Test files or directories to run. |
| `-m MARKER` | No | all tests | Selects tests by marker. `docker` is the only project marker. |
| `-rs` | No | off | Prints the reason for each skipped test. |
| `PERSEIDIC_DOCKER_TEST` | For the Docker test | unset | Environment variable. Set it to `1` to run the Docker smoke test. |

### Examples

```text
pytest
pytest tests/test_inprocess_env.py tests/test_openenv_http.py
pytest tests/test_album_export.py tests/test_album_viewer.py
pytest tests/test_agents.py
pytest tests/test_still_selection.py tests/test_still_format.py
pytest tests/test_credits.py
```

`tests/test_agents.py` runs the random and greedy agents with fixed seeds on small synthetic maps. `tests/test_still_selection.py` checks still selection, `tests/test_still_format.py` checks JPEG conversion, the size cap, and frame fields, and `tests/test_credits.py` checks image credits. These three run offline, without the `fetch` extra or a Mapillary credential.

Tests write logs and albums only to temporary directories, which are deleted afterward. A fixture in `tests/conftest.py` redirects any output that would land inside the repository, and the Docker test keeps its logs in a temporary mount inside the container. Tests turn album export off, except the export tests in `tests/test_album_export.py`. The album and viewer tests use a small synthetic pack. The Godot export test stubs the connection and does not start Godot.

### Docker smoke test

The Docker smoke test is marked `docker` and runs only when `PERSEIDIC_DOCKER_TEST=1`. Docker must be running before that smoke test. If Docker is missing or unreachable, the test is skipped, and checking for it can take up to 30 seconds. The smoke test builds the image, mounts the pack named by `locale.path` in `configs/default.yaml` read-only, and serves on host port `18000`. It waits up to 90 seconds for the server to start and up to 30 seconds for each WebSocket reply.

Unix:

```text
PERSEIDIC_DOCKER_TEST=1 pytest -m docker -rs
```

PowerShell:

```text
$env:PERSEIDIC_DOCKER_TEST = "1"
pytest -m docker -rs
Remove-Item Env:PERSEIDIC_DOCKER_TEST
```

## Episode logs and albums

The environment writes its output to the directory named by `logging.dir` in the episode YAML, which is `logs` by default. This applies to `scripts/run_episode.py`, other in-process callers, and the server, on both the in-process and Godot backends.

| Setting | Default | Meaning |
| --- | --- | --- |
| `logging.dir` | `logs` | Output directory, relative to the repository root. |
| `logging.write_episode_jsonl` | `true` | Write `<UTC time>_<episode id>.jsonl` with one record per line. |
| `logging.embed_frames` | `false` | Also keep the base64 frame in `raw.frame_base64` of each log record, with its format in `raw.frame_format`. This makes logs much larger. |
| `logging.export_album` | `true` | Write `<UTC time>_<episode id>.album.json` when an episode ends. Works even when the JSONL log is off. |

Each `reset` and `step` log record has an `image` pointer to the still for the pose after that record. A pointer holds `path`, relative to the repository root, and `sha256`, the checksum of the bytes served during play. A path outside the repository is stored as an absolute path.

The `episode_end` record includes `state.config_path`, the absolute path of the YAML file the config was loaded from. It is `null` when the config was built in Python code.

The album JSON holds `schema_version`, `episode_id`, `locale_id`, `locale_path`, `end_reason` (`submitted` or `auto_submit`), `steps`, `reward`, and `photos`. `reward` is the sum of all step rewards in the episode. Each photo has `slot`, `caption`, `node_id`, `facing` in degrees clockwise from north, `step_taken`, and an `image` pointer. Deleted photos are left out. No images are copied, and an episode abandoned before it ends gets no album.

These details are for review. The observation sent to the agent still shows only each photo's slot and caption.
