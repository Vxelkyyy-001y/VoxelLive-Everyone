"""Perbaikan koneksi Minecraft untuk loopback dan perangkat LAN."""


def apply(server):
    original_handler = server.minecraft_handler
    original_serve = server.serve

    async def handler(websocket, *args):
        # A new authenticated Minecraft client replaces the previous socket.
        # This must work for both 127.0.0.1 and the LAN bind address 0.0.0.0.
        if server.ACTIVE_USER_ID:
            with server.state_lock:
                old = server.mc_socket
                if old is not websocket:
                    server.mc_socket = None

            if old is not None and old is not websocket:
                # Abort immediately because a stale socket may no longer answer.
                transport = getattr(old, "transport", None)
                abort = getattr(transport, "abort", None)
                if callable(abort):
                    abort()

        return await original_handler(websocket, *args)

    def serve(*args, **kwargs):
        # Allow Minecraft time to recover after brief Android background pauses.
        kwargs["ping_timeout"] = 60
        return original_serve(*args, **kwargs)

    server.minecraft_handler = handler
    server.serve = serve
