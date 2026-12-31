const ROOM_RE = /^[a-f0-9]{32}$/;
const MAX_REMOTE_CLIENTS = 1;
const MAX_QUEUED_FRAMES = 64;
const MAX_QUEUED_BYTES = 1024 * 1024;

function json(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" },
  });
}

function isUpgrade(request) {
  return String(request.headers.get("Upgrade") || "").toLowerCase() === "websocket";
}

function encodeBase64(buffer) {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  for (let offset = 0; offset < bytes.length; offset += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + 0x8000));
  }
  return btoa(binary);
}

function decodeBase64(value) {
  const binary = atob(String(value || ""));
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
  return bytes;
}

function closeSocket(socket, code = 1000, reason = "") {
  try {
    if (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING) {
      socket.close(code, reason.slice(0, 120));
    }
  } catch {}
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/health" && request.method === "GET") {
      return json({ ok: true, service: "voxellive-remote-websocket-relay", protocol: "vlx-relay-v1" });
    }

    const match = /^\/(host|join)\/([a-f0-9]{32})$/.exec(url.pathname);
    if (!match) return json({ ok: false, error: "Not found." }, 404);
    if (request.method !== "GET" || !isUpgrade(request)) {
      return json({ ok: false, error: "WebSocket upgrade required." }, 426);
    }

    const roomId = match[2];
    const id = env.RELAY_ROOMS.idFromName(roomId);
    return env.RELAY_ROOMS.get(id).fetch(request);
  },
};

export class RelayRoom {
  constructor(ctx, env) {
    this.ctx = ctx;
    this.env = env;
  }

  sockets(role) {
    return this.ctx.getWebSockets().filter((socket) => {
      const attachment = socket.deserializeAttachment() || {};
      return attachment.role === role && socket.readyState === WebSocket.OPEN;
    });
  }

  hostSocket() {
    return this.sockets("host")[0] || null;
  }

  playerSockets() {
    return this.sockets("player");
  }

  sendHost(message) {
    const host = this.hostSocket();
    if (!host) return false;
    try {
      host.send(JSON.stringify(message));
      return true;
    } catch {
      return false;
    }
  }

  async fetch(request) {
    const url = new URL(request.url);
    const [, role, roomId] = /^\/(host|join)\/([a-f0-9]{32})$/.exec(url.pathname) || [];
    if (!role || !roomId || !isUpgrade(request)) return json({ ok: false, error: "Invalid relay request." }, 400);

    if (role === "host") {
      const supplied = String(url.searchParams.get("token") || "");
      if (supplied.length < 32 || supplied.length > 160) return json({ ok: false, error: "Host authentication failed." }, 401);

      const active = this.hostSocket();
      if (active) return json({ ok: false, error: "This VoxelLive room already has an active host." }, 409);

      const stored = await this.ctx.storage.get("hostToken");
      if (stored && stored !== supplied) return json({ ok: false, error: "Host authentication failed." }, 401);
      if (!stored) await this.ctx.storage.put("hostToken", supplied);

      const pair = new WebSocketPair();
      const client = pair[0];
      const server = pair[1];
      this.ctx.acceptWebSocket(server);
      server.serializeAttachment({ role: "host", connectedAt: Date.now() });
      return new Response(null, { status: 101, webSocket: client });
    }

    if (!this.hostSocket()) return json({ ok: false, error: "VoxelLive host is offline. Start VoxelLive and try again." }, 503);
    if (this.playerSockets().length >= MAX_REMOTE_CLIENTS) {
      return json({ ok: false, error: "This VoxelLive room is full. Only one remote Minecraft connection is supported at a time." }, 429);
    }

    const offeredProtocols = String(request.headers.get("Sec-WebSocket-Protocol") || "")
      .split(",").map((item) => item.trim()).filter(Boolean).slice(0, 8);
    const selectedProtocol = offeredProtocols[0] || "";
    const connectionId = crypto.randomUUID().replaceAll("-", "");
    const pair = new WebSocketPair();
    const client = pair[0];
    const server = pair[1];
    this.ctx.acceptWebSocket(server);
    server.serializeAttachment({
      role: "player",
      connectionId,
      ready: false,
      protocols: offeredProtocols,
      queue: [],
      queuedBytes: 0,
      connectedAt: Date.now(),
    });

    const sent = this.sendHost({
      type: "open",
      id: connectionId,
      protocols: offeredProtocols,
    });
    if (!sent) {
      closeSocket(server, 1013, "VoxelLive host is unavailable.");
      return json({ ok: false, error: "VoxelLive host is offline." }, 503);
    }

    const headers = new Headers();
    if (selectedProtocol) headers.set("Sec-WebSocket-Protocol", selectedProtocol);
    return new Response(null, { status: 101, webSocket: client, headers });
  }

  async webSocketMessage(socket, message) {
    const attachment = socket.deserializeAttachment() || {};
    if (attachment.role === "player") {
      const packet = typeof message === "string"
        ? { type: "data", id: attachment.connectionId, binary: false, payload: message }
        : { type: "data", id: attachment.connectionId, binary: true, payload: encodeBase64(message) };

      if (!attachment.ready) {
        const queue = Array.isArray(attachment.queue) ? attachment.queue : [];
        const size = typeof message === "string" ? message.length : message.byteLength;
        if (queue.length >= MAX_QUEUED_FRAMES || (attachment.queuedBytes || 0) + size > MAX_QUEUED_BYTES) {
          closeSocket(socket, 1013, "Remote connection is not ready.");
          return;
        }
        queue.push(packet);
        socket.serializeAttachment({ ...attachment, queue, queuedBytes: (attachment.queuedBytes || 0) + size });
        return;
      }

      if (!this.sendHost(packet)) closeSocket(socket, 1011, "VoxelLive host disconnected.");
      return;
    }

    if (attachment.role !== "host" || typeof message !== "string") return;
    let packet;
    try { packet = JSON.parse(message); } catch { return; }
    if (!packet || typeof packet !== "object") return;

    const player = this.playerSockets().find((item) =>
      (item.deserializeAttachment() || {}).connectionId === String(packet.id || "")
    );
    if (packet.type === "opened" && player) {
      const state = player.deserializeAttachment() || {};
      const queue = Array.isArray(state.queue) ? state.queue : [];
      player.serializeAttachment({ ...state, ready: true, queue: [], queuedBytes: 0 });
      for (const queued of queue) {
        if (!this.sendHost(queued)) {
          closeSocket(player, 1011, "VoxelLive host disconnected.");
          return;
        }
      }
      return;
    }
    if (packet.type === "open_error" && player) {
      closeSocket(player, 1011, String(packet.message || "Local Minecraft WebSocket could not be opened."));
      return;
    }
    if (packet.type === "data" && player) {
      try {
        player.send(packet.binary ? decodeBase64(packet.payload) : String(packet.payload ?? ""));
      } catch {
        closeSocket(player, 1011, "Could not forward data to Minecraft.");
      }
      return;
    }
    if (packet.type === "close" && player) {
      closeSocket(player, Number(packet.code) || 1000, String(packet.reason || "Connection closed."));
    }
  }

  async webSocketClose(socket, code, reason) {
    const attachment = socket.deserializeAttachment() || {};
    if (attachment.role === "host") {
      for (const player of this.playerSockets()) closeSocket(player, 1011, "VoxelLive host disconnected.");
      return;
    }
    if (attachment.role === "player") {
      this.sendHost({
        type: "close",
        id: attachment.connectionId,
        code: Number(code) || 1000,
        reason: String(reason || "Minecraft client disconnected.").slice(0, 120),
      });
    }
  }

  async webSocketError(socket) {
    const attachment = socket.deserializeAttachment() || {};
    if (attachment.role === "host") {
      for (const player of this.playerSockets()) closeSocket(player, 1011, "VoxelLive host connection failed.");
    }
  }
}
