# AI Usage Declaration

Perseidic was built by its maintainer, L, working with AI coding assistants. This page describes how that work was divided.

## How the work was divided

- **L** came up with the project, set its goals and core rules, chose among design options, and approved designs before they were implemented. She ran the tests and the map and image fetches herself, apart from an early attempt by AI described under [Testing and code comments](#testing-and-code-comments).
- **AI** proposed design options with their tradeoffs, asked questions where requirements were unclear, and wrote the code, tests, code comments, and most of the documentation. AI also settled some implementation details within the approved designs, such as adding an in-process Python version of the simulation.

L did not edit any code by hand. Apart from the writing credited to her below, her only manual edit was to her private `.env` secrets file.

## Concept and game design

L brought the original concept: a walking simulator with a photography element that a language model can play through an interface like a reinforcement learning environment. A person judges the photos the agent submits, and the environment does not grade their quality. She also wanted the world to advance only when the agent acts, support for agents with and without vision, and Godot as the eventual engine.

Working through questions that AI raised, L decided on:

- Movement inspired by Myst, with one action to move forward and two to turn.
- Captions written when a photo is taken, to show where the agent's attention is.
- A five-photo album in which photos can be deleted, with early submission allowed and automatic submission when the step budget runs out.
- A default budget of 120 steps, and settings kept in configuration files.
- Several selectable reward schemes, including simple ones for training.
- Hiding failed actions from the agent by default, with an option to reveal them. Logs always keep the full record.
- Showing the agent its remaining steps, album usage, and stored captions.
- Fixed instructions for each observation mode, so that every agent gets the same environment.
- The name Perseidic, Bushwick as the setting, a permissive license that requires attribution, and support for Python 3.10 through 3.12.

AI contributed the overall architecture: an OpenEnv interface in Python that handles configuration, rewards, filtering of observations, and logging, connected to a Godot simulation. It also suggested building maps ahead of time from OpenStreetMap and openly licensed street imagery such as Mapillary, and sizing them to fit the step budget. L approved that direction.

## Tasks

L chose the theme of the example task, how people use places, and wrote its text. AI gave general advice on writing instructions for agents, including saying plainly when there is no hidden scoring rubric. At L's request, AI changed one phrase to "up to 5."

L wanted other people to be able to supply their own tasks and chose the `examples/` folder for them. AI proposed keeping task text in separate files from episode settings and rewards. L also accepted AI's suggestion to give places neutral names such as `n00` so that the names do not reveal locations.

## Maps and imagery

AI proposed several ways to build maps and fetch images. L chose osmnx and the Mapillary SDK so the tooling could be reused for other neighborhoods, approved storing images locally, and supplied the area to cover. She approved AI's recommendations for details such as map size, four fixed directions, and how images are selected.

An earlier plan used the `s2` street-skeleton method as the default. L found AI's approach to building graphs too involved and proposed using a minimum spanning tree. AI then proposed a variant of Kruskal's algorithm that accounts for facing directions, and she chose it.

L also decided to:

- Make that minimum spanning tree method (`mst`) the default, with the method selectable on the command line or in a config file.
- Keep the grid-based `s3` method as an option for comparing agent behavior, require exactly one way of setting its size, and build a comparison map with 200 m spacing.
- Require explicit paths for the map being played and for fetch output.
- Keep the original placeholder map in the repository.
- Stop play when an image is missing, so that agents do not come to expect made-up images.

AI later found that the original selection rule often chose images far from their places. It proposed two fixes, and L chose to search outward in 50 m rings up to 300 m, keeping the original heading-first ranking inside each ring. She also approved AI's proposal to save fetched images as JPEG, capped at 1024 px by default, and to give the image field a format-neutral name.

## Rewards, albums, and baseline agents

- L chose a default reward that counts only submitted photos with captions and does not grade what the captions say.
- AI proposed saving each episode's album and an HTML viewer for reviewing it. L asked for pointers to the reference images in place of copies, partly to keep logs small, and approved the design.
- She wanted random and greedy baseline agents. For the greedy heuristic she asked for, AI proposed three options and she chose the explorer. She also decided against a test requiring the greedy agent to outscore the random one. That comparison is left to experimenters.

## Testing and code comments

L reviewed the purpose of the first tests and asked for coverage of automatic submission, log files, the server running in local Docker, empty captions, and empty albums. AI wrote those tests and the later ones. After a slow image build, L approved keeping locale packs out of the Docker image, mounting them when the container starts, and adding timeouts to the Docker test. AI chose the details, including retiring a build argument from an unpublished version that generated placeholder stills during the Docker build.

L ran the tests herself. During the initial setup, AI started one install and test run that was interrupted before any result was reported, and it ran a quick check that the OpenEnv library imported correctly.

AI wrote the code comments, including a later pass over existing code. They follow a standard that AI drafted and L approved, under which each function's comment covers its purpose, usage, inputs, outputs, and side effects. AI checks comments for accuracy first and then for presentation, an order L chose.

## Documentation

- **[README](../README.md).** L wrote the original description of the project. AI drafted the two diagrams during design discussions, and she chose to include them. AI later updated the sentence about street imagery and added the usage notes and documentation links.
- **[Getting Started](getting-started.md).** AI drafted the guide from the code and project discussions. L chose its scope, asked for PowerShell examples, and approved the outline and the LLM agent skeleton. AI inferred some of the design explanations in "Why it is built this way."
- **[Command-line reference](cli.md).** L asked for a single command-line summary with examples for each mode. She specifically requested the 200 m example and the step to start Docker before the Docker test. AI wrote and maintained the reference.
- **[Testing](testing.md).** AI proposed a separate testing guide, and L approved it. She asked for brief test descriptions and a note that each test's docstring has the details. AI wrote the guide and identified the coverage gaps.
- **[Packages](packages.md).** L asked for an explanation of what each required package is for. AI compiled and wrote it.
- **[Todo list](todo.md).** AI identified these gaps while planning the guide. L asked to publish them as a todo list, and AI wrote it. She did not select individual items.
- **[Examples](../examples/README.md).** AI wrote this page and its later additions.
- **Data attribution.** AI wrote the placeholder attribution note and the code that generates credits for fetched maps. Before publishing, AI pointed out gaps in those credits and L asked for them to be fixed. She asked whether one general statement would be enough. AI reviewed the license terms and proposed three designs, and she chose a compact credits file with per-photo credits in the album viewer. AI wrote that code and settled its details, including requiring credits for hand-picked images.
- **Final cleanup.** L asked AI to tidy the repository before publishing. AI updated a few outdated notes in these pages and prepared the Git commands for her to run. L approved pointing the fetch examples at separate folders so they cannot overwrite the shipped map.
- **This page.** AI drafted it at L's request from an early design chat, planning notes, and a summary of her later decisions.
