# Testing

This page explains how to run Perseidic's automated tests, what each one checks, what they leave uncovered, and how to check the system by hand. [Getting Started](getting-started.md) covers first-time setup, and the [command-line reference](cli.md) lists every command and flag.

Run all commands from the repository root with the virtualenv in `.venv` active. A command shown once works in every shell. Where commands differ, **Unix** covers Linux, macOS, and WSL, and **PowerShell** covers Windows.

## Running the tests

```text
pip install -e ".[dev]"
```

Installs Perseidic with pytest and the clients the server tests use. The tests do not need the `fetch` extra or a Mapillary token.

```text
pytest -rs
```

Runs every test in `tests/` except the opt-in Docker test, and prints why that one was skipped.

```text
pytest tests/test_agents.py
```

Runs only the baseline agent tests in `tests/test_agents.py`. Substitute any test file, or list several.

```text
pytest tests/test_agents.py::test_policy_registry -v
```

Runs the single test `test_policy_registry` and prints its name and result. Use the file and test name from the [catalog](#test-catalog) to run another test.

```text
pytest -k greedy
```

Runs every test whose name contains `greedy`. Replace the word to select other tests.

### Docker test

Start Docker first, then run the Docker test.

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

These commands enable and run `test_docker_openenv_ws_reset_and_empty_submit`, which builds the image and plays a short episode in a container. The last PowerShell line turns the test off again. The test is skipped when Docker is missing or unreachable. See the [Docker smoke test](cli.md#docker-smoke-test) notes for its port and timeouts.

### What the tests use

- `tests/test_inprocess_env.py` plays on `data/locales/bushwick_mst` and expects the default task and start node `n00` in `configs/default.yaml`. The WebSocket and Docker tests also use the pack named in that file. Update these tests if you change those defaults.
- The album, viewer, agent, still, and credit tests build small synthetic packs and images. The still tests replace every Mapillary call, and the Godot tests replace the connection to Godot.
- Logs and albums from tests go to temporary directories that are deleted afterward. A fixture in `tests/conftest.py` redirects any output aimed inside the repository.

## Test catalog

Tests are grouped by what they check, so one category can draw on several files. Each group names the file that holds its tests. The descriptions are brief. **Each test's docstring has the details**, including its purpose, what it expects, and when it fails.

### Episode rules

[`tests/test_inprocess_env.py`](../tests/test_inprocess_env.py)

- `test_reset_and_take_photo_submit`: Resetting, taking a captioned photo, and submitting works end to end.
- `test_move_and_rotate_update_pose`: Turning changes facing by 90 degrees, and moving forward changes node.
- `test_empty_caption_allowed`: A photo with an empty caption still fills a slot.
- `test_submit_with_empty_album`: Submitting an empty album ends the episode.
- `test_auto_submit_when_budget_reaches_zero`: The episode ends when the step budget runs out.
- `test_album_full_fails_without_exposing_error_in_play`: A sixth photo fails and spends budget, and the agent sees no error.

### Observations

[`tests/test_inprocess_env.py`](../tests/test_inprocess_env.py)

- `test_expose_step_errors_in_study_mode`: With `expose_step_errors` on, the agent sees why an action failed.
- `test_glyph_mode_returns_glyph_not_rgb`: Glyph mode sends a text rendering in place of the image.
- `test_glyph_helper_tolerates_empty_frame`: An empty frame produces an empty glyph.

[`tests/test_still_format.py`](../tests/test_still_format.py)

- `test_observation_carries_frame_and_format`: RGB observations carry the original image bytes and name their format.
- `test_non_rgb_modes_omit_frame_format`: Glyph and structured-only modes send no image or format.

[`tests/test_album_export.py`](../tests/test_album_export.py)

- `test_observation_hides_album_details`: Image paths, checksums, and capture steps stay hidden from the agent.

### Rewards

[`tests/test_inprocess_env.py`](../tests/test_inprocess_env.py)

- `test_reward_neg_failed_actions_on_overflow`: `neg_failed_actions` scores -1 for a failed action and 0 otherwise.
- `test_reward_captioned_photos_submitted_on_album_end`: `captioned_photos_submitted` scores one point per captioned photo when the episode ends.

### Episode configuration

[`tests/test_inprocess_env.py`](../tests/test_inprocess_env.py)

- `test_default_config_loads_task_brief`: The default config loads the example task and starts at `n00`.

[`tests/test_album_export.py`](../tests/test_album_export.py)

- `test_logging_defaults`: Album export is on and embedded frames are off by default.
- `test_config_path_records_loaded_file`: Episode state and the log record which config file was loaded.

### Logs and album export

[`tests/test_inprocess_env.py`](../tests/test_inprocess_env.py)

- `test_episode_jsonl_log_contains_failures_and_auto_submit`: The log has every record type and notes automatic submission.

[`tests/test_album_export.py`](../tests/test_album_export.py)

- `test_log_records_pointer_without_frame`: Log records point to the image and leave out its bytes.
- `test_log_embeds_frames_when_enabled`: `embed_frames` adds the image bytes and format to the log.
- `test_album_export_records_surviving_photos`: The exported album lists the kept photos with their capture details.
- `test_album_auto_submit_and_total_reward`: An automatically submitted album records that reason and the total reward.
- `test_album_export_off_writes_nothing`: With export off, the album stays in memory until the next reset.

### Album viewer

[`tests/test_album_viewer.py`](../tests/test_album_viewer.py)

- `test_html_links_original_image`: The page links to the original image and shows the photo's details.
- `test_html_escapes_captions`: HTML in a caption appears as plain text.
- `test_changed_image_is_flagged`: An image replaced after the episode gets a warning.
- `test_missing_image_is_flagged`: A deleted image gets a warning and no link.
- `test_absent_pointer_and_checksum`: A photo without a pointer is missing, and one without a checksum is unverified.
- `test_empty_album_page`: An empty album renders a page saying no photos were submitted.
- `test_unsupported_schema_is_rejected`: An album with an unknown schema version fails to load.
- `test_viewer_registry`: New viewer formats can be registered and used by name.
- `test_cli_writes_page_and_warns`: The viewer command writes to `--out` and warns about flagged images.

### Baseline agents

[`tests/test_agents.py`](../tests/test_agents.py)

- `test_episode_ends_within_budget`: Both agents finish within the budget using valid actions.
- `test_same_seed_repeats_actions`: The same seed repeats an agent's actions.
- `test_random_policy_covers_action_space`: The random agent uses all six actions with valid arguments.
- `test_greedy_photographs_distinct_nodes`: The greedy agent photographs five different nodes and submits.
- `test_greedy_fills_album_on_tight_budget`: The greedy agent fills its album and submits on a short budget.
- `test_greedy_fills_album_on_single_node`: With nowhere to go, the greedy agent fills its album in place.
- `test_loop_lifecycle`: The episode loop resets, steps, and closes an agent in order.
- `test_loop_cleans_up_after_error`: The loop closes the agent and environment when the agent fails.
- `test_policy_registry`: New agents can be registered and created by name.

### External connections

[`tests/test_openenv_http.py`](../tests/test_openenv_http.py)

- `test_openenv_http_health`: The server's `/health` endpoint responds.
- `test_openenv_ws_reset_step_submit_empty_album`: A WebSocket client can reset and submit an episode.

[`tests/test_docker_http.py`](../tests/test_docker_http.py)

- `test_docker_openenv_ws_reset_and_empty_submit`: The Docker image builds and serves a short episode. Opt-in.

[`tests/test_album_export.py`](../tests/test_album_export.py)

- `test_album_export_through_godot_bridge`: Replies shaped like Godot's produce the expected log and album.

[`tests/test_still_format.py`](../tests/test_still_format.py)

- `test_frame_format_from_godot_payload`: The image format is worked out from the path Godot sends.
- `test_bridge_rejects_retired_frame_field`: An outdated Godot process causes an error that says to restart it.

### Still selection

[`tests/test_still_selection.py`](../tests/test_still_selection.py)

- `test_nearer_ring_beats_better_heading`: An image in a nearer ring wins over a better-aimed one farther out.
- `test_heading_then_distance_then_recency_inside_ring`: Within a ring, heading decides first, then distance, then recency.
- `test_search_expands_past_empty_rings`: The search moves outward when nearer rings have nothing suitable.
- `test_max_distance_is_inclusive_limit`: Images beyond the distance limit are ignored, and one on the limit is kept.
- `test_custom_ring_width_changes_winner`: Changing the ring width can change which image wins.
- `test_reuse_only_when_no_unused_candidate_in_range`: Images are reused only when no unused one is in range.
- `test_fetch_stills_records_search_and_distance`: Fetch records its search settings and each image's distance.
- `test_fetch_stills_fails_when_nothing_in_range`: Fetch fails and names the limit when no image is in range.

### Still format and validation

[`tests/test_still_format.py`](../tests/test_still_format.py)

- `test_convert_writes_capped_jpeg`: Conversion writes a JPEG within the size cap and keeps its proportions.
- `test_convert_does_not_enlarge`: Images smaller than the cap keep their size.
- `test_convert_applies_rotation_and_drops_metadata`: Camera rotation is applied and metadata is removed.
- `test_convert_rejects_bad_bytes`: Unreadable image data fails conversion.
- `test_download_prefers_matching_thumbnail`: Fetch asks for the smallest thumbnail that covers the cap.
- `test_cache_reuses_only_large_enough_downloads`: A cached thumbnail is reused only when it is large enough.
- `test_refetch_moves_png_pack_to_jpeg`: Refetching switches a PNG pack to JPEG and keeps curated images.
- `test_validate_accepts_jpeg_and_png`: Pack validation accepts JPEG and PNG images.
- `test_validate_rejects_bad_formats`: Validation rejects other formats and contents that disagree with the file extension.

### Fetch settings

[`tests/test_still_selection.py`](../tests/test_still_selection.py)

- `test_default_and_example_config_settings`: Search defaults are 50 m rings out to 300 m, matching the example config.
- `test_cli_overrides_config_per_setting`: Each search flag overrides only its own config setting.
- `test_invalid_settings_are_rejected`: Invalid search settings are rejected.
- `test_run_stage_forwards_settings`: The pipeline checks search settings and passes them to the stills stage.

[`tests/test_still_format.py`](../tests/test_still_format.py)

- `test_max_size_setting_precedence`: The size cap comes from the flag, then the config, then the 1024 px default.
- `test_invalid_max_size_is_rejected`: Size caps that are not positive whole numbers are rejected.
- `test_run_stage_forwards_max_size`: The pipeline passes the size cap to the stills stage.

### Credits

[`tests/test_credits.py`](../tests/test_credits.py)

- `test_credits_record_shared_terms_once`: `credits.json` stores shared terms once and leaves out private authoring data.
- `test_attribution_text_links_each_image`: `DATA_ATTRIBUTION.md` gives the licenses and logo and links each image to its original.
- `test_older_png_packs_report_conversion`: Credits for older PNG packs say the images were converted.
- `test_incomplete_credits_are_rejected`: Attribution fails when an image's credit is incomplete or invalid.
- `test_curated_stills_use_their_own_credit`: A curated image uses the credit its author supplied.
- `test_credits_file_round_trip_and_errors`: Credits files load back unchanged, and malformed ones are rejected.
- `test_validate_requires_current_credits`: Validation rejects missing, incomplete, and outdated credits.
- `test_attribution_stage_runs_offline`: The attribution and validate stages can be rerun on their own.
- `test_viewer_shows_photo_credit_and_footer`: The album page credits each photo and shows the logo and map credit.
- `test_viewer_escapes_credits`: HTML in a credit appears as plain text.
- `test_viewer_warns_about_missing_credits`: The viewer warns about missing credits and refuses an invalid credits file.

## Coverage gaps

These areas have little or no automated coverage. The [manual checks](#manual-checks) cover some of them.

- **Map building.** The `mst`, `s2`, and `s3` graph builders and the download of OpenStreetMap streets.
- **Live Mapillary access.** Searching for images, downloading them, and reading their metadata. Tests replace these calls.
- **Credentials.** Loading the Mapillary token and keeping it out of logs and error messages.
- **Other fetch steps.** Parsing bounding boxes, choosing a graph mode, and the rules for lattice flags.
- **Pack validation.** Only image formats and credits have dedicated tests. Checks on the graph and its playability and on agreement with `authoring.json` do not.
- **Godot.** No test starts Godot or compares its behavior with the in-process simulator. Connecting and auto-launch are also untested.
- **Server and Docker.** The server is tested only inside the test process or through `docker run`. `docker compose` and actions other than `submit` over the network are untested.
- **Command-line scripts.** `scripts/run_episode.py`, `scripts/fetch_locale.py`, `scripts/generate_placeholder_stills.py`, and the server's command-line flags.
- **Some episode rules.** Missing images during play, and the specific errors for a blocked move or deleting an empty or invalid slot. The logs are not checked for failed actions.
- **Some settings and rewards.** The `photos_submitted` reward, `task_brief_policy`, `fail_actions_consume_budget`, the observation mode instructions, and invalid episode configs.

## Manual checks

These checks exercise the real commands, maps, and services. Expected results assume the shipped `configs/default.yaml`. Episodes played here write to `logs/`.

To run a Python snippet, start an interactive session with `python`, paste the snippet, and press Enter. If the snippet ends inside an indented block, press Enter once more. Leave the session with `exit()`.

### Play an episode

```text
python scripts/run_episode.py --agent greedy --seed 0
python scripts/run_episode.py --agent random --seed 0
```

The first command plays one episode with the greedy agent and the second with the random agent. Greedy should report `end reason: submitted`, `reward: 5.0`, and five photos. Random should finish within 120 steps. Both should end with an `album:` path. Running either again should give the same output apart from that path.

### View an album

Unix:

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

The first command renders the newest album as a web page, and the second opens it. The command should print `wrote` and no warnings. Each photo should appear beside its caption, with its photographer and license beneath it and the Mapillary logo and map credit at the bottom.

### Inspect an episode log

```python
import json
from pathlib import Path

log = max(Path("logs").glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
print(log.name, [rows[0]["type"], rows[1]["type"], rows[-1]["type"]])
for row in rows:
    if row["type"] == "step" and not row["raw"]["action_success"]:
        print(row["step"], row["action"]["name"], row["raw"]["error"])
```

Reads the newest episode log and lists the actions that failed. The record types should be `episode_start`, `reset`, and `episode_end`. A random episode usually has some failures, such as `no_edge` or `slot_empty`.

### Try other settings or another map

```python
from perseidic.agents import create_policy, run_episode
from perseidic.config import load_config
from perseidic.environment import PerseidicEnvironment

config = load_config()
config.reward_scheme = "photos_submitted"
config.locale.path = "data/locales/bushwick_mst"
result = run_episode(PerseidicEnvironment(config=config), create_policy("greedy"), seed=0)
print(result.steps, result.album.end_reason, result.total_reward, result.album_path)
```

Plays a greedy episode with settings changed in memory, leaving `configs/default.yaml` alone. Edit the two settings, or add others from that file. With the values shown, expect `submitted` and a reward of `5.0`.

### Check the server

```text
python -m perseidic --host 127.0.0.1
```

Starts the server for local connections only. Leave it running and use a second terminal for the next two steps. To check Docker Compose, start the server with `docker compose up --build` in its place.

Unix:

```text
curl http://127.0.0.1:8000/health
```

PowerShell:

```text
curl.exe http://127.0.0.1:8000/health
```

Asks the server whether it is up. It should reply `{"status":"healthy"}`.

```python
from openenv.core import GenericEnvClient

with GenericEnvClient(base_url="http://127.0.0.1:8000").sync() as env:
    result = env.reset()
    print(result.observation["frame_format"], result.done)
    env.step({"name": "take_photo", "caption": "First look"})
    result = env.step({"name": "submit"})
    print(result.done, result.reward)
```

Connects to the server, takes one photo, and submits. Expect `jpeg False` or `png False`, then `True 1.0`. Stop the server with Ctrl+C afterward.

### Compare Godot with the in-process simulator

```text
godot --path godot/perseidic_sim --headless
```

Starts the Godot simulator. It should print `Perseidic RPC listening on 127.0.0.1:8765`. Run the next snippet in a second terminal.

```python
from perseidic.agents import create_policy, run_episode
from perseidic.config import load_config
from perseidic.environment import PerseidicEnvironment

outcomes = []
for backend in ("inprocess", "godot"):
    config = load_config()
    config.sim.backend = backend
    result = run_episode(PerseidicEnvironment(config=config), create_policy("greedy"), seed=0)
    outcomes.append((result.actions, result.album.photos, result.total_reward))
    print(backend, result.steps, result.total_reward)

print("match" if outcomes[0] == outcomes[1] else "mismatch")
```

Plays the same seeded episode on both simulators and compares the actions, photos, and reward. Both simulators should report the same steps and reward, followed by `match`. Stop Godot with Ctrl+C afterward, and restart it after editing its scripts.

### Build a test pack

```text
python scripts/fetch_locale.py --out data/locales/test_pack --bbox=SOUTH,WEST,NORTH,EAST
```

Builds a complete pack from OpenStreetMap and Mapillary in a separate folder, so existing packs stay untouched. Replace the placeholders with coordinates. This needs the `fetch` extra, a Mapillary token, and network access. Expect `wrote graph with N nodes`, one `wrote` line per image, `wrote credits.json and DATA_ATTRIBUTION.md`, and `validation passed`. Open `DATA_ATTRIBUTION.md` to confirm it credits the photographers and links to the original images, then play the pack with the [settings check](#try-other-settings-or-another-map).

### Validate a locale pack

```text
python scripts/fetch_locale.py --out data/locales/test_pack --stage validate
```

Checks that the test pack built above is complete and playable, without network access or changes to the pack. Expect `validation passed`. If it reports missing or outdated credits, run the same command with `--stage attribution` first. Substitute another pack's folder after `--out`. This needs the pack's `authoring.json`, which Git ignores, so it works only where that pack was fetched.

### Inspect still distances and sizes

```python
import json
from pathlib import Path
from PIL import Image

pack = Path("data/locales/test_pack")
authoring = json.loads((pack / "authoring.json").read_text(encoding="utf-8"))
slots = [s for s in authoring["stills"].values() if not s.get("curated")]
print("settings:", authoring.get("still_search"), authoring.get("still_max_size_px"))
print("farthest (m):", max((s["distance_m"] for s in slots if "distance_m" in s), default=None))
print("reused:", sum(1 for s in slots if s.get("reused")))
sizes = []
for s in slots:
    with Image.open(pack / s["still_path"]) as image:
        sizes.append(max(image.size))

print("largest (px):", max(sizes))
```

Summarizes the images in the test pack. The farthest distance and the largest size should be within the printed settings. Packs fetched before these settings existed print `None` for them and for the distance. This check also needs `authoring.json`.

## Adding tests

- Put new tests in a `tests/test_*.py` file and give each a docstring with its purpose and expected behavior.
- Prefer a small synthetic pack in `tmp_path`, and replace network calls so the default run stays offline.
- Add a bullet for each new test to the matching category on this page, and update [Coverage gaps](#coverage-gaps) when a gap closes.
