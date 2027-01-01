"""Perbaikan koneksi Minecraft dan diagnostik handshake WebSocket."""

import threading


def apply(server):
    original_handler = server.minecraft_handler
    original_serve = server.serve

    diagnostics = {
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
        # This handler is called only after the WebSocket HTTP upgrade succeeds.
        # A counter here therefore distinguishes an open TCP port from a real
        # WebSocket handshake accepted by VoxelLive.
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
        return original_serve(*args, **kwargs)

    server.minecraft_handler = handler
    server.serve = serve
