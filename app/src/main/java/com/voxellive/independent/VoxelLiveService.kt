package com.voxellive.independent

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.util.Log
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

class VoxelLiveService : Service() {
    companion object {
        private const val TAG = "VoxelLiveService"
        private const val CHANNEL_ID = "voxellive_connection_status"
        private const val NOTIFICATION_ID = 6464
        private const val ACTION_STOP = "com.voxellive.independent.action.STOP_RUNTIME"
        private const val STATUS_URL = "http://127.0.0.1:8767/status"
        private const val STATUS_POLL_INTERVAL_MS = 2000L
    }

    private val statusHandler = Handler(Looper.getMainLooper())
    private var wakeLock: PowerManager.WakeLock? = null
    @Volatile private var startupLaunched = false
    @Volatile private var statusPollInProgress = false
    @Volatile private var tiktokConnected = false
    @Volatile private var minecraftConnected = false
    @Volatile private var minecraftWsListening = false
    @Volatile private var minecraftWsPort = 0
    @Volatile private var minecraftWsHandshakeCount = 0
    @Volatile private var minecraftWsHandshakeActive = false
    @Volatile private var minecraftWsLastCloseCode = -1
    @Volatile private var minecraftWsLastCloseReason = ""
    @Volatile private var minecraftWsLastError = ""
    @Volatile private var minecraftWsTcpAcceptCount = 0
    @Volatile private var minecraftWsEmptyConnectionCount = 0
    @Volatile private var minecraftWsNoDataConnectionCount = 0
    @Volatile private var minecraftWsPreHttpDataConnectionCount = 0
    @Volatile private var minecraftWsDataReceivedChunks = 0
    @Volatile private var minecraftWsDataReceivedBytes = 0
    @Volatile private var minecraftWsLastConnectionDataBytes = 0
    @Volatile private var minecraftWsLastDataKind = "NO_DATA"
    @Volatile private var minecraftWsLastDataPrefixHex = ""
    @Volatile private var minecraftWsRequestCount = 0
    @Volatile private var minecraftWsRejectedCount = 0
    @Volatile private var minecraftWsLastRequestPath = ""
    @Volatile private var minecraftWsLastRequestUpgrade = ""
    @Volatile private var minecraftWsLastRequestConnection = ""
    @Volatile private var minecraftWsLastRequestVersion = ""
    @Volatile private var minecraftWsLastResponseStatus = -1
    @Volatile private var minecraftWsLastResponseReason = ""
    @Volatile private var minecraftWsInstrumentationError = ""
    @Volatile private var minecraftWsLastProtocolError = ""
    @Volatile private var minecraftWsLastProtocolErrorStage = ""
    @Volatile private var finityConnected = false

    private val statusPoller = object : Runnable {
        override fun run() {
            pollConnectionStatus()
            statusHandler.postDelayed(this, STATUS_POLL_INTERVAL_MS)
        }
    }

    override fun onCreate() {
        super.onCreate()
        createNotificationChannel()
        startForeground(NOTIFICATION_ID, buildNotification())
        acquireWakeLock()
        statusHandler.post(statusPoller)
        launchBackend()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            stopRuntimeFromNotification()
            return START_NOT_STICKY
        }
        if (!startupLaunched) launchBackend()
        return START_STICKY
    }

    private fun stopRuntimeFromNotification() {
        // Stop the foreground service and then end this app process so the embedded
        // Python runtime and its local sockets are stopped together as well.
        statusHandler.removeCallbacksAndMessages(null)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
            stopForeground(STOP_FOREGROUND_REMOVE)
        } else {
            @Suppress("DEPRECATION")
            stopForeground(true)
        }
        stopSelf()
        Handler(Looper.getMainLooper()).postDelayed({
            android.os.Process.killProcess(android.os.Process.myPid())
        }, 200L)
    }

    override fun onBind(intent: Intent?): IBinder? = null

    private fun launchBackend() {
        if (startupLaunched) return
        startupLaunched = true

        thread(name = "VoxelLive-Python-Startup") {
            try {
                val paths = RuntimePayload.prepare(applicationContext)

                if (!Python.isStarted()) {
                    Python.start(AndroidPlatform(applicationContext))
                }

                val python = Python.getInstance()
                val launcher = python.getModule("local_launcher")
                val result = launcher.callAttr(
                    "start",
                    paths.runtimeDirectory.absolutePath,
                    paths.dependenciesDirectory.absolutePath,
                    paths.dataDirectory.absolutePath
                )
                Log.i(TAG, result.toString())
            } catch (error: Throwable) {
                Log.e(TAG, "Gagal menjalankan backend VoxelLive", error)
                startupLaunched = false
            }
        }
    }

    private fun pollConnectionStatus() {
        if (statusPollInProgress) return
        statusPollInProgress = true
        thread(name = "VoxelLive-Notification-Status") {
            var nextTikTok = false
            var nextMinecraft = false
            var nextMinecraftWsListening = false
            var nextMinecraftWsPort = 0
            var nextMinecraftWsHandshakeCount = 0
            var nextMinecraftWsHandshakeActive = false
            var nextMinecraftWsLastCloseCode = -1
            var nextMinecraftWsLastCloseReason = ""
            var nextMinecraftWsLastError = ""
            var nextMinecraftWsTcpAcceptCount = 0
            var nextMinecraftWsEmptyConnectionCount = 0
            var nextMinecraftWsNoDataConnectionCount = 0
            var nextMinecraftWsPreHttpDataConnectionCount = 0
            var nextMinecraftWsDataReceivedChunks = 0
            var nextMinecraftWsDataReceivedBytes = 0
            var nextMinecraftWsLastConnectionDataBytes = 0
            var nextMinecraftWsLastDataKind = "NO_DATA"
            var nextMinecraftWsLastDataPrefixHex = ""
            var nextMinecraftWsRequestCount = 0
            var nextMinecraftWsRejectedCount = 0
            var nextMinecraftWsLastRequestPath = ""
            var nextMinecraftWsLastRequestUpgrade = ""
            var nextMinecraftWsLastRequestConnection = ""
            var nextMinecraftWsLastRequestVersion = ""
            var nextMinecraftWsLastResponseStatus = -1
            var nextMinecraftWsLastResponseReason = ""
            var nextMinecraftWsInstrumentationError = ""
            var nextMinecraftWsLastProtocolError = ""
            var nextMinecraftWsLastProtocolErrorStage = ""
            var nextFinity = false
            var receivedStatus = false
            var connection: HttpURLConnection? = null
            try {
                connection = (URL(STATUS_URL).openConnection() as HttpURLConnection).apply {
                    connectTimeout = 900
                    readTimeout = 900
                    requestMethod = "GET"
                    useCaches = false
                }
                if (connection.responseCode in 200..299) {
                    val payload = connection.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
                    val json = JSONObject(payload)
                    if (json.optBoolean("ok", false)) {
                        nextTikTok = json.optBoolean("tiktok_connected", false)
                        nextMinecraft = json.optBoolean("minecraft_connected", false)
                        nextMinecraftWsListening = json.optBoolean("minecraft_ws_listening", false)
                        nextMinecraftWsPort = json.optInt("minecraft_ws_port", 0)
                        nextMinecraftWsHandshakeCount = json.optInt("minecraft_ws_handshake_count", 0)
                        nextMinecraftWsHandshakeActive = json.optBoolean("minecraft_ws_handshake_active", false)
                        nextMinecraftWsLastCloseCode = json.optInt("minecraft_ws_last_close_code", -1)
                        nextMinecraftWsLastCloseReason = json.optString("minecraft_ws_last_close_reason", "")
                        nextMinecraftWsLastError = json.optString("minecraft_ws_last_error", "")
                        nextMinecraftWsTcpAcceptCount = json.optInt("minecraft_ws_tcp_accept_count", 0)
                        nextMinecraftWsEmptyConnectionCount = json.optInt("minecraft_ws_empty_connection_count", 0)
                        nextMinecraftWsNoDataConnectionCount = json.optInt("minecraft_ws_no_data_connection_count", 0)
                        nextMinecraftWsPreHttpDataConnectionCount = json.optInt("minecraft_ws_pre_http_data_connection_count", 0)
                        nextMinecraftWsDataReceivedChunks = json.optInt("minecraft_ws_data_received_chunks", 0)
                        nextMinecraftWsDataReceivedBytes = json.optInt("minecraft_ws_data_received_bytes", 0)
                        nextMinecraftWsLastConnectionDataBytes = json.optInt("minecraft_ws_last_connection_data_bytes", 0)
                        nextMinecraftWsLastDataKind = json.optString("minecraft_ws_last_data_kind", "NO_DATA")
                        nextMinecraftWsLastDataPrefixHex = json.optString("minecraft_ws_last_data_prefix_hex", "")
                        nextMinecraftWsRequestCount = json.optInt("minecraft_ws_request_count", 0)
                        nextMinecraftWsRejectedCount = json.optInt("minecraft_ws_rejected_count", 0)
                        nextMinecraftWsLastRequestPath = json.optString("minecraft_ws_last_request_path", "")
                        nextMinecraftWsLastRequestUpgrade = json.optString("minecraft_ws_last_request_upgrade", "")
                        nextMinecraftWsLastRequestConnection = json.optString("minecraft_ws_last_request_connection", "")
                        nextMinecraftWsLastRequestVersion = json.optString("minecraft_ws_last_request_version", "")
                        nextMinecraftWsLastResponseStatus = json.optInt("minecraft_ws_last_response_status", -1)
                        nextMinecraftWsLastResponseReason = json.optString("minecraft_ws_last_response_reason", "")
                        nextMinecraftWsInstrumentationError = json.optString("minecraft_ws_instrumentation_error", "")
                        nextMinecraftWsLastProtocolError = json.optString("minecraft_ws_last_protocol_error", "")
                        nextMinecraftWsLastProtocolErrorStage = json.optString("minecraft_ws_last_protocol_error_stage", "")
                        nextFinity = json.optBoolean("finity_connected", false)
                        receivedStatus = true
                    }
                }
            } catch (error: Exception) {
                Log.d(TAG, "Status bridge belum tersedia: ${error.javaClass.simpleName}")
            } finally {
                connection?.disconnect()
            }

            statusHandler.post {
                // When the backend/bridge cannot be reached, show NOT CONNECTED
                // instead of leaving a stale green status in the notification.
                val finalTikTok = receivedStatus && nextTikTok
                val finalMinecraft = receivedStatus && nextMinecraft
                val finalMinecraftWsListening = receivedStatus && nextMinecraftWsListening
                val finalMinecraftWsPort = if (receivedStatus) nextMinecraftWsPort else 0
                val finalMinecraftWsHandshakeCount = if (receivedStatus) nextMinecraftWsHandshakeCount else 0
                val finalMinecraftWsHandshakeActive = receivedStatus && nextMinecraftWsHandshakeActive
                val finalMinecraftWsLastCloseCode = if (receivedStatus) nextMinecraftWsLastCloseCode else -1
                val finalMinecraftWsLastCloseReason = if (receivedStatus) nextMinecraftWsLastCloseReason else ""
                val finalMinecraftWsLastError = if (receivedStatus) nextMinecraftWsLastError else ""
                val finalMinecraftWsTcpAcceptCount = if (receivedStatus) nextMinecraftWsTcpAcceptCount else 0
                val finalMinecraftWsEmptyConnectionCount = if (receivedStatus) nextMinecraftWsEmptyConnectionCount else 0
                val finalMinecraftWsNoDataConnectionCount = if (receivedStatus) nextMinecraftWsNoDataConnectionCount else 0
                val finalMinecraftWsPreHttpDataConnectionCount = if (receivedStatus) nextMinecraftWsPreHttpDataConnectionCount else 0
                val finalMinecraftWsDataReceivedChunks = if (receivedStatus) nextMinecraftWsDataReceivedChunks else 0
                val finalMinecraftWsDataReceivedBytes = if (receivedStatus) nextMinecraftWsDataReceivedBytes else 0
                val finalMinecraftWsLastConnectionDataBytes = if (receivedStatus) nextMinecraftWsLastConnectionDataBytes else 0
                val finalMinecraftWsLastDataKind = if (receivedStatus) nextMinecraftWsLastDataKind else "NO_DATA"
                val finalMinecraftWsLastDataPrefixHex = if (receivedStatus) nextMinecraftWsLastDataPrefixHex else ""
                val finalMinecraftWsRequestCount = if (receivedStatus) nextMinecraftWsRequestCount else 0
                val finalMinecraftWsRejectedCount = if (receivedStatus) nextMinecraftWsRejectedCount else 0
                val finalMinecraftWsLastRequestPath = if (receivedStatus) nextMinecraftWsLastRequestPath else ""
                val finalMinecraftWsLastRequestUpgrade = if (receivedStatus) nextMinecraftWsLastRequestUpgrade else ""
                val finalMinecraftWsLastRequestConnection = if (receivedStatus) nextMinecraftWsLastRequestConnection else ""
                val finalMinecraftWsLastRequestVersion = if (receivedStatus) nextMinecraftWsLastRequestVersion else ""
                val finalMinecraftWsLastResponseStatus = if (receivedStatus) nextMinecraftWsLastResponseStatus else -1
                val finalMinecraftWsLastResponseReason = if (receivedStatus) nextMinecraftWsLastResponseReason else ""
                val finalMinecraftWsInstrumentationError = if (receivedStatus) nextMinecraftWsInstrumentationError else ""
                val finalMinecraftWsLastProtocolError = if (receivedStatus) nextMinecraftWsLastProtocolError else ""
                val finalMinecraftWsLastProtocolErrorStage = if (receivedStatus) nextMinecraftWsLastProtocolErrorStage else ""
                val finalFinity = receivedStatus && nextFinity
                if (tiktokConnected != finalTikTok ||
                    minecraftConnected != finalMinecraft ||
                    minecraftWsListening != finalMinecraftWsListening ||
                    minecraftWsPort != finalMinecraftWsPort ||
                    minecraftWsHandshakeCount != finalMinecraftWsHandshakeCount ||
                    minecraftWsHandshakeActive != finalMinecraftWsHandshakeActive ||
                    minecraftWsLastCloseCode != finalMinecraftWsLastCloseCode ||
                    minecraftWsLastCloseReason != finalMinecraftWsLastCloseReason ||
                    minecraftWsLastError != finalMinecraftWsLastError ||
                    minecraftWsTcpAcceptCount != finalMinecraftWsTcpAcceptCount ||
                    minecraftWsEmptyConnectionCount != finalMinecraftWsEmptyConnectionCount ||
                    minecraftWsNoDataConnectionCount != finalMinecraftWsNoDataConnectionCount ||
                    minecraftWsPreHttpDataConnectionCount != finalMinecraftWsPreHttpDataConnectionCount ||
                    minecraftWsDataReceivedChunks != finalMinecraftWsDataReceivedChunks ||
                    minecraftWsDataReceivedBytes != finalMinecraftWsDataReceivedBytes ||
                    minecraftWsLastConnectionDataBytes != finalMinecraftWsLastConnectionDataBytes ||
                    minecraftWsLastDataKind != finalMinecraftWsLastDataKind ||
                    minecraftWsLastDataPrefixHex != finalMinecraftWsLastDataPrefixHex ||
                    minecraftWsRequestCount != finalMinecraftWsRequestCount ||
                    minecraftWsRejectedCount != finalMinecraftWsRejectedCount ||
                    minecraftWsLastRequestPath != finalMinecraftWsLastRequestPath ||
                    minecraftWsLastRequestUpgrade != finalMinecraftWsLastRequestUpgrade ||
                    minecraftWsLastRequestConnection != finalMinecraftWsLastRequestConnection ||
                    minecraftWsLastRequestVersion != finalMinecraftWsLastRequestVersion ||
                    minecraftWsLastResponseStatus != finalMinecraftWsLastResponseStatus ||
                    minecraftWsLastResponseReason != finalMinecraftWsLastResponseReason ||
                    minecraftWsInstrumentationError != finalMinecraftWsInstrumentationError ||
                    minecraftWsLastProtocolError != finalMinecraftWsLastProtocolError ||
                    minecraftWsLastProtocolErrorStage != finalMinecraftWsLastProtocolErrorStage ||
                    finityConnected != finalFinity
                ) {
                    tiktokConnected = finalTikTok
                    minecraftConnected = finalMinecraft
                    minecraftWsListening = finalMinecraftWsListening
                    minecraftWsPort = finalMinecraftWsPort
                    minecraftWsHandshakeCount = finalMinecraftWsHandshakeCount
                    minecraftWsHandshakeActive = finalMinecraftWsHandshakeActive
                    minecraftWsLastCloseCode = finalMinecraftWsLastCloseCode
                    minecraftWsLastCloseReason = finalMinecraftWsLastCloseReason
                    minecraftWsLastError = finalMinecraftWsLastError
                    minecraftWsTcpAcceptCount = finalMinecraftWsTcpAcceptCount
                    minecraftWsEmptyConnectionCount = finalMinecraftWsEmptyConnectionCount
                    minecraftWsNoDataConnectionCount = finalMinecraftWsNoDataConnectionCount
                    minecraftWsPreHttpDataConnectionCount = finalMinecraftWsPreHttpDataConnectionCount
                    minecraftWsDataReceivedChunks = finalMinecraftWsDataReceivedChunks
                    minecraftWsDataReceivedBytes = finalMinecraftWsDataReceivedBytes
                    minecraftWsLastConnectionDataBytes = finalMinecraftWsLastConnectionDataBytes
                    minecraftWsLastDataKind = finalMinecraftWsLastDataKind
                    minecraftWsLastDataPrefixHex = finalMinecraftWsLastDataPrefixHex
                    minecraftWsRequestCount = finalMinecraftWsRequestCount
                    minecraftWsRejectedCount = finalMinecraftWsRejectedCount
                    minecraftWsLastRequestPath = finalMinecraftWsLastRequestPath
                    minecraftWsLastRequestUpgrade = finalMinecraftWsLastRequestUpgrade
                    minecraftWsLastRequestConnection = finalMinecraftWsLastRequestConnection
                    minecraftWsLastRequestVersion = finalMinecraftWsLastRequestVersion
                    minecraftWsLastResponseStatus = finalMinecraftWsLastResponseStatus
                    minecraftWsLastResponseReason = finalMinecraftWsLastResponseReason
                    minecraftWsInstrumentationError = finalMinecraftWsInstrumentationError
                    minecraftWsLastProtocolError = finalMinecraftWsLastProtocolError
                    minecraftWsLastProtocolErrorStage = finalMinecraftWsLastProtocolErrorStage
                    finityConnected = finalFinity
                    updateNotification()
                }
                statusPollInProgress = false
            }
        }
    }

    private fun acquireWakeLock() {
        try {
            val powerManager = getSystemService(POWER_SERVICE) as PowerManager
            wakeLock = powerManager.newWakeLock(
                PowerManager.PARTIAL_WAKE_LOCK,
                "$packageName:VoxelLiveLocalRuntime"
            ).apply {
                setReferenceCounted(false)
                // Keep the local LIVE/Minecraft bridge responsive while the foreground
                // service is active. The lock is always released when the service ends.
                acquire(8L * 60L * 60L * 1000L)
            }
        } catch (error: Exception) {
            Log.w(TAG, "Wake lock tidak tersedia", error)
        }
    }

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(
                CHANNEL_ID,
                "VoxelLive connection status",
                NotificationManager.IMPORTANCE_LOW
            ).apply {
                description = "Menampilkan status koneksi TikTok, Minecraft, dan Finity selama VoxelLive aktif."
                setShowBadge(false)
            }
            getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
        }
    }

    private fun statusText(label: String, connected: Boolean): String {
        val dot = if (connected) "🟢" else "🔴"
        val state = if (connected) "CONNECTED" else "NOT CONNECTED"
        return "$label: $dot $state"
    }

    private fun buildNotification(): Notification {
        val openApp = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val tiktokLine = statusText("TikTok", tiktokConnected)
        val minecraftLine = statusText("Minecraft", minecraftConnected)
        val finityLine = statusText("Finity", finityConnected)
        val wsState = if (minecraftWsListening) "🟢 LISTENING" else "🔴 NOT LISTENING"
        val wsLine = "WebSocket Server: $wsState" +
            if (minecraftWsPort > 0) " · /connect localhost:$minecraftWsPort" else ""
        val handshakeLine = when {
            minecraftWsHandshakeActive -> "MC WebSocket handshake: ACTIVE"
            minecraftWsHandshakeCount == 0 -> "MC WebSocket handshake: NOT RECEIVED"
            minecraftWsLastError.isNotBlank() -> "MC WebSocket error: $minecraftWsLastError"
            minecraftWsLastCloseCode >= 0 -> "MC WebSocket closed: code $minecraftWsLastCloseCode" +
                if (minecraftWsLastCloseReason.isNotBlank()) " · $minecraftWsLastCloseReason" else ""
            else -> "MC WebSocket handshake accepted: $minecraftWsHandshakeCount"
        }
        val stageLine = "MC WS stages: TCP $minecraftWsTcpAcceptCount · bytes $minecraftWsDataReceivedBytes · HTTP $minecraftWsRequestCount · rejected $minecraftWsRejectedCount"
        val rawDataLine = "MC WS raw input: $minecraftWsLastDataKind · bytes terakhir $minecraftWsLastConnectionDataBytes · prefix hex $minecraftWsLastDataPrefixHex"
        val earlyCloseLine = "MC WS closed before HTTP: no data $minecraftWsNoDataConnectionCount · data without HTTP $minecraftWsPreHttpDataConnectionCount"
        val requestLine = if (minecraftWsRequestCount > 0) {
            "MC WS request: $minecraftWsLastRequestPath · Upgrade=$minecraftWsLastRequestUpgrade · Connection=$minecraftWsLastRequestConnection · Version=$minecraftWsLastRequestVersion"
        } else {
            "MC WS request: NOT RECEIVED"
        }
        val responseLine = if (minecraftWsLastResponseStatus >= 0) {
            "MC WS HTTP response: $minecraftWsLastResponseStatus $minecraftWsLastResponseReason"
        } else {
            "MC WS HTTP response: NOT RECORDED"
        }
        val instrumentationLine = if (minecraftWsInstrumentationError.isNotBlank()) {
            "MC WS diagnostics error: $minecraftWsInstrumentationError"
        } else {
            ""
        }
        val parserErrorLine = if (minecraftWsLastProtocolError.isNotBlank()) {
            "MC WS parser error ($minecraftWsLastProtocolErrorStage): $minecraftWsLastProtocolError"
        } else {
            "MC WS parser error: NOT RECORDED"
        }
        val combinedText = "TikTok: ${if (tiktokConnected) "ON" else "OFF"} · MC: ${if (minecraftConnected) "ON" else "OFF"} · WS: ${if (minecraftWsListening) "ON" else "OFF"}"
        val expandedText = listOf(tiktokLine, minecraftLine, finityLine, wsLine, handshakeLine, stageLine, rawDataLine, earlyCloseLine, requestLine, responseLine, instrumentationLine, parserErrorLine)
            .filter { it.isNotBlank() }
            .joinToString("\n")
        val stopRuntimeIntent = Intent(this, VoxelLiveService::class.java).apply {
            action = ACTION_STOP
        }
        val stopRuntimePendingIntent = PendingIntent.getService(
            this,
            1,
            stopRuntimeIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(this, CHANNEL_ID)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
        }

        return builder
            .setSmallIcon(android.R.drawable.stat_sys_upload)
            .setContentTitle("VoxelLive · Status koneksi")
            .setContentText(combinedText)
            .setStyle(Notification.BigTextStyle().bigText(expandedText))
            .setContentIntent(openApp)
            .setCategory(Notification.CATEGORY_SERVICE)
            .setVisibility(Notification.VISIBILITY_PUBLIC)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .addAction(android.R.drawable.ic_media_pause, "STOP", stopRuntimePendingIntent)
            .build()
    }

    private fun updateNotification() {
        try {
            val manager = getSystemService(NotificationManager::class.java)
            manager.notify(NOTIFICATION_ID, buildNotification())
        } catch (error: Exception) {
            Log.w(TAG, "Gagal memperbarui status notifikasi", error)
        }
    }

    override fun onDestroy() {
        statusHandler.removeCallbacksAndMessages(null)
        try {
            wakeLock?.let { if (it.isHeld) it.release() }
        } catch (error: Exception) {
            Log.w(TAG, "Gagal melepas wake lock", error)
        }
        wakeLock = null
        super.onDestroy()
    }
}
