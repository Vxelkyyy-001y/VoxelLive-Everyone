"""Per-installation outbound tunnel for VoxelLive remote Minecraft WebSockets.

The phone remains the Minecraft WebSocket host. This module only creates an
outbound WSS control connection and bridges one remote peer to the existing
local VoxelLive WebSocket listener.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import secrets
import threading
import time
import uuid
from pathlib import Path
from typing import Any

DEFAULT_RELAY_URL = "https://voxellive-remote-relay.zyuwafiqillah.workers.dev"
LOCAL_MINECRAFT_URL = "ws://127.0.0.1:6464"
MAX_REMOTE_CLIENTS = 1
MAX_FRAME_BYTES = 4 * 1024 * 1024


def _normalise_base_url(value: str) -> str:
    value = str(value or DEFAULT_RELAY_URL).strip().rstrip("/")
    if value.startswith("wss://"):
        value = "https://" + value[6:]
    if value.startswith("ws://"):
        value = "http://" + value[5:]
    if not value.startswith(("https://", "http://")):
        raise ValueError("Remote Relay URL harus menggunakan HTTPS.")
    if value.startswith("http://") and "localhost" not in value and "127.0.0.1" not in value:
        raise ValueError("Remote Relay publik wajib menggunakan HTTPS.")
    return value


def _load_or_create_config(path: Path, relay_url: str) -> dict[str, str]:
    path.parent.mkdir(parents=True, exist_ok=True)
    config: dict[str, Any] = {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            config = loaded
    except (OSError, ValueError, TypeError):
        config = {}

    room_id = str(config.get("room_id") or "").lower()
    host_token = str(config.get("host_token") or "")
    if len(room_id) != 32 or any(ch not in "0123456789abcdef" for ch in room_id):
        room_id = uuid.uuid4().hex
    if len(host_token) < 32:
        host_token = secrets.token_urlsafe(48)

    result = {
        "room_id": room_id,
        "host_token": host_token,
        "relay_url": _normalise_base_url(config.get("relay_url") or relay_url),
    }
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(result, indent=2), encoding="utf-8")
    os.replace(str(temporary), str(path))
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return result


def _decode_payload(packet: dict[str, Any]) -> str | bytes:
    if packet.get("binary"):
        value = str(packet.get("payload") or "")
        data = base64.b64decode(value, validate=True)
        if len(data) > MAX_FRAME_BYTES:
            raise ValueError("Remote frame terlalu besar.")
        return data
    value = str(packet.get("payload") or "")
    if len(value.encode("utf-8")) > MAX_FRAME_BYTES:
        raise ValueError("Remote frame terlalu besar.")
    return value


def _encode_payload(connection_id: str, payload: str | bytes) -> dict[str, Any]:
    if isinstance(payload, bytes):
        if len(payload) > MAX_FRAME_BYTES:
            raise ValueError("Local frame terlalu besar.")
        return {
            "type": "data",
            "id": connection_id,
            "binary": True,
            "payload": base64.b64encode(payload).decode("ascii"),
        }
    if len(payload.encode("utf-8")) > MAX_FRAME_BYTES:
        raise ValueError("Local frame terlalu besar.")
    return {"type": "data", "id": connection_id, "binary": False, "payload": payload}


class RemoteRelayManager:
    """Owns a stable room ID and reconnecting host tunnel for one VoxelLive install."""

    def __init__(self) -> None:
        self.server = None
        self.data_dir: Path | None = None
        self.config: dict[str, str] = {}
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.RLock()
        self._status = "starting"
        self._detail = "Menyiapkan Remote WebSocket Relay."
        self._connected_since = 0.0
        self._remote_clients = 0
        self._last_error = ""

    def bind(self, server, data_dir: str | Path) -> None:
        self.server = server
        self.data_dir = Path(data_dir)
        relay_url = os.environ.get("VOXELLIVE_REMOTE_RELAY_URL", DEFAULT_RELAY_URL)
        self.config = _load_or_create_config(self.data_dir / "remote_websocket.json", relay_url)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._thread_main,
            name="VoxelLive-Remote-WebSocket",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _set_status(self, status: str, detail: str, error: str = "") -> None:
        with self._lock:
            self._status = status
            self._detail = str(detail)[:240]
            self._last_error = str(error)[:240] if error else ""

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            status = self._status
            detail = self._detail
            clients = self._remote_clients
            last_error = self._last_error
        relay_base = self.config.get("relay_url", DEFAULT_RELAY_URL)
        relay_host = relay_base.replace("https://", "wss://").replace("http://", "ws://")
        room_id = self.config.get("room_id", "")
        join_url = f"{relay_host}/join/{room_id}" if room_id else ""
        return {
            "ok": True,
            "status": status,
            "detail": detail,
            "remote_clients": clients,
            "max_remote_clients": MAX_REMOTE_CLIENTS,
            "join_url": join_url,
            "connect_command": f"/connect {join_url}" if join_url else "",
            "last_error": last_error,
        }

    def _host_url(self) -> str:
        relay_base = self.config["relay_url"].replace("https://", "wss://").replace("http://", "ws://")
        return f"{relay_base}/host/{self.config['room_id']}?token={self.config['host_token']}"

    def _thread_main(self) -> None:
        try:
            asyncio.run(self._run())
        except Exception as exc:
            self._set_status("error", "Remote Relay berhenti karena kesalahan runtime.", str(exc))

    async def _run(self) -> None:
        import websockets

        delay = 2
        while not self._stop.is_set():
            self._set_status("connecting", "Menghubungkan VoxelLive ke Cloudflare Remote Relay...")
            try:
                async with websockets.connect(
                    self._host_url(),
                    open_timeout=15,
                    close_timeout=5,
                    ping_interval=20,
                    ping_timeout=30,
                    max_size=MAX_FRAME_BYTES,
                    compression=None,
                ) as tunnel:
                    delay = 2
                    self._set_status("connected", "Remote Relay online. Bagikan command kepada teman tepercaya.")
                    await self._serve_tunnel(tunnel)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                message = f"{type(exc).__name__}: {str(exc)[:180]}"
                self._set_status("reconnecting", "Remote Relay terputus; mencoba menyambung ulang.", message)
            await asyncio.sleep(delay)
            delay = min(60, delay * 2)

    async def _serve_tunnel(self, tunnel) -> None:
        import websockets

        sessions: dict[str, Any] = {}
        reader_tasks: dict[str, asyncio.Task] = {}
        send_lock = asyncio.Lock()

        async def send_packet(packet: dict[str, Any]) -> None:
            async with send_lock:
                await tunnel.send(json.dumps(packet, separators=(",", ":")))

        async def close_session(connection_id: str, code: int = 1000, reason: str = "") -> None:
            local = sessions.pop(connection_id, None)
            task = reader_tasks.pop(connection_id, None)
            if task and task is not asyncio.current_task():
                task.cancel()
            if local is not None:
                try:
                    await local.close(code=code, reason=str(reason)[:120])
                except Exception:
                    pass
            with self._lock:
                self._remote_clients = len(sessions)

        async def pump_local_to_tunnel(connection_id: str, local_socket) -> None:
            try:
                async for payload in local_socket:
                    await send_packet(_encode_payload(connection_id, payload))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await send_packet({
                    "type": "close",
                    "id": connection_id,
                    "code": 1011,
                    "reason": f"Local WebSocket error: {type(exc).__name__}",
                })
            finally:
                await close_session(connection_id, 1000, "Local WebSocket closed.")

        async def open_local(packet: dict[str, Any]) -> None:
            connection_id = str(packet.get("id") or "")
            if not connection_id or connection_id in sessions:
                return
            if len(sessions) >= MAX_REMOTE_CLIENTS:
                await send_packet({"type": "open_error", "id": connection_id, "message": "VoxelLive hanya mendukung satu koneksi Minecraft remote pada tahap ini."})
                return

            protocols = packet.get("protocols")
            if not isinstance(protocols, list):
                protocols = []
            protocols = [str(item)[:128] for item in protocols[:8] if isinstance(item, str) and item]
            try:
                local_socket = await websockets.connect(
                    LOCAL_MINECRAFT_URL,
                    subprotocols=protocols or None,
                    open_timeout=10,
                    close_timeout=5,
                    ping_interval=20,
                    ping_timeout=30,
                    max_size=MAX_FRAME_BYTES,
                    compression=None,
                )
                sessions[connection_id] = local_socket
                with self._lock:
                    self._remote_clients = len(sessions)
                await send_packet({"type": "opened", "id": connection_id})
                reader_tasks[connection_id] = asyncio.create_task(
                    pump_local_to_tunnel(connection_id, local_socket),
                    name=f"VoxelLive-Remote-Peer-{connection_id[:8]}",
                )
            except Exception as exc:
                await send_packet({
                    "type": "open_error",
                    "id": connection_id,
                    "message": f"Local Minecraft WebSocket tidak dapat dibuka: {type(exc).__name__}: {str(exc)[:120]}",
                })

        try:
            async for raw in tunnel:
                if not isinstance(raw, str):
                    continue
                try:
                    packet = json.loads(raw)
                except (ValueError, TypeError):
                    continue
                if not isinstance(packet, dict):
                    continue
                kind = packet.get("type")
                connection_id = str(packet.get("id") or "")

                if kind == "open":
                    asyncio.create_task(open_local(packet))
                elif kind == "data":
                    local_socket = sessions.get(connection_id)
                    if local_socket is not None:
                        try:
                            await local_socket.send(_decode_payload(packet))
                        except Exception:
                            await close_session(connection_id, 1011, "Gagal meneruskan data ke Minecraft.")
                elif kind == "close":
                    await close_session(
                        connection_id,
                        int(packet.get("code") or 1000),
                        str(packet.get("reason") or "Remote client disconnected."),
                    )
        finally:
            for connection_id in list(sessions):
                await close_session(connection_id, 1001, "Remote Relay tunnel closed.")
            for task in list(reader_tasks.values()):
                task.cancel()
            if reader_tasks:
                await asyncio.gather(*reader_tasks.values(), return_exceptions=True)
            with self._lock:
                self._remote_clients = 0


REMOTE_RELAY = RemoteRelayManager()
