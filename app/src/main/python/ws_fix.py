"""Perbaikan koneksi Minecraft: /connect baru menggantikan koneksi lama."""


def apply(server):
    original_handler = server.minecraft_handler
    original_serve = server.serve

    async def handler(socket, *args):
        # Hanya untuk mode lokal (127.0.0.1) dan setelah login.
        if server.MC_HOST == "127.0.0.1" and server.ACTIVE_USER_ID:
            with server.state_lock:
                old = server.mc_socket
                server.mc_socket = None
            if old is not None and old is not socket:
                # Putus langsung: koneksi lama mungkin sudah tidak menjawab.
                old.transport.abort()
        await original_handler(socket, *args)

    def serve(*args, **kwargs):
        # Beri waktu lebih lama saat Minecraft dibekukan sebentar oleh Android.
        kwargs["ping_timeout"] = 60
        return original_serve(*args, **kwargs)

    server.minecraft_handler = handler
    server.serve = serve
