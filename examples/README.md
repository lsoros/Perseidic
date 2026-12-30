# Examples

Human-editable starting points (not hard-coded game logic).

| Path | Role |
|------|------|
| [`episode_bushwick.yaml`](episode_bushwick.yaml) | Full episode / study config (budget, modes, `task_brief_policy`, paths) |
| [`tasks/bushwick_inhabit_use.yaml`](tasks/bushwick_inhabit_use.yaml) | Task text only (`task_brief`, title). Swap or add files and point `task:` at them. |

**Channels (for agents):** mode preamble (baked in code by version) vs `task_brief` (this folder) vs per-step structured/RGB/glyph status. Rewards stay in the episode YAML (`reward_scheme`), not in the task file.

Allowed `reward_scheme` values: `none`, `neg_failed_actions`, `photos_taken`, `photos_submitted`, `captioned_photos_submitted`. The default and example episodes use `captioned_photos_submitted`: each submitted album slot with a non-empty caption scores 1 when the episode ends, including auto-submit, up to 5. Earlier steps score 0. Deleted photos do not count. Caption wording is not graded.

The `logging` block controls episode output. `write_episode_jsonl` writes a step log with an image pointer on each record, `embed_frames` (off by default) also stores the frame bytes, and `export_album` (on by default) writes a small album JSON when an episode ends. Turn `export_album` off for training runs. See [`docs/cli.md`](../docs/cli.md) for the file contents and the viewer.

Edit `task_brief`, or add another task file, to give agents a different task.

Command-line options, fetch, play, Docker, tests, and venv recreate steps are in [`docs/cli.md`](../docs/cli.md). Declared package purposes are in [`docs/packages.md`](../docs/packages.md).
