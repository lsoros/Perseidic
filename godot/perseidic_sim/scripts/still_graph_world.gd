extends Node
## Still-graph world stub. Prefer editing this for nav/album rules that must match Python inprocess twin.
##
## The RPC server calls reset and step on this node.

const ALBUM_CAPACITY := 5  # album slots, indexed 0 through 4

var _locale_path: String = ""
var _graph: Dictionary = {}
var _max_steps: int = 120
var _rotation: int = 90  # degrees per rotate action
var _fail_consumes: bool = true
var _budget: int = 120
var _node_id: String = ""
var _facing: int = 0  # degrees clockwise from north
var _album: Array = []
var _photos_taken: int = 0
var _step: int = 0  # step calls accepted since reset, including failed actions
var _done: bool = false


## Load the named pack and return the starting observation.
##
## Purpose:
##     Place the agent at graph start with a full album and the configured budget.
##
## Usage:
##     Call from the RPC server on a reset message. locale_path is required.
##
## Args:
##     config: Reset payload with max_steps, rotation_degrees, fail_actions_consume_budget, and locale_path.
##
## Returns:
##     Observation dictionary, or {locale_path_missing: true}, or a still_missing failure dictionary.
##
## Side effects:
##     Reads graph.json and the start still. Replaces pose, album, budget, step counter, and done flag. push_error when locale_path or graph.json is missing. Missing graph.json leaves an empty node list. Invalid graph JSON can make _graph null and fail the following start lookup.
func reset(config: Dictionary) -> Dictionary:
	_max_steps = int(config.get("max_steps", 120))
	_rotation = int(config.get("rotation_degrees", 90))
	_fail_consumes = bool(config.get("fail_actions_consume_budget", true))
	# Locale path is repo-relative; Godot often runs with project as cwd — resolve via env or absolute.
	if not config.has("locale_path") or str(config.get("locale_path")).strip_edges() == "":
		push_error("locale_path is required")
		return {"locale_path_missing": true}
	var rel: String = str(config.get("locale_path"))
	_locale_path = _resolve_locale(rel)
	var graph_path := "%s/graph.json" % _locale_path
	var f := FileAccess.open(graph_path, FileAccess.READ)
	if f == null:
		push_error("Missing graph at %s" % graph_path)
		_graph = {"nodes": [], "start": {"node_id": "", "facing": 0}}
	else:
		_graph = JSON.parse_string(f.get_as_text())
	var start: Dictionary = _graph.get("start", {})
	_node_id = str(start.get("node_id", ""))
	_facing = int(start.get("facing", 0))
	_budget = _max_steps
	_album = []
	for i in ALBUM_CAPACITY:
		_album.append(null)
	_photos_taken = 0
	_step = 0
	_done = false
	return _observe(true, null, [{"type": "reset"}])


## Apply one discrete action and return the resulting observation.
##
## Purpose:
##     Enforce move, rotate, album, submit, and budget rules for one step.
##
## Usage:
##     Call from the RPC server after reset. After done is true, further steps return episode_already_done.
##
## Args:
##     action: Dictionary with name, optional caption, and optional slot.
##
## Returns:
##     Observation dictionary, or a still_missing failure dictionary.
##
## Side effects:
##     Mutates pose, album, photos-taken count, step counter, budget, and done flag. take_photo stores the pose and step number with the photo. Spends budget on success, and on failure when _fail_consumes is true. Auto-submits when budget reaches 0. Reads the current still. Missing stills fail play.
func step(action: Dictionary) -> Dictionary:
	if _done:
		return _observe(false, "episode_already_done", [{"type": "rejected", "reason": "episode_already_done"}])
	_step += 1
	var name := str(action.get("name", ""))
	var events: Array = []
	var success := true
	var error = null

	match name:
		"move_forward":
			var node: Dictionary = _node_by_id(_node_id)
			var edges: Dictionary = node.get("edges", {})
			var nxt = edges.get(str(_facing), null)
			if nxt == null or str(nxt) == "":
				success = false
				error = "no_edge"
				events.append({"type": "move_blocked", "facing": _facing})
			else:
				_node_id = str(nxt)
				events.append({"type": "moved", "node_id": _node_id})
		"rotate_left":
			_facing = posmod(_facing - _rotation, 360)
			events.append({"type": "rotated", "facing": _facing})
		"rotate_right":
			_facing = posmod(_facing + _rotation, 360)
			events.append({"type": "rotated", "facing": _facing})
		"take_photo":
			if _album_full():
				success = false
				error = "album_full"
				events.append({"type": "take_photo_failed", "error": "album_full"})
			else:
				var slot_i := _first_empty_slot()
				var node2: Dictionary = _node_by_id(_node_id)
				var stills: Dictionary = node2.get("stills", {})
				var rel = stills.get(str(_facing), null)
				_album[slot_i] = {
					"caption": str(action.get("caption", "")),
					"image_ref": rel if rel != null else "%s@%s" % [_node_id, _facing],
					"node_id": _node_id,
					"facing": _facing,
					"step_taken": _step,
				}
				_photos_taken += 1
				events.append({"type": "photo_taken", "slot": slot_i})
		"delete_photo":
			var slot = action.get("slot", null)
			if slot == null or int(slot) < 0 or int(slot) >= ALBUM_CAPACITY:
				success = false
				error = "invalid_slot"
			elif _album[int(slot)] == null:
				success = false
				error = "slot_empty"
			else:
				_album[int(slot)] = null
				events.append({"type": "photo_deleted", "slot": int(slot)})
		"submit":
			_done = true
			events.append({"type": "submitted"})
		_:
			success = false
			error = "unknown_action"

	if success or _fail_consumes:
		if _budget > 0:
			_budget -= 1
	if _budget <= 0 and not _done:
		_done = true
		events.append({"type": "auto_submit"})
	return _observe(success, error, events)


## Resolve a repo-relative locale path for a Godot process whose cwd is the project.
##
## Purpose:
##     Find data/locales packs when Godot is launched from godot/perseidic_sim.
##
## Usage:
##     Call from reset with the locale_path from the RPC config.
##
## Args:
##     rel: Repo-relative locale directory.
##
## Returns:
##     Absolute or PERSEIDIC_ROOT-prefixed path to the pack.
##
## Side effects:
##     Reads PERSEIDIC_ROOT. When that is empty, globalizes res://../../rel.
func _resolve_locale(rel: String) -> String:
	# Prefer PERSEIDIC_ROOT so headless Godot can find repo data/
	var root := OS.get_environment("PERSEIDIC_ROOT")
	if root != "":
		return "%s/%s" % [root.trim_suffix("/").trim_suffix("\\"), rel]
	# Fallback: walk up from res:// (project is godot/perseidic_sim)
	var guess := ProjectSettings.globalize_path("res://../../%s" % rel)
	return guess


## Find the graph node with the given opaque id.
##
## Purpose:
##     Read edges and stills for the current pose.
##
## Usage:
##     Call after reset has loaded the graph.
##
## Args:
##     id: Opaque node id such as n00.
##
## Returns:
##     The node dictionary, or an empty dictionary when the id is absent.
##
## Side effects:
##     none, unless _graph is not a Dictionary after a failed JSON parse, in which case .get fails.
func _node_by_id(id: String) -> Dictionary:
	for n in _graph.get("nodes", []):
		if str(n.get("id", "")) == id:
			return n
	return {}


## True when every album slot holds a photo.
##
## Purpose:
##     Reject take_photo when no empty slot remains.
##
## Usage:
##     Call from step on take_photo.
##
## Args:
##     none
##
## Returns:
##     True if no slot is null. False if at least one slot is empty.
##
## Side effects:
##     none
func _album_full() -> bool:
	for s in _album:
		if s == null:
			return false
	return true


## Return the lowest empty album index.
##
## Purpose:
##     Choose the slot that take_photo fills.
##
## Usage:
##     Call only after _album_full returned false.
##
## Args:
##     none
##
## Returns:
##     Slot index 0 through 4, or -1 if every slot is filled.
##
## Side effects:
##     none
func _first_empty_slot() -> int:
	for i in range(ALBUM_CAPACITY):
		if _album[i] == null:
			return i
	return -1


## Build the still-missing failure dictionary and log the error.
##
## Purpose:
##     Fail play when the named pack has no still for this facing. Do not invent a frame.
##
## Usage:
##     Call from _load_frame when the path is empty or the file is absent.
##
## Args:
##     rel: Graph still path, or null/empty when the facing has no path.
##
## Returns:
##     Dictionary with still_missing true and still_error text.
##
## Side effects:
##     push_error with the missing-still message.
func _missing_still(rel) -> Dictionary:
	# Fail play when the named pack has no still for this facing. Do not invent a frame.
	var detail := "Named pack is missing a still path for the current facing."
	if rel != null and str(rel) != "":
		detail = "Named pack is missing still %s." % str(rel)
	push_error(detail)
	return {"still_missing": true, "still_error": detail}


## Read the named still, or return a still-missing failure.
##
## Purpose:
##     Serve the pack still. A missing path or missing file is an error, not an empty frame.
##
## Usage:
##     Call from _observe after reset or step.
##
## Args:
##     rel: Graph still path for the current facing, or null.
##
## Returns:
##     {ok: true, frame_base64: ...} on success, or the still_missing dictionary.
##
## Side effects:
##     Reads the still file. Calls _missing_still when the path or file is absent.
func _load_frame(rel) -> Dictionary:
	# Pass the file bytes through. Python derives frame_format from frame_ref.
	if rel == null or str(rel) == "":
		return _missing_still(rel)
	var path := "%s/%s" % [_locale_path, rel]
	if not FileAccess.file_exists(path):
		return _missing_still(rel)
	var bytes := FileAccess.get_file_as_bytes(path)
	return {"ok": true, "frame_base64": Marshalls.raw_to_base64(bytes)}


## Build the observation dictionary for the current pose, including the still.
##
## Purpose:
##     Report budget, album, pose, and the current facing still after reset or step.
##
## Usage:
##     Call at the end of reset and step. Do not substitute an empty frame for a missing still.
##
## Args:
##     success: Whether the action succeeded.
##     error: Failure code, or null.
##     events: Engine events for this result.
##
## Returns:
##     Observation dictionary, including frame_base64 and frame_ref as the pack-relative still path, or a still_missing failure dictionary.
##
## Side effects:
##     Reads the current still through _load_frame. Missing stills fail play.
func _observe(success: bool, error, events: Array) -> Dictionary:
	var node: Dictionary = _node_by_id(_node_id)
	var stills: Dictionary = node.get("stills", {})
	var rel = stills.get(str(_facing))
	var loaded := _load_frame(rel)
	if loaded.get("still_missing", false):
		return loaded
	var frame_b64 := str(loaded.get("frame_base64", ""))
	var slots: Array = []
	for s in _album:
		slots.append(s)
	return {
		"budget_remaining": _budget,
		"album_capacity": ALBUM_CAPACITY,
		"album_slots": slots,
		"pose_node_id": _node_id,
		"pose_facing": _facing,
		"frame_base64": frame_b64,
		"frame_ref": str(rel),
		"done": _done,
		"action_success": success,
		"error": error,
		"events": events,
		"photos_taken_total": _photos_taken,
	}
