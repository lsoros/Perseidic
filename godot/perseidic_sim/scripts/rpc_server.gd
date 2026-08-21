extends Node
## Length-prefixed JSON TCP server (protocol_version 1). Mirrors Python GodotBridgeSim.

const HOST := "127.0.0.1"
const PORT := 8765

var _server: TCPServer
var _client: StreamPeerTCP
var _buffer: PackedByteArray = PackedByteArray()
var _world: Node


func _ready() -> void:
	_world = $StillGraphWorld
	_server = TCPServer.new()
	var err := _server.listen(PORT, HOST)
	if err != OK:
		push_error("Perseidic RPC listen failed on %s:%s (%s)" % [HOST, PORT, err])
	else:
		print("Perseidic RPC listening on %s:%s" % [HOST, PORT])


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


func _handle(msg: Dictionary) -> void:
	var req_id: int = int(msg.get("id", 0))
	var mtype := str(msg.get("type", ""))
	var result: Dictionary
	match mtype:
		"reset":
			result = _world.reset(msg.get("config", {}))
		"step":
			result = _world.step(msg.get("action", {}))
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


func _read_u32_be(bytes: PackedByteArray) -> int:
	return (bytes[0] << 24) | (bytes[1] << 16) | (bytes[2] << 8) | bytes[3]
