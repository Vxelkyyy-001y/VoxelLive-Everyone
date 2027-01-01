package com.voxellive.independent

import android.app.Activity
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.text.InputType
import android.util.AtomicFile
import android.view.ViewGroup
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Switch
import android.widget.TextView
import org.json.JSONObject
import java.io.File

class RelaySettingsActivity : Activity() {
    private lateinit var enabledSwitch: Switch
    private lateinit var urlField: EditText
    private lateinit var statusText: TextView

    private val configFile: File
        get() = File(filesDir, "voxellive-data/relay_config.json")

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.statusBarColor = Color.rgb(12, 16, 32)
        window.navigationBarColor = Color.rgb(12, 16, 32)

        val page = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(22), dp(24), dp(22), dp(24))
            setBackgroundColor(Color.rgb(12, 16, 32))
        }
        val scroll = ScrollView(this).apply {
            isFillViewport = true
            addView(page)
        }

        page.addView(TextView(this).apply {
            text = "VOXELLIVE RELAY"
            textSize = 24f
            setTextColor(Color.WHITE)
            setTypeface(typeface, android.graphics.Typeface.BOLD)
        }, matchWrap())

        page.addView(TextView(this).apply {
            text = "Hubungkan VoxelLive ke Control Bridge agar Minecraft dari perangkat lain dapat diteruskan ke server lokal aplikasi ini."
            textSize = 14f
            setTextColor(Color.rgb(177, 190, 216))
            setPadding(0, dp(10), 0, dp(20))
        }, matchWrap())

        enabledSwitch = Switch(this).apply {
            text = "Aktifkan koneksi relay"
            textSize = 16f
            setTextColor(Color.WHITE)
            setPadding(0, 0, 0, dp(16))
        }
        page.addView(enabledSwitch, matchWrap())

        page.addView(TextView(this).apply {
            text = "Alamat WebSocket VoxelLive"
            textSize = 14f
            setTextColor(Color.WHITE)
        }, matchWrap())

        urlField = EditText(this).apply {
            hint = "wss://domain/ws/device/ID?token=..."
            setHintTextColor(Color.rgb(115, 130, 160))
            setTextColor(Color.WHITE)
            textSize = 13f
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            setSingleLine(true)
            setPadding(dp(12), dp(12), dp(12), dp(12))
            backgroundTintList = android.content.res.ColorStateList.valueOf(Color.rgb(103, 80, 255))
        }
        page.addView(urlField, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            dp(54)
        ).apply { topMargin = dp(8) })

        page.addView(TextView(this).apply {
            text = "Salin alamat WebSocket VoxelLive dari halaman /admin Control Bridge. Jangan masukkan perintah Minecraft /connect di kolom ini."
            textSize = 12f
            setTextColor(Color.rgb(155, 170, 198))
            setPadding(0, dp(8), 0, dp(12))
        }, matchWrap())

        page.addView(TextView(this).apply {
            text = "Keamanan: gunakan alamat wss:// untuk pemakaian publik. ws:// tidak mengenkripsi token dan hanya cocok untuk tes sementara."
            textSize = 12f
            setTextColor(Color.rgb(255, 207, 125))
            setPadding(0, 0, 0, dp(18))
        }, matchWrap())

        statusText = TextView(this).apply {
            textSize = 13f
            setTextColor(Color.rgb(170, 220, 190))
            setPadding(0, dp(12), 0, dp(12))
        }
        page.addView(statusText, matchWrap())

        val saveButton = Button(this).apply {
            text = "SIMPAN PENGATURAN"
            setOnClickListener { saveSettings() }
        }
        page.addView(saveButton, matchWrap())

        page.addView(Button(this).apply {
            text = "KEMBALI"
            setOnClickListener { finish() }
        }, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.WRAP_CONTENT
        ).apply { topMargin = dp(8) })

        setContentView(scroll)
        loadSettings()
    }

    private fun loadSettings() {
        try {
            if (configFile.isFile) {
                val saved = JSONObject(configFile.readText(Charsets.UTF_8))
                enabledSwitch.isChecked = saved.optBoolean("enabled", false)
                urlField.setText(saved.optString("url", ""))
            }
        } catch (_: Exception) {
            statusText.text = "Pengaturan relay belum dapat dibaca. Periksa ulang alamat sebelum menyimpan."
        }
    }

    private fun saveSettings() {
        val enabled = enabledSwitch.isChecked
        val url = urlField.text.toString().trim()

        if (enabled) {
            val parsed = Uri.parse(url)
            val valid = parsed.scheme in listOf("ws", "wss") &&
                !parsed.host.isNullOrBlank() &&
                parsed.path.orEmpty().startsWith("/ws/device/") &&
                !parsed.getQueryParameter("token").isNullOrBlank()
            if (!valid) {
                statusText.setTextColor(Color.rgb(255, 145, 145))
                statusText.text = "Alamat belum valid. Tempel alamat lengkap /ws/device/... yang berisi token."
                return
            }
        }

        try {
            configFile.parentFile?.mkdirs()
            val payload = JSONObject()
                .put("enabled", enabled)
                .put("url", url)
                .toString()
                .toByteArray(Charsets.UTF_8)
            val atomic = AtomicFile(configFile)
            val output = atomic.startWrite()
            try {
                output.write(payload)
                output.fd.sync()
                atomic.finishWrite(output)
            } catch (error: Exception) {
                atomic.failWrite(output)
                throw error
            }

            statusText.setTextColor(Color.rgb(170, 220, 190))
            statusText.text = if (enabled) {
                "Tersimpan. VoxelLive akan mencoba menghubungkan relay secara otomatis."
            } else {
                "Relay dinonaktifkan. Server Minecraft lokal tetap berjalan seperti biasa."
            }
        } catch (error: Exception) {
            statusText.setTextColor(Color.rgb(255, 145, 145))
            statusText.text = "Gagal menyimpan pengaturan: ${error.javaClass.simpleName}"
        }
    }

    private fun matchWrap(): LinearLayout.LayoutParams =
        LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()
}
