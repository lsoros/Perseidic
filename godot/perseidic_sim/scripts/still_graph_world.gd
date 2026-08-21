extends Node
## Still-graph world stub. Prefer editing this for nav/album rules that must match Python inprocess twin.

const ALBUM_CAPACITY := 5

var _locale_path: String = ""
var _graph: Dictionary = {}
var _max_steps: int = 120
var _rotation: int = 90
var _fail_consumes: bool = true
var _budget: int = 120
var _node_id: String = ""
var _facing: int = 0
var _album: Array = []
var _photos_taken: int = 0
var _done: bool = false


func reset(config: Dictionary) -> Dictionary:
	_max_steps = int(config.get("max_steps", 120))
	_rotation = int(config.get("rotation_degrees", 90))
	_fail_consumes = bool(config.get("fail_actions_consume_budget", true))
	# Locale path is repo-relative; Godot often runs with project as cwd — resolve via env or absolute.
	var rel: String = str(config.get("locale_path", "data/locales/bushwick"))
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
	_done = false
	return _observe(true, null, [{"type": "reset"}])


func step(action: Dictionary) -> Dictionary:
	if _done:
		return _observe(false, "episode_already_done", [{"type": "rejected", "reason": "episode_already_done"}])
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


func _resolve_locale(rel: String) -> String:
	# Prefer PERSEIDIC_ROOT so headless Godot can find repo data/
	var root := OS.get_environment("PERSEIDIC_ROOT")
	if root != "":
		return "%s/%s" % [root.trim_suffix("/").trim_suffix("\\"), rel]
	# Fallback: walk up from res:// (project is godot/perseidic_sim)
	var guess := ProjectSettings.globalize_path("res://../../%s" % rel)
	return guess


func _node_by_id(id: String) -> Dictionary:
	for n in _graph.get("nodes", []):
		if str(n.get("id", "")) == id:
			return n
	return {}


func _album_full() -> bool:
	for s in _album:
		if s == null:
			return false
	return true


func _first_empty_slot() -> int:
	for i in range(ALBUM_CAPACITY):
		if _album[i] == null:
			return i
	return -1


func _observe(success: bool, error, events: Array) -> Dictionary:
	var node: Dictionary = _node_by_id(_node_id)
	var stills: Dictionary = node.get("stills", {})
	var rel = stills.get(str(_facing), null)
	var frame_b64 := ""
	if rel != null:
		var path := "%s/%s" % [_locale_path, rel]
		if FileAccess.file_exists(path):
			var bytes := FileAccess.get_file_as_bytes(path)
			frame_b64 = Marshalls.raw_to_base64(bytes)
	var slots: Array = []
	for s in _album:
		slots.append(s)
	return {
		"budget_remaining": _budget,
		"album_capacity": ALBUM_CAPACITY,
		"album_slots": slots,
		"pose_node_id": _node_id,
		"pose_facing": _facing,
		"frame_png_base64": frame_b64,
		"done": _done,
		"action_success": success,
		"error": error,
		"events": events,
		"photos_taken_total": _photos_taken,
	}
