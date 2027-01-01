"""Perbaikan koneksi Minecraft dan diagnostik tahap TCP / HTTP Upgrade / WebSocket."""

import inspect
import threading


def _record(diagnostics, lock, **values):
    with lock:
        diagnostics.update(values)


def _instrument_connection_class(base_class, diagnostics, diagnostics_lock):
    """Count TCP accepts before an HTTP WebSocket request is parsed."""
    class InstrumentedConnection(base_class):
        def connection_made(self, transport):
            self._voxellive_request_seen = False
            self._voxellive_connection_bytes = 0
            self._voxellive_first_data = bytearray()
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

        def data_received(self, data):
            chunk = bytes(data)
            self._voxellive_connection_bytes += len(chunk)
            if len(self._voxellive_first_data) < 16 and chunk:
                remaining = 16 - len(self._voxellive_first_data)
                self._voxellive_first_data.extend(chunk[:remaining])

            prefix = bytes(self._voxellive_first_data)
            data_kind = _classify_raw_prefix(prefix)
            with diagnostics_lock:
                diagnostics["data_received_chunks"] += 1
                diagnostics["data_received_bytes"] += len(chunk)
                diagnostics["last_connection_data_bytes"] = self._voxellive_connection_bytes
                diagnostics["last_data_kind"] = data_kind
                diagnostics["last_data_prefix_hex"] = prefix.hex()
            return super().data_received(data)

        def _capture_protocol_error(self, stage):
            protocol = getattr(self, "protocol", None)
            handshake_error = getattr(protocol, "handshake_exc", None)
            parser_error = getattr(protocol, "parser_exc", None)
            error_text = _exception_chain_text(handshake_error or parser_error)
            if error_text:
                with diagnostics_lock:
                    diagnostics["last_protocol_error"] = error_text
                    diagnostics["last_protocol_error_stage"] = stage
                print(
                    "VoxelLive WS: protocol parse error at %s: %s"
                    % (stage, error_text),
                    flush=True,
                )

        def data_received(self, data):
            chunk = bytes(data)
            self._voxellive_connection_bytes += len(chunk)
            if len(self._voxellive_first_data) < 16 and chunk:
                remaining = 16 - len(self._voxellive_first_data)
                self._voxellive_first_data.extend(chunk[:remaining])

            prefix = bytes(self._voxellive_first_data)
            data_kind = _classify_raw_prefix(prefix)
            with diagnostics_lock:
                diagnostics["data_received_chunks"] += 1
                diagnostics["data_received_bytes"] += len(chunk)
                diagnostics["last_connection_data_bytes"] = self._voxellive_connection_bytes
                diagnostics["last_data_kind"] = data_kind
                diagnostics["last_data_prefix_hex"] = prefix.hex()
            result = super().data_received(data)
            self._capture_protocol_error("data_received")
            return result

        def eof_received(self):
            result = super().eof_received()
            self._capture_protocol_error("eof_received")
            return result

        def connection_lost(self, exc):
            self._capture_protocol_error("connection_lost")
            if not getattr(self, "_voxellive_request_seen", False):
                connection_bytes = int(getattr(self, "_voxellive_connection_bytes", 0))
                with diagnostics_lock:
                    diagnostics["empty_connection_count"] += 1
                    if connection_bytes == 0:
                        diagnostics["no_data_connection_count"] += 1
                        diagnostics["last_data_kind"] = "NO_DATA"
                        diagnostics["last_data_prefix_hex"] = ""
                    else:
                        diagnostics["pre_http_data_connection_count"] += 1
                    if exc is not None:
                        diagnostics["last_transport_error"] = (
                            "%s: %s" % (type(exc).__name__, exc)
                        )[:160]
                print(
                    "VoxelLive WS: TCP closed before HTTP request "
                    "(bytes=%s, prefix=%s, error=%r)"
                    % (connection_bytes, bytes(self._voxellive_first_data).hex(), exc),
                    flush=True,
                )
            return super().connection_lost(exc)

    InstrumentedConnection.__name__ = "VoxelLiveInstrumentedConnection"
    return InstrumentedConnection


def _header_value(headers, name):
    try:
        return str(headers.get(name, ""))[:120]
    except Exception:
        return ""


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
    return " <- ".join(parts)[:240]


def _classify_raw_prefix(prefix):
    if not prefix:
        return "NO_DATA"
    known = (
        (b"GET ", "HTTP_GET"),
        (b"POST ", "HTTP_POST"),
        (b"HEAD ", "HTTP_HEAD"),
        (b"OPTIONS ", "HTTP_OPTIONS"),
        (b"CONNECT ", "HTTP_CONNECT"),
        (b"PRI *", "HTTP2_PREFACE"),
    )
    for signature, label in known:
        if prefix.startswith(signature):
            return label
    if len(prefix) < 4 and any(signature.startswith(prefix) for signature, _ in known):
        return "PARTIAL"
    return "NON_HTTP_OR_UNKNOWN"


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
        "last_data_kind": "NO_DATA",
        "last_data_prefix_hex": "",
        "request_count": 0,
        "rejected_count": 0,
        "last_tcp_peer": "",
        "last_request_path": "",
        "last_request_upgrade": "",
        "last_request_connection": "",
        "last_request_version": "",
        "last_response_status": -1,
        "last_response_reason": "",
        "last_transport_error": "",
        "last_protocol_error": "",
        "last_protocol_error_stage": "",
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
        # This handler is reached only after the WebSocket opening handshake.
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
        # This works for both loopback and LAN bind addresses.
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
        # Allow Minecraft time to recover after brief Android background pauses.
        kwargs["ping_timeout"] = 60

        existing_process_request = kwargs.get("process_request")
        existing_process_response = kwargs.get("process_response")

        async def diagnostic_process_request(connection, request):
            try:
                connection._voxellive_request_seen = True
            except Exception:
                pass
            request_path = str(getattr(request, "path", ""))[:120]
            headers = getattr(request, "headers", {})
            fields = {
                "last_request_path": request_path,
                "last_request_upgrade": _header_value(headers, "Upgrade"),
                "last_request_connection": _header_value(headers, "Connection"),
                "last_request_version": _header_value(headers, "Sec-WebSocket-Version"),
            }
            with diagnostics_lock:
                diagnostics["request_count"] += 1
                diagnostics.update(fields)
                diagnostics["pre_handshake_error"] = ""
            print(
                "VoxelLive WS: HTTP Upgrade request path=%r upgrade=%r connection=%r version=%r"
                % (
                    fields["last_request_path"],
                    fields["last_request_upgrade"],
                    fields["last_request_connection"],
                    fields["last_request_version"],
                ),
                flush=True,
            )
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

        # websockets 15.x exposes hooks at the exact HTTP Upgrade boundary.
        # Preserve existing callbacks by chaining them rather than replacing them.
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
            # Keep the original server startup available even if diagnostics
            # cannot be installed on an unexpected websockets implementation.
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
