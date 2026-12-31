#!/usr/bin/env python3
"""Inject the Remote WebSocket panel into the packaged VoxelLive dashboard."""
from __future__ import annotations

import os
import tempfile
import zipfile
from pathlib import Path

PAYLOAD = Path("app/src/main/assets/voxel_payload/app.imy")
HTML_ANCHOR = '<details class="setup-details"><summary>Cara menyambungkan Minecraft</summary>'
JS_ANCHOR = "function updateClock() { $('#clock').textContent = new Date().toLocaleTimeString('id-ID',{hour12:false}); }"
JS_REFRESH_ANCHOR = "    await refreshAutoConnectStatus();\n    await refreshRealChatStatus();"

PANEL = """<section class="panel remote-relay-panel" id="remote-relay-panel" aria-labelledby="remote-relay-title">
          <div class="panel-head">
            <div><span class="section-kicker">CROSS-NETWORK CONNECTION</span><h2 id="remote-relay-title">Remote WebSocket</h2></div>
            <span class="overlay-status-chip" id="remote-relay-status">STARTING</span>
          </div>
          <p class="panel-copy">Bagikan command ini kepada satu teman tepercaya agar Minecraft miliknya dapat terhubung ke VoxelLive kamu meskipun memakai Wi-Fi berbeda. VoxelLive host harus tetap aktif dan tersambung ke internet.</p>
          <div class="remote-relay-command-row"><code id="remote-relay-command">Menyiapkan Remote WebSocket...</code><button type="button" class="primary-button" id="copy-remote-relay-command" disabled>Copy command</button></div>
          <div class="remote-relay-foot"><small id="remote-relay-note" aria-live="polite">Membuka koneksi relay...</small><small class="remote-relay-capacity">1 remote player / host</small></div>
        </section>

        """ + HTML_ANCHOR

JS_FUNCTIONS = """async function refreshRemoteRelay() {
  const statusEl = $('#remote-relay-status');
  const commandEl = $('#remote-relay-command');
  const noteEl = $('#remote-relay-note');
  const copyButton = $('#copy-remote-relay-command');
  if (!statusEl || !commandEl || !noteEl || !copyButton) return;
  try {
    const response = await fetch('http://127.0.0.1:8767/remote-relay/status', {cache:'no-store'});
    const data = await response.json();
    if (!response.ok || !data.ok) throw new Error(data.detail || 'Status Remote Relay tidak tersedia.');
    const online = data.status === 'connected';
    statusEl.textContent = online ? 'ONLINE' : String(data.status || 'STARTING').replaceAll('_',' ').toUpperCase();
    statusEl.className = `overlay-status-chip ${online ? 'ready' : (data.status === 'error' ? 'error' : '')}`;
    commandEl.textContent = data.connect_command || 'Command belum tersedia.';
    copyButton.disabled = !data.connect_command;
    noteEl.textContent = data.detail || 'Remote Relay siap.';
  } catch (error) {
    statusEl.textContent = 'NOT READY';
    statusEl.className = 'overlay-status-chip error';
    commandEl.textContent = 'Remote WebSocket belum tersedia.';
    copyButton.disabled = true;
    noteEl.textContent = error.message || 'Tidak dapat membaca status Remote Relay.';
  }
}
$('#copy-remote-relay-command')?.addEventListener('click', async () => {
  const command = $('#remote-relay-command')?.textContent || '';
  if (!command.startsWith('/connect wss://')) return;
  try {
    await navigator.clipboard.writeText(command);
    toast('Remote /connect command berhasil disalin.');
  } catch {
    toast('Tidak dapat menyalin command. Salin teks secara manual.');
  }
});
"""

CSS = """
/* Remote WebSocket relay panel */
.remote-relay-panel{margin-top:18px}
.remote-relay-command-row{display:flex;align-items:stretch;gap:10px;margin-top:12px}
.remote-relay-command-row code{display:block;min-width:0;flex:1;padding:13px 14px;border:1px solid #e5eaf0;border-radius:9px;background:#f7f9fc;color:#40516c;font:10px 'DM Mono',monospace;overflow-wrap:anywhere;word-break:break-word}
.remote-relay-command-row button{flex:0 0 auto}
.remote-relay-foot{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;margin-top:9px}
.remote-relay-foot small{color:#93a0af;font-size:9px;line-height:1.5;overflow-wrap:anywhere}
.remote-relay-capacity{white-space:nowrap}
@media(max-width:540px){.remote-relay-command-row{flex-direction:column}.remote-relay-command-row button{width:100%}.remote-relay-foot{flex-direction:column}}
"""


def patch_dashboard(payload: Path = PAYLOAD) -> None:
    if not payload.is_file():
        raise FileNotFoundError(f"Runtime payload not found: {payload}")

    with zipfile.ZipFile(payload, "r") as archive:
        files = {name: archive.read(name) for name in archive.namelist()}

    required = {"web/index.html", "web/app.js", "web/style.css"}
    missing = required.difference(files)
    if missing:
        raise RuntimeError(f"Dashboard assets missing from app.imy: {sorted(missing)}")

    html = files["web/index.html"].decode("utf-8")
    if 'id="remote-relay-panel"' not in html:
        if HTML_ANCHOR not in html:
            raise RuntimeError("Could not locate Minecraft setup section in dashboard HTML.")
        html = html.replace(HTML_ANCHOR, PANEL, 1)
    files["web/index.html"] = html.encode("utf-8")

    js = files["web/app.js"].decode("utf-8")
    if "function refreshRemoteRelay()" not in js:
        if JS_ANCHOR not in js:
            raise RuntimeError("Could not locate dashboard clock function in app.js.")
        js = js.replace(JS_ANCHOR, JS_FUNCTIONS + JS_ANCHOR, 1)
    if "    await refreshRemoteRelay();" not in js:
        if JS_REFRESH_ANCHOR not in js:
            raise RuntimeError("Could not locate dashboard status refresh sequence.")
        js = js.replace(JS_REFRESH_ANCHOR, JS_REFRESH_ANCHOR + "\n    await refreshRemoteRelay();", 1)
    files["web/app.js"] = js.encode("utf-8")

    css = files["web/style.css"].decode("utf-8")
    if "/* Remote WebSocket relay panel */" not in css:
        css += "\n" + CSS
    files["web/style.css"] = css.encode("utf-8")

    payload.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=payload.name + ".", suffix=".tmp", dir=payload.parent)
    os.close(fd)
    try:
        with zipfile.ZipFile(temp_name, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            for name, data in files.items():
                archive.writestr(name, data)
        with zipfile.ZipFile(temp_name, "r") as check:
            bad_file = check.testzip()
            if bad_file:
                raise RuntimeError(f"Patched payload ZIP integrity failed at {bad_file}.")
            if 'id="remote-relay-panel"' not in check.read("web/index.html").decode("utf-8"):
                raise RuntimeError("Remote Relay panel was not inserted.")
            if "function refreshRemoteRelay()" not in check.read("web/app.js").decode("utf-8"):
                raise RuntimeError("Remote Relay JavaScript was not inserted.")
        os.replace(temp_name, payload)
    finally:
        try:
            if os.path.exists(temp_name):
                os.unlink(temp_name)
        except OSError:
            pass

    print(f"Remote Relay dashboard injected into {payload}.")


if __name__ == "__main__":
    patch_dashboard()
