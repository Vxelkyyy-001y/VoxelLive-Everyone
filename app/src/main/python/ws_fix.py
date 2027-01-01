"""Perbaikan koneksi Minecraft dan diagnostik WebSocket yang aman."""

import inspect
import threading

_MAX_CAPTURE_BYTES = 16384


def _record(diagnostics, lock, **values):
    with lock:
        diagnostics.update(values)


def _exception_chain_text(exc):
    if exc is None:
        return ""
    parts = []
    seen = set()
    current = exc
    while current is not None and id(current) not in seen and len(parts) < 4:
        seen.add(id(current))
        parts.append("%s: %s" % (type(current).__name__, str(current)))
        current = getattr(current, "__cause__", None) or getattr(current, "__context__", None)
    return " <- ".join(parts)[:300]


def _safe_text(value, limit=120):
    if isinstance(value, bytes):
        value = value.decode("ascii", "replace")
    return str(value or "")[:limit]


def _safe_header(headers, name):
    try:
        return _safe_text(headers.get(name, ""), 80)
    except Exception:
        return ""


def _safe_request_path(target):
    """Keep the path but always discard query strings and fragments."""
    target = _safe_text(target, 300)
    target = target.split("#", 1)[0].split("?", 1)[0]
    if not target:
        return ""
    # Avoid exposing arbitrary long identifiers embedded in unusual paths.
    return target[:80]


def _summarize_http_and_frame(raw):
    """Summarize HTTP metadata and a possible following WS frame without raw secrets."""
    raw = bytes(raw or b"")
    result = {
        "raw_capture_bytes": len(raw),
        "raw_capture_truncated": False,
        "http_header_complete": False,
        "wire_request_method": "",
        "wire_request_path": "",
        "wire_request_http_version": "",
        "wire_request_header_names": "",
        "wire_request_header_bytes": 0,
        "wire_request_extra_bytes": 0,
        "wire_request_upgrade": "",
        "wire_request_connection": "",
        "wire_request_version": "",
        "wire_request_content_length": "",
        "wire_request_transfer_encoding": "",
        "wire_ws_frame_present": False,
        "wire_ws_frame_fin": False,
        "wire_ws_frame_opcode": -1,
        "wire_ws_frame_masked": False,
        "wire_ws_frame_payload_length": -1,
        "wire_ws_frame_complete": False,
        "wire_ws_close_code": -1,
        "wire_ws_close_code_valid": False,
    }
    if not raw:
        return result

    header_end = raw.find(b"\r\n\r\n")
    first_line_end = raw.find(b"\r\n")
    if first_line_end < 0:
        first_line = raw
    else:
        first_line = raw[:first_line_end]

    try:
        parts = first_line.split()
        if len(parts) >= 3:
            result["wire_request_method"] = _safe_text(parts[0], 16)
            result["wire_request_path"] = _safe_request_path(parts[1])
            result["wire_request_http_version"] = _safe_text(parts[2], 16)
    except Exception:
        pass

    if header_end < 0:
        return result

    header_block = raw[:header_end]
    result["http_header_complete"] = True
    result["wire_request_header_bytes"] = header_end + 4
    header_lines = header_block.split(b"\r\n")[1:]
    header_names = []
    safe_values = {}
    for line in header_lines:
        if not line or b":" not in line:
            continue
        name, value = line.split(b":", 1)
        key = name.decode("ascii", "replace").strip().lower()
        if not key:
            continue
        header_names.append(key)
        if key in {
            "upgrade",
            "connection",
            "sec-websocket-version",
            "content-length",
            "transfer-encoding",
        }:
            safe_values[key] = value.decode("ascii", "replace").strip()[:80]

    result["wire_request_header_names"] = ",".join(sorted(set(header_names)))[:300]
    result["wire_request_upgrade"] = safe_values.get("upgrade", "")
    result["wire_request_connection"] = safe_values.get("connection", "")
    result["wire_request_version"] = safe_values.get("sec-websocket-version", "")
    result["wire_request_content_length"] = safe_values.get("content-length", "")
    result["wire_request_transfer_encoding"] = safe_values.get("transfer-encoding", "")

    tail = raw[header_end + 4:]
    result["wire_request_extra_bytes"] = len(tail)
    if len(tail) < 2:
        return result

    first, second = tail[0], tail[1]
    opcode = first & 0x0F
    masked = bool(second & 0x80)
    payload_length = second & 0x7F
    offset = 2

    if payload_length == 126:
        if len(tail) < offset + 2:
            result["wire_ws_frame_present"] = True
            result["wire_ws_frame_opcode"] = opcode
            result["wire_ws_frame_masked"] = masked
            return result
        payload_length = int.from_bytes(tail[offset:offset + 2], "big")
        offset += 2
    elif payload_length == 127:
        if len(tail) < offset + 8:
            result["wire_ws_frame_present"] = True
            result["wire_ws_frame_opcode"] = opcode
            result["wire_ws_frame_masked"] = masked
            return result
        payload_length = int.from_bytes(tail[offset:offset + 8], "big")
        offset += 8

    mask = b""
    if masked:
        if len(tail) < offset + 4:
            result["wire_ws_frame_present"] = True
            result["wire_ws_frame_opcode"] = opcode
            result["wire_ws_frame_masked"] = True
            result["wire_ws_frame_payload_length"] = payload_length
            return result
        mask = tail[offset:offset + 4]
        offset += 4

    result["wire_ws_frame_present"] = True
    result["wire_ws_frame_fin"] = bool(first & 0x80)
    result["wire_ws_frame_opcode"] = opcode
    result["wire_ws_frame_masked"] = masked
    result["wire_ws_frame_payload_length"] = payload_length
    result["wire_ws_frame_complete"] = len(tail) >= offset + payload_length

    if opcode == 0x8 and payload_length >= 2 and len(tail) >= offset + 2:
        code_bytes = bytearray(tail[offset:offset + 2])
        if masked:
            code_bytes[0] ^= mask[0]
            code_bytes[1] ^= mask[1]
        close_code = int.from_bytes(code_bytes, "big")
        valid = (
            1000 <= close_code < 5000
            and close_code not in {1004, 1005, 1006, 1015}
            and not (1016 <= close_code < 3000)
        )
        result["wire_ws_close_code"] = close_code
        result["wire_ws_close_code_valid"] = valid

    return result


def _instrument_connection_class(base_class, diagnostics, diagnostics_lock):
    """Observe accepted TCP connections, parsed requests, and early WS frames."""
    class InstrumentedConnection(base_class):
        def connection_made(self, transport):
            self._voxellive_request_seen = False
            self._voxellive_raw_capture = bytearray()
            self._voxellive_connection_bytes = 0
            result = super().connection_made(transport)
            try:
                peer = transport.get_extra_info("peername")
            except Exception:
                peer = None
            with diagnostics_lock:
                diagnostics["tcp_accept_count"] += 1
                diagnostics["last_tcp_peer"] = str(peer)[:100] if peer is not None else ""
            print("VoxelLive WS: TCP accepted peer=%r" % (peer,), flush=True)
            return result

        def _update_wire_summary(self):
            summary = _summarize_http_and_frame(self._voxellive_raw_capture)
            summary["raw_capture_truncated"] = (
                self._voxellive_connection_bytes > len(self._voxellive_raw_capture)
            )
            with diagnostics_lock:
                diagnostics.update(summary)

        def _capture_protocol_state(self, stage):
            protocol = getattr(self, "protocol", None)
            if protocol is None:
                return

            parser_error = getattr(protocol, "parser_exc", None)
            handshake_error = getattr(protocol, "handshake_exc", None)
            state = getattr(protocol, "state", None)
            state_name = getattr(state, "name", None) or str(state or "")
            received_close = getattr(protocol, "close_rcvd", None)
            close_code = getattr(received_close, "code", -1) if received_close else -1

            parser_text = ""
            handshake_text = ""
            # EOF after a parsed request is a connection-lifecycle event, not
            # evidence that the HTTP request itself was malformed.
            if parser_error is not None and not (
                isinstance(parser_error, EOFError) and self._voxellive_request_seen
            ):
                parser_text = _exception_chain_text(parser_error)
            if handshake_error is not None and not (
                isinstance(handshake_error, EOFError) and self._voxellive_request_seen
            ):
                handshake_text = _exception_chain_text(handshake_error)

            with diagnostics_lock:
                diagnostics["last_protocol_state"] = state_name[:40]
                diagnostics["last_parser_error"] = parser_text
                diagnostics["last_handshake_error"] = handshake_text
                if parser_text or handshake_text:
                    diagnostics["last_protocol_error"] = parser_text or handshake_text
                    diagnostics["last_protocol_error_stage"] = stage
                if close_code is not None:
                    try:
                        diagnostics["last_received_close_code"] = int(close_code)
                    except (TypeError, ValueError):
                        pass

        def process_event(self, event):
            is_request = hasattr(event, "path") and hasattr(event, "headers")
            if is_request:
                self._voxellive_request_seen = True
                path = _safe_request_path(getattr(event, "path", ""))
                headers = getattr(event, "headers", {})
                request_fields = {
                    "request_count": 0,
                    "last_request_path": path,
                    "last_request_upgrade": _safe_header(headers, "Upgrade"),
                    "last_request_connection": _safe_header(headers, "Connection"),
                    "last_request_version": _safe_header(headers, "Sec-WebSocket-Version"),
                }
                with diagnostics_lock:
                    diagnostics["request_count"] += 1
                    request_fields["request_count"] = diagnostics["request_count"]
                    diagnostics.update(request_fields)
                print(
                    "VoxelLive WS: HTTP request parsed path=%r upgrade=%r connection=%r version=%r"
                    % (
                        path,
                        request_fields["last_request_upgrade"],
                        request_fields["last_request_connection"],
                        request_fields["last_request_version"],
                    ),
                    flush=True,
                )
            return super().process_event(event)

        def data_received(self, data):
            chunk = bytes(data)
            self._voxellive_connection_bytes += len(chunk)
            remaining = _MAX_CAPTURE_BYTES - len(self._voxellive_raw_capture)
            if remaining > 0:
                self._voxellive_raw_capture.extend(chunk[:remaining])
            with diagnostics_lock:
                diagnostics["data_received_chunks"] += 1
                diagnostics["data_received_bytes"] += len(chunk)
                diagnostics["last_connection_data_bytes"] = self._voxellive_connection_bytes
                diagnostics["raw_capture_truncated"] = (
                    self._voxellive_connection_bytes > _MAX_CAPTURE_BYTES
                )
            self._update_wire_summary()
            result = super().data_received(data)
            self._capture_protocol_state("data_received")
            return result

        def eof_received(self):
            result = super().eof_received()
            self._capture_protocol_state("eof_received")
            return result

        def connection_lost(self, exc):
            self._capture_protocol_state("connection_lost")
            self._update_wire_summary()
            if not self._voxellive_request_seen:
                connection_bytes = int(self._voxellive_connection_bytes)
                with diagnostics_lock:
                    diagnostics["empty_connection_count"] += 1
                    if connection_bytes == 0:
                        diagnostics["no_data_connection_count"] += 1
                    else:
                        diagnostics["pre_http_data_connection_count"] += 1
                    if exc is not None:
                        diagnostics["last_transport_error"] = (
                            "%s: %s" % (type(exc).__name__, exc)
                        )[:160]
                print(
                    "VoxelLive WS: TCP closed before parsed HTTP request "
                    "(bytes=%s, protocol_error=%r)"
                    % (
                        connection_bytes,
                        diagnostics.get("last_protocol_error", ""),
                    ),
                    flush=True,
                )
            return super().connection_lost(exc)

    InstrumentedConnection.__name__ = "VoxelLiveInstrumentedConnection"
    return InstrumentedConnection


def apply(server):
    original_handler = server.minecraft_handler
    original_serve = server.serve

    diagnostics = {
        "tcp_accept_count": 0,
        "empty_connection_count": 0,
        "no_data_connection_count": 0,
        "pre_http_data_connection_count": 0,
        "data_received_chunks": 0,
        "data_received_bytes": 0,
        "last_connection_data_bytes": 0,
        "raw_capture_bytes": 0,
        "raw_capture_truncated": False,
        "http_header_complete": False,
        "wire_request_method": "",
        "wire_request_path": "",
        "wire_request_http_version": "",
        "wire_request_header_names": "",
        "wire_request_header_bytes": 0,
        "wire_request_extra_bytes": 0,
        "wire_request_upgrade": "",
        "wire_request_connection": "",
        "wire_request_version": "",
        "wire_request_content_length": "",
        "wire_request_transfer_encoding": "",
        "wire_ws_frame_present": False,
        "wire_ws_frame_fin": False,
        "wire_ws_frame_opcode": -1,
        "wire_ws_frame_masked": False,
        "wire_ws_frame_payload_length": -1,
        "wire_ws_frame_complete": False,
        "wire_ws_close_code": -1,
        "wire_ws_close_code_valid": False,
        "request_count": 0,
        "process_request_count": 0,
        "rejected_count": 0,
        "last_tcp_peer": "",
        "last_request_path": "",
        "last_request_upgrade": "",
        "last_request_connection": "",
        "last_request_version": "",
        "last_response_status": -1,
        "last_response_reason": "",
        "last_transport_error": "",
        "last_parser_error": "",
        "last_handshake_error": "",
        "last_protocol_error": "",
        "last_protocol_error_stage": "",
        "last_protocol_state": "",
        "last_received_close_code": -1,
        "pre_handshake_error": "",
        "instrumentation_error": "",
        "instrumentation_installed": False,
        "handshake_count": 0,
        "active": False,
        "last_close_code": -1,
        "last_close_reason": "",
        "last_error": "",
    }
    diagnostics_lock = threading.RLock()
    server.voxellive_ws_diagnostics = diagnostics
    server.voxellive_ws_diagnostics_lock = diagnostics_lock

    async def handler(websocket, *args):
        with diagnostics_lock:
            diagnostics["handshake_count"] += 1
            diagnostics["active"] = True
            diagnostics["last_error"] = ""
        print(
            "VoxelLive WS: WebSocket handshake accepted "
            "(count=%s, peer=%r)"
            % (
                diagnostics["handshake_count"],
                getattr(websocket, "remote_address", None),
            ),
            flush=True,
        )

        # A new authenticated Minecraft client replaces the previous socket.
        if server.ACTIVE_USER_ID:
            with server.state_lock:
                old = server.mc_socket
                if old is not websocket:
                    server.mc_socket = None

            if old is not None and old is not websocket:
                transport = getattr(old, "transport", None)
                abort = getattr(transport, "abort", None)
                if callable(abort):
                    abort()

        try:
            return await original_handler(websocket, *args)
        except BaseException as exc:
            with diagnostics_lock:
                diagnostics["last_error"] = ("%s: %s" % (type(exc).__name__, exc))[:160]
            print(
                "VoxelLive WS: handler error %s: %s"
                % (type(exc).__name__, str(exc)[:160]),
                flush=True,
            )
            raise
        finally:
            close_code = getattr(websocket, "close_code", None)
            close_reason = getattr(websocket, "close_reason", "") or ""
            with diagnostics_lock:
                diagnostics["active"] = False
                diagnostics["last_close_code"] = (
                    int(close_code) if close_code is not None else -1
                )
                diagnostics["last_close_reason"] = str(close_reason)[:120]
            print(
                "VoxelLive WS: connection closed (code=%r, reason=%r)"
                % (close_code, str(close_reason)[:120]),
                flush=True,
            )

    def serve(*args, **kwargs):
        kwargs["ping_timeout"] = 60
        existing_process_request = kwargs.get("process_request")
        existing_process_response = kwargs.get("process_response")

        async def diagnostic_process_request(connection, request):
            with diagnostics_lock:
                diagnostics["process_request_count"] += 1
                diagnostics["pre_handshake_error"] = ""
            if existing_process_request is None:
                return None
            try:
                result = existing_process_request(connection, request)
                if inspect.isawaitable(result):
                    result = await result
                return result
            except Exception as exc:
                _record(
                    diagnostics,
                    diagnostics_lock,
                    pre_handshake_error=("%s: %s" % (type(exc).__name__, exc))[:160],
                )
                raise

        async def diagnostic_process_response(connection, request, response):
            result = None
            if existing_process_response is not None:
                try:
                    result = existing_process_response(connection, request, response)
                    if inspect.isawaitable(result):
                        result = await result
                except Exception as exc:
                    _record(
                        diagnostics,
                        diagnostics_lock,
                        pre_handshake_error=("%s: %s" % (type(exc).__name__, exc))[:160],
                    )
                    raise

            observed = result if result is not None else response
            status = getattr(observed, "status_code", None)
            try:
                status = int(status) if status is not None else -1
            except (TypeError, ValueError):
                status = -1
            reason = str(getattr(observed, "reason_phrase", "") or "")[:120]
            with diagnostics_lock:
                diagnostics["last_response_status"] = status
                diagnostics["last_response_reason"] = reason
                if status >= 0 and status != 101:
                    diagnostics["rejected_count"] += 1
            print(
                "VoxelLive WS: HTTP handshake response status=%s reason=%r"
                % (status, reason),
                flush=True,
            )
            return result

        try:
            from websockets.asyncio.server import ServerConnection

            base_connection = kwargs.get("create_connection") or ServerConnection
            if not isinstance(base_connection, type):
                raise TypeError("create_connection bukan class ServerConnection")
            kwargs["create_connection"] = _instrument_connection_class(
                base_connection, diagnostics, diagnostics_lock
            )
            kwargs["process_request"] = diagnostic_process_request
            kwargs["process_response"] = diagnostic_process_response
            with diagnostics_lock:
                diagnostics["instrumentation_installed"] = True
                diagnostics["instrumentation_error"] = ""
        except Exception as exc:
            with diagnostics_lock:
                diagnostics["instrumentation_installed"] = False
                diagnostics["instrumentation_error"] = (
                    "%s: %s" % (type(exc).__name__, exc)
                )[:160]
            print(
                "VoxelLive WS: diagnostic hooks unavailable: %s: %s"
                % (type(exc).__name__, str(exc)[:160]),
                flush=True,
            )

        return original_serve(*args, **kwargs)

    server.minecraft_handler = handler
    server.serve = serve
