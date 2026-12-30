extends Node
## Length-prefixed JSON TCP server (protocol_version 1). Mirrors Python GodotBridgeSim.
##
## The Godot project attaches this node so the Python bridge can reset, step, and close.

const HOST := "127.0.0.1"
const PORT := 8765  # TCP port the Python GodotBridgeSim connects to

var _server: TCPServer
var _client: StreamPeerTCP
var _buffer: PackedByteArray = PackedByteArray()
var _world: Node


## Start the TCP listener and bind the still-graph world node.
##
## Purpose:
##     Open protocol_version 1 on HOST:PORT so the Python bridge can connect.
##
## Usage:
##     Godot calls this when the node enters the tree. Do not call it from Python.
##
## Args:
##     none
##
## Returns:
##     none
##
## Side effects:
##     Stores $StillGraphWorld. Listens on HOST:PORT. Prints success or push_error on listen failure.
func _ready() -> void:
	_world = $StillGraphWorld
	_server = TCPServer.new()
	var err := _server.listen(PORT, HOST)
	if err != OK:
		push_error("Perseidic RPC listen failed on %s:%s (%s)" % [HOST, PORT, err])
	else:
		print("Perseidic RPC listening on %s:%s" % [HOST, PORT])


## Accept a client, poll the socket, and hand complete bytes to the message parser.
##
## Purpose:
##     Keep the RPC connection moving once per frame.
##
## Usage:
##     Godot calls this every frame. _delta is unused.
##
## Args:
##     _delta: Frame delta in seconds. Unused.
##
## Returns:
##     none
##
## Side effects:
##     May accept a new client, clear the receive buffer, and append bytes. Disconnects the stored client on error or none status. Calls _try_handle_messages when bytes arrive.
func _process(_delta: float) -> void:
	if _server and _server.is_connection_available():
		_client = _server.take_connection()
		_buffer.clear()
		print("Perseidic RPC client connected")
	if _client == null:
		return
	_client.poll()
	var status := _client.get_status()
	if status != StreamPeerTCP.STATUS_CONNECTED:
		if status == StreamPeerTCP.STATUS_ERROR or status == StreamPeerTCP.STATUS_NONE:
			_client = null
			_buffer.clear()
		return
	var avail := _client.get_available_bytes()
	if avail > 0:
		var chunk := _client.get_data(avail)
		if chunk[0] == OK:
			_buffer.append_array(chunk[1])
			_try_handle_messages()


## Parse complete length-prefixed JSON frames from the receive buffer.
##
## Purpose:
##     Turn buffered bytes into RPC dictionaries and dispatch each one.
##
## Usage:
##     Call from _process after new bytes arrive. Incomplete frames stay in the buffer.
##
## Args:
##     none
##
## Returns:
##     none
##
## Side effects:
##     Consumes complete frames from _buffer. Sends a bad_json error result when a frame is not a dictionary. Calls _handle for valid dictionaries.
func _try_handle_messages() -> void:
	while _buffer.size() >= 4:
		var length := _read_u32_be(_buffer.slice(0, 4))
		if _buffer.size() < 4 + length:
			return
		var payload := _buffer.slice(4, 4 + length)
		_buffer = _buffer.slice(4 + length)
		var text := payload.get_string_from_utf8()
		var msg = JSON.parse_string(text)
		if typeof(msg) != TYPE_DICTIONARY:
			_send({"type": "result", "protocol_version": 1, "id": 0, "ok": false, "error": "bad_json"})
			continue
		_handle(msg)


## Dispatch reset, step, close, or an unknown type.
##
## Purpose:
##     Map one RPC dictionary onto the still-graph world and send a result frame.
##
## Usage:
##     Call from _try_handle_messages for each valid dictionary.
##
## Args:
##     msg: Parsed RPC dictionary with type, id, and optional config or action.
##
## Returns:
##     none
##
## Side effects:
##     Calls world reset or step. Sends a failed result when locale_path or a still is missing. On close, sends a result, disconnects the client, and clears _client. Unknown types send unknown_type.
func _handle(msg: Dictionary) -> void:
	var req_id: int = int(msg.get("id", 0))
	var mtype := str(msg.get("type", ""))
	var result: Dictionary
	match mtype:
		"reset":
			result = _world.reset(msg.get("config", {}))
			if result.get("locale_path_missing", false):
				_send({"type": "result", "protocol_version": 1, "id": req_id, "ok": false, "error": "locale_path is required"})
				return
			if result.get("still_missing", false):
				_send({"type": "result", "protocol_version": 1, "id": req_id, "ok": false, "error": str(result.get("still_error", "missing_still"))})
				return
		"step":
			result = _world.step(msg.get("action", {}))
			if result.get("still_missing", false):
				_send({"type": "result", "protocol_version": 1, "id": req_id, "ok": false, "error": str(result.get("still_error", "missing_still"))})
				return
		"close":
			result = {"budget_remaining": 0, "done": true, "action_success": true, "events": [{"type": "close"}]}
			_send({"type": "result", "protocol_version": 1, "id": req_id, "ok": true, "payload": result})
			if _client:
				_client.disconnect_from_host()
			_client = null
			return
		_:
			_send({"type": "result", "protocol_version": 1, "id": req_id, "ok": false, "error": "unknown_type"})
			return
	_send({"type": "result", "protocol_version": 1, "id": req_id, "ok": true, "payload": result})


## Write one length-prefixed JSON object to the connected client.
##
## Purpose:
##     Frame an RPC result for the Python bridge.
##
## Usage:
##     Call from _handle or _try_handle_messages. Does nothing when no client is connected.
##
## Args:
##     obj: Result dictionary to serialize.
##
## Returns:
##     none
##
## Side effects:
##     Writes a 4-byte big-endian length and UTF-8 JSON to _client when it is not null.
func _send(obj: Dictionary) -> void:
	if _client == null:
		return
	var text := JSON.stringify(obj)
	var data := text.to_utf8_buffer()
	var header := PackedByteArray()
	header.resize(4)
	var n := data.size()
	header[0] = (n >> 24) & 255
	header[1] = (n >> 16) & 255
	header[2] = (n >> 8) & 255
	header[3] = n & 255
	_client.put_data(header)
	_client.put_data(data)


## Decode a 4-byte big-endian unsigned length.
##
## Purpose:
##     Read the frame length prefix the Python bridge wrote.
##
## Usage:
##     Call from _try_handle_messages on the first 4 buffer bytes.
##
## Args:
##     bytes: At least 4 bytes, most significant byte first.
##
## Returns:
##     Payload length in bytes.
##
## Side effects:
##     none
func _read_u32_be(bytes: PackedByteArray) -> int:
	return (bytes[0] << 24) | (bytes[1] << 16) | (bytes[2] << 8) | bytes[3]
