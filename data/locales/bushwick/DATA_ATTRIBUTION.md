# Locale data attribution (fill in when real OSM / Mapillary assets are imported)

## Code
Code in this repository is MIT-licensed (see `/LICENSE`).

## Map / imagery (v0.5)
This locale pack currently ships **placeholder** graph nodes and generated stills for infrastructure testing.

When replacing placeholders:
- **OpenStreetMap** data: © OpenStreetMap contributors, [ODbL](https://opendatacommons.org/licenses/odbl/)
- **Street-level imagery**: record the provider (e.g. Mapillary), license, and required attribution text here
- Do not commit API tokens; use `.env` (see `.env.example`)

Graph size is chosen for an ~120 action budget, not geographic completeness.
Node ids in `graph.json` are opaque (`n00`, …) so agents are not handed street names via pose ids.
