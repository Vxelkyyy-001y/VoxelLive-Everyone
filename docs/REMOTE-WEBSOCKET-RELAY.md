# VoxelLive Remote WebSocket Relay

This service allows one remote Minecraft Bedrock client to reach a VoxelLive instance when the devices are on different networks.

## Endpoints

- `GET /health` — relay health.
- `wss://voxellive-remote-relay.zyuwafiqillah.workers.dev/host/<room-id>?token=<host-token>` — private outbound connection from the VoxelLive host device.
- `wss://voxellive-remote-relay.zyuwafiqillah.workers.dev/join/<room-id>` — public, unguessable room endpoint for the Minecraft `/connect` command.

The host Room ID and host token are generated locally and saved in the VoxelLive data directory. The host token must never be shared. The join URL is a bearer link: anyone who has it can attempt to join while the host is online, so only share it with trusted players.

## Capacity and compatibility

The first implementation deliberately supports **one remote Minecraft client per VoxelLive installation at a time**, matching the current backend's single active Minecraft WebSocket model. It forwards text and binary WebSocket messages and passes through the requested WebSocket subprotocol. It does not decrypt or inspect Minecraft messages.

Minecraft Bedrock's `Require Encrypted WebSockets` setting was reported as OFF during initial planning. The real Minecraft 26.70+ client handshake still needs to be tested on devices; GitHub build success alone does not prove end-to-end compatibility.

## Deploy

The GitHub Actions workflow `.github/workflows/deploy-remote-relay.yml` deploys the Worker and Durable Object using the existing repository secrets `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID`.

After deployment, test `/health` at the Worker URL. The VoxelLive client uses the default `voxellive-remote-relay.zyuwafiqillah.workers.dev` hostname. If Cloudflare assigns a different workers.dev subdomain, set `VOXELLIVE_REMOTE_RELAY_URL` before launching VoxelLive.

## Limitations

- A remote connection requires the host VoxelLive app to remain running with an active internet connection.
- The relay does not host Minecraft worlds. It only tunnels the WebSocket between the remote Bedrock client and the local VoxelLive WebSocket server.
- Mobile background restrictions, network changes, Cloudflare limits, and Minecraft client compatibility may interrupt a session.
