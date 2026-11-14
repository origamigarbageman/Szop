package com.szop.chat

import android.app.Activity
import android.app.ActivityManager
import android.system.OsConstants
import android.webkit.WebResourceResponse
import android.content.Intent
import android.content.SharedPreferences
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.os.ParcelFileDescriptor
import android.provider.DocumentsContract
import android.provider.Settings
import android.system.Os
import android.util.Log
import android.view.Gravity
import android.view.View
import android.webkit.JavascriptInterface
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebView
import android.webkit.WebViewClient
import android.webkit.WebResourceRequest
import android.widget.FrameLayout
import android.widget.TextView
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.SecureRandom
import java.util.concurrent.atomic.AtomicInteger
import kotlin.concurrent.thread

/**
 * No-copy GGUF load: resolve a real filesystem path from the SAF URI
 * (document id → /storage/emulated/0/..., readlink, Downloads heuristics).
 */
class MainActivity : Activity() {
    private var proc: Process? = null
    private var modelPfd: ParcelFileDescriptor? = null
    private var modelRealPath: String? = null
    // Mamba / physical-state daemon (second llama-server on port 9181)
    private var daemonProc: Process? = null
    private var daemonPfd: ParcelFileDescriptor? = null
    private var daemonRealPath: String? = null
    private val daemonLogBuf = StringBuilder()
    // Embedding sidecar (nomic-embed-text etc.) on port 9182 — started on demand
    private var embedProc: Process? = null
    private var embedPfd: ParcelFileDescriptor? = null
    private var embedRealPath: String? = null
    private val embedLogBuf = StringBuilder()
    private var pickingEmbed = false
    private lateinit var msg: TextView
    private lateinit var web: WebView
    private var filePathCallback: ValueCallback<Array<Uri>>? = null
    private val REQ_WEB_FILE = 42
    private lateinit var prefs: SharedPreferences
    private val wwwDir get() = File(filesDir, "www")
    private val logBuf = StringBuilder()
    private var killedOnTrim = false
    // One lock for every start/stop so two quick restarts can never race for the same port.
    private val serverLock = Any()
    private val genMain = AtomicInteger(0)
    private val genDaemon = AtomicInteger(0)
    private val genEmbed = AtomicInteger(0)
    // Random per-launch bearer key for the three llama-servers. If chat stops working after this
    // change, set USE_API_KEY = false first (see README "Local API key").
    private val USE_API_KEY = true
    private val localKey: String = ByteArray(24).also { SecureRandom().nextBytes(it) }
        .joinToString("") { "%02x".format(it) }
    private fun keyArgs(): List<String> = if (USE_API_KEY) listOf("--api-key", localKey) else emptyList()

    /**
     * Swiping the app out of Recents kills our process without running onDestroy, and a
     * Runtime shutdown hook does not run on SIGKILL either — so llama-server children can be
     * orphaned (3–4 GB RAM, battery drain). Each child is therefore started through a tiny
     * sh watchdog that polls our pid (every 250 ms) and kills the server once we are gone. destroy()
     * (SIGTERM) stops it via the trap within one poll interval; stopProc() waits for that.
     */
    private val WATCHDOG_SH = listOf(
        "PARENT=\$1; PIDF=\$2; shift 2",
        "\"\$@\" &",
        "CHILD=\$!",
        "echo \$CHILD > \"\$PIDF\" 2>/dev/null",
        "trap 'kill \$CHILD 2>/dev/null; exit 143' TERM INT HUP",
        "while kill -0 \$PARENT 2>/dev/null && kill -0 \$CHILD 2>/dev/null; do sleep 0.25 2>/dev/null || sleep 1; done",
        "kill \$CHILD 2>/dev/null",
        "wait \$CHILD 2>/dev/null",
        "exit \$?"
    ).joinToString("\n")

    private fun pidFile(tag: String) = File(cacheDir, "szop-$tag.pid")

    private fun launch(args: List<String>, tag: String): Process {
        val sh = File("/system/bin/sh")
        try { pidFile(tag).delete() } catch (_: Exception) {}
        val full = if (sh.canExecute())
            listOf(sh.path, "-c", WATCHDOG_SH, "szop-watch", android.os.Process.myPid().toString(),
                pidFile(tag).absolutePath) + args
        else args
        return ProcessBuilder(full).redirectErrorStream(true).start()
    }

    private fun alive(pid: Int): Boolean = try { Os.kill(pid, 0); true } catch (_: Exception) { false }

    /**
     * Stop a server for real. Process.destroy() only reaches the sh wrapper, and if the platform
     * sends SIGKILL the wrapper's trap never runs and llama-server is orphaned holding its port.
     * So we signal the actual server pid (from the pidfile) first: SIGTERM, wait, then SIGKILL.
     * Never call this on the UI thread (it can wait up to ~2 s).
     */
    private fun stopProc(p: Process?, tag: String) {
        val pid = try { pidFile(tag).readText().trim().toInt() } catch (_: Exception) { -1 }
        if (pid > 1) try { Os.kill(pid, OsConstants.SIGTERM) } catch (_: Exception) {}
        if (p != null) try { p.destroy() } catch (_: Exception) {}
        if (p != null) try { p.waitFor(1500, java.util.concurrent.TimeUnit.MILLISECONDS) } catch (_: Exception) {}
        if (pid > 1) {
            var i = 0
            while (alive(pid) && i < 20) { try { Thread.sleep(50) } catch (_: Exception) {}; i++ }
            if (alive(pid)) try { Os.kill(pid, OsConstants.SIGKILL) } catch (_: Exception) {}
        }
        try { pidFile(tag).delete() } catch (_: Exception) {}
    }

    /** Cheap, safe-on-any-thread variant for lifecycle callbacks: signal, don't wait. */
    private fun killNow(tag: String) {
        val pid = try { pidFile(tag).readText().trim().toInt() } catch (_: Exception) { -1 }
        if (pid > 1) try { Os.kill(pid, OsConstants.SIGTERM) } catch (_: Exception) {}
    }

    private fun stopAllChildren() {
        genMain.incrementAndGet(); genDaemon.incrementAndGet(); genEmbed.incrementAndGet()
        thread { synchronized(serverLock) { stopServer(); stopDaemon(); stopEmbed() } }
    }

    override fun onCreate(b: Bundle?) {
        super.onCreate(b)
        prefs = getSharedPreferences("szop", MODE_PRIVATE)
        // Best effort for normal JVM exits; the sh watchdog covers the SIGKILL-from-Recents case.
        Runtime.getRuntime().addShutdownHook(Thread {
            try { proc?.destroy() } catch (_: Exception) {}
            try { daemonProc?.destroy() } catch (_: Exception) {}
            try { embedProc?.destroy() } catch (_: Exception) {}
            killNow("main"); killNow("daemon"); killNow("embed")
        })
        msg = TextView(this).apply {
            setTextColor(0xFFF4F5F8.toInt()); textSize = 14f
            gravity = Gravity.CENTER; setPadding(48, 48, 48, 48)
            setOnClickListener { if (modelRealPath == null) pick() }
        }
        web = WebView(this).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.allowFileAccess = true
            settings.allowContentAccess = false
            // file:// UI must call http://127.0.0.1:9180 API
            if (Build.VERSION.SDK_INT >= 16) {
                @Suppress("DEPRECATION")
                settings.allowFileAccessFromFileURLs = true
                @Suppress("DEPRECATION")
                settings.allowUniversalAccessFromFileURLs = true
            }
            if (Build.VERSION.SDK_INT >= 21) {
                settings.mixedContentMode = android.webkit.WebSettings.MIXED_CONTENT_ALWAYS_ALLOW
            }
            // Never show Kojot (or any other app) by loading their localhost UI
            webViewClient = object : WebViewClient() {
                private fun isForeignLocal(url: String?): Boolean {
                    if (url.isNullOrBlank()) return false
                    val u = url.lowercase()
                    // Kojot owns 8080–8082; Szop uses 9180–9182 only
                    return u.contains("://127.0.0.1:808") || u.contains("://localhost:808")
                }
                // Defense in depth: the page runs with universal file access (needed so file:// can call
                // the local servers and keep its localStorage). Refuse any file:// request that is not
                // our own bundled UI, so a hostile script cannot read other files through the WebView.
                override fun shouldInterceptRequest(v: WebView, request: WebResourceRequest): WebResourceResponse? {
                    val uri = request.url
                    if (uri != null && "file".equals(uri.scheme, true)) {
                        val ok = try {
                            File(uri.path ?: "").canonicalPath.startsWith(wwwDir.canonicalPath + File.separator)
                        } catch (_: Exception) { false }
                        if (!ok) {
                            Log.w("szop", "blocked file request: $uri")
                            return WebResourceResponse("text/plain", "utf-8", 403, "Forbidden",
                                emptyMap(), java.io.ByteArrayInputStream(ByteArray(0)))
                        }
                    }
                    return null
                }
                override fun shouldOverrideUrlLoading(v: WebView, request: WebResourceRequest): Boolean {
                    val u = request.url?.toString()
                    if (isForeignLocal(u)) {
                        Log.w("szop", "blocked navigation to foreign local UI: $u")
                        return true
                    }
                    return false
                }
                @Deprecated("Deprecated in Java")
                override fun shouldOverrideUrlLoading(v: WebView, url: String?): Boolean {
                    if (isForeignLocal(url)) {
                        Log.w("szop", "blocked navigation to foreign local UI: $url")
                        return true
                    }
                    return false
                }
            }
            // Required for <input type="file"> (Add document) inside the WebView
            webChromeClient = object : WebChromeClient() {
                override fun onShowFileChooser(
                    view: WebView?,
                    callback: ValueCallback<Array<Uri>>?,
                    params: FileChooserParams?
                ): Boolean {
                    filePathCallback?.onReceiveValue(null)
                    filePathCallback = callback
                    val intent = try {
                        params?.createIntent() ?: Intent(Intent.ACTION_GET_CONTENT).apply {
                            addCategory(Intent.CATEGORY_OPENABLE)
                            type = "*/*"
                        }
                    } catch (_: Exception) {
                        Intent(Intent.ACTION_GET_CONTENT).apply {
                            addCategory(Intent.CATEGORY_OPENABLE)
                            type = "*/*"
                        }
                    }
                    return try {
                        startActivityForResult(intent, REQ_WEB_FILE)
                        true
                    } catch (e: Exception) {
                        Log.e("szop", "file chooser failed", e)
                        filePathCallback?.onReceiveValue(null)
                        filePathCallback = null
                        false
                    }
                }
            }
            clearCache(true)
            clearHistory()
            setBackgroundColor(0xFF14161C.toInt())
            visibility = View.GONE
            addJavascriptInterface(Bridge(), "SzopNative")
        }
        setContentView(FrameLayout(this).apply {
            setBackgroundColor(0xFF14161C.toInt())
            addView(msg); addView(web)
        })
        maybeAskAllFiles()
        val savedPath = prefs.getString("model_path", null)
        val savedUri = prefs.getString("model_uri", null)
        when {
            savedPath != null && File(savedPath).canRead() -> {
                modelRealPath = savedPath
                startServer()
            }
            savedUri != null -> {
                try {
                    openFromUri(Uri.parse(savedUri))
                    startServer()
                } catch (e: Exception) {
                    Log.e("szop", "reopen failed", e)
                    prefs.edit().remove("model_uri").remove("model_path").apply()
                    pick()
                }
            }
            else -> {
                if (Build.VERSION.SDK_INT >= 30 && !Environment.isExternalStorageManager()) {
                    // The All-files screen is already open; opening the picker too would bury it.
                    msg.visibility = View.VISIBLE
                    web.visibility = View.GONE
                    msg.text = "Allow \"All files access\" for Szop, then come back and tap here to choose a .gguf."
                    msg.setOnClickListener { pick() }
                } else pick()
            }
        }
        // Restore physical-state daemon if previously configured
        val dPath = prefs.getString("daemon_path", null)
        val dUri = prefs.getString("daemon_uri", null)
        when {
            dPath != null && File(dPath).canRead() -> {
                daemonRealPath = dPath
                startDaemon()
            }
            dUri != null -> {
                try {
                    openDaemonFromUri(Uri.parse(dUri))
                    startDaemon()
                } catch (e: Exception) {
                    Log.e("szop", "reopen daemon failed", e)
                    prefs.edit().remove("daemon_uri").remove("daemon_path").apply()
                }
            }
        }
        // Remember embed model path but do NOT start it (lazy)
        val ePath = prefs.getString("embed_path", null)
        if (ePath != null && File(ePath).canRead()) embedRealPath = ePath
        else {
            val eUri = prefs.getString("embed_uri", null)
            if (eUri != null) {
                try { openEmbedFromUri(Uri.parse(eUri)) } catch (e: Exception) {
                    Log.e("szop", "reopen embed path failed", e)
                }
            }
        }
    }

    private fun maybeAskAllFiles() {
        if (Build.VERSION.SDK_INT < 30) return
        if (Environment.isExternalStorageManager()) return
        try {
            startActivity(Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION).apply {
                data = Uri.parse("package:$packageName")
            })
        } catch (_: Exception) {
            try { startActivity(Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION)) } catch (_: Exception) {}
        }
    }

    private fun pick() {
        // Slot 2 / embed pickers must NOT hide the chat UI (they used to, and nothing brought it back).
        if (!pickingDaemon && !pickingEmbed) {
            msg.visibility = View.VISIBLE
            web.visibility = View.GONE
            val all = if (Build.VERSION.SDK_INT >= 30) Environment.isExternalStorageManager() else true
            msg.text = if (all)
                "Tap to choose a .gguf (Downloads or any folder on this phone).\nNothing is copied."
            else
                "All files access is OFF — enable it for Szop in system Settings,\nthen tap here to pick a .gguf from Downloads."
        }
        startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = "*/*"
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION)
        }, 1)
    }

    @Deprecated("plain Activity")
    override fun onActivityResult(r: Int, c: Int, d: Intent?) {
        // WebView <input type="file"> (documents)
        if (r == REQ_WEB_FILE) {
            val cb = filePathCallback
            filePathCallback = null
            val uris = if (c == RESULT_OK && d != null) {
                WebChromeClient.FileChooserParams.parseResult(c, d)
                    ?: d.data?.let { arrayOf(it) }
            } else null
            cb?.onReceiveValue(uris)
            return
        }
        val u = d?.data
        if (r != 1 || c != RESULT_OK || u == null) {
            if (pickingDaemon || pickingEmbed) {
                pickingDaemon = false
                pickingEmbed = false
            } else if (modelRealPath != null && proc?.isAlive == true) {
                // Cancelled while a model is still loaded: go straight back to the chat.
                msg.visibility = View.GONE
                web.visibility = View.VISIBLE
            } else {
                msg.text = "No file chosen. Tap to try again."
                msg.setOnClickListener { pick() }
            }
            return
        }
        try {
            contentResolver.takePersistableUriPermission(u, Intent.FLAG_GRANT_READ_URI_PERMISSION)
        } catch (e: SecurityException) {
            Log.w("szop", "persistable grant failed", e)
        }
        // Path resolution can BFS thousands of files under Download — never do that on the UI thread.
        val wasDaemon = pickingDaemon
        val wasEmbed = pickingEmbed
        pickingDaemon = false
        pickingEmbed = false
        if (!wasDaemon && !wasEmbed) {
            msg.visibility = View.VISIBLE
            web.visibility = View.GONE
            msg.text = "Locating model…"
        }
        thread {
            try {
                if (wasDaemon) {
                    openDaemonFromUri(u)
                    val name = displayName(u)
                    val path = daemonRealPath
                    prefs.edit()
                        .putString("daemon_uri", u.toString())
                        .putString("daemon_name", name)
                        .putString("daemon_path", path)
                        .apply()
                    rememberDaemonRecent(u.toString(), name, path)
                    startDaemon()
                } else if (wasEmbed) {
                    openEmbedFromUri(u)
                    val name = displayName(u)
                    val path = embedRealPath
                    prefs.edit()
                        .putString("embed_uri", u.toString())
                        .putString("embed_name", name)
                        .putString("embed_path", path)
                        .apply()
                    rememberEmbedRecent(u.toString(), name, path)
                    // Lazy — do not start until frontend requests embeddings
                } else {
                    openFromUri(u)
                    val name = displayName(u)
                    val path = modelRealPath
                    prefs.edit()
                        .putString("model_uri", u.toString())
                        .putString("model_name", name)
                        .putString("model_path", path)
                        .apply()
                    rememberRecent(u.toString(), name, path)
                    startServer()
                }
            } catch (e: Exception) {
                Log.e("szop", "open model", e)
                if (!wasDaemon && !wasEmbed) {
                    val all = if (Build.VERSION.SDK_INT >= 30) Environment.isExternalStorageManager() else true
                    runOnUiThread {
                        msg.visibility = View.VISIBLE
                        web.visibility = View.GONE
                        msg.text = "Could not open model:\n${e.message}\n\n" +
                            (if (!all) "All files access is still OFF for Szop.\n" else "") +
                            "Put the .gguf in Downloads and pick it from the system file picker (not Drive/cloud).\n\nTap to retry."
                        msg.setOnClickListener { pick() }
                    }
                }
            }
        }
    }

    private fun displayName(u: Uri): String {
        contentResolver.query(u, arrayOf(android.provider.OpenableColumns.DISPLAY_NAME), null, null, null)
            ?.use { if (it.moveToFirst()) return it.getString(0) ?: "model.gguf" }
        return u.lastPathSegment?.substringAfterLast('/') ?: "model.gguf"
    }

    private fun displaySize(u: Uri): Long {
        return try {
            contentResolver.query(u, arrayOf(android.provider.OpenableColumns.SIZE), null, null, null)
                ?.use { if (it.moveToFirst() && !it.isNull(0)) it.getLong(0) else -1L } ?: -1L
        } catch (_: Exception) { -1L }
    }

    private fun openFromUri(u: Uri) {
        modelPfd?.close()
        modelPfd = null
        modelRealPath = null

        if ("file".equals(u.scheme, true)) {
            val p = u.path ?: throw IllegalStateException("empty file path")
            requireReadable(p)
            modelRealPath = p
            return
        }

        val tried = mutableListOf<String>()

        // 1) DocumentsContract id → primary:Download/foo.gguf
        pathFromDocumentId(u)?.let {
            tried.add("docId:$it")
            if (File(it).canRead()) { modelRealPath = it; return }
        }

        // 2) readlink /proc/self/fd/N
        val pfd = contentResolver.openFileDescriptor(u, "r")
            ?: throw IllegalStateException("openFileDescriptor returned null")
        modelPfd = pfd
        readlinkPath(pfd.fd)?.let {
            tried.add("readlink:$it")
            if (isUsablePath(it) && File(it).canRead()) { modelRealPath = it; return }
        }
        try {
            val canon = File("/proc/self/fd/${pfd.fd}").canonicalPath
            tried.add("canon:$canon")
            if (isUsablePath(canon) && File(canon).canRead()) { modelRealPath = canon; return }
        } catch (e: Exception) {
            tried.add("canon:err:${e.message}")
        }

        // 3) MediaStore _data
        queryDataColumn(u)?.let {
            tried.add("data:$it")
            if (File(it).canRead()) { modelRealPath = it; return }
        }

        // 4) Recursive search under Downloads / Local_Models (needs All files access)
        val name = displayName(u)
        if (name.isNotBlank()) {
            val roots = mutableListOf<File>()
            try { roots.add(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS)) } catch (_: Exception) {}
            roots.add(File("/storage/emulated/0/Download"))
            roots.add(File("/storage/emulated/0/Downloads"))
            roots.add(File("/sdcard/Download"))
            roots.add(File("/sdcard/Downloads"))
            // Common layout you use
            roots.add(File("/storage/emulated/0/Download/Local_Models"))
            roots.add(File("/storage/emulated/0/Downloads/Local_Models"))
            roots.add(File("/sdcard/Download/Local_Models"))
            try {
                val ext = Environment.getExternalStorageDirectory()
                roots.add(File(ext, "Download/Local_Models"))
                roots.add(File(ext, "Download"))
            } catch (_: Exception) {}

            val found = findFileNamed(name, roots, maxDepth = 6, tried = tried, size = displaySize(u))
            if (found != null) {
                modelRealPath = found
                return
            }
        }

        throw IllegalStateException(
            "No readable path for \"${displayName(u)}\". Tried:\n" + tried.take(16).joinToString("\n") +
            "\n\nPut models under Download/Local_Models/ (any subfolder) and grant All files access."
        )
    }

    /** Breadth-first search for a file name under roots, limited depth. */
    private fun findFileNamed(name: String, roots: List<File>, maxDepth: Int, tried: MutableList<String>, size: Long = -1L): String? {
        fun match(f: File) = f.isFile && f.name == name && f.canRead() && (size <= 0L || f.length() == size)
        val queue = ArrayDeque<Pair<File, Int>>()
        val seen = HashSet<String>()
        for (r in roots) {
            if (r.isDirectory || r.isFile) {
                val key = r.absolutePath
                if (seen.add(key)) queue.add(r to 0)
            }
        }
        var checked = 0
        while (queue.isNotEmpty() && checked < 4000) {
            val (dir, depth) = queue.removeFirst()
            checked++
            if (dir.isFile) {
                if (match(dir)) {
                    tried.add("find:${dir.absolutePath}")
                    return dir.absolutePath
                }
                continue
            }
            if (!dir.isDirectory || depth > maxDepth) continue
            val kids = try { dir.listFiles() } catch (_: Exception) { null } ?: continue
            for (f in kids) {
                if (match(f)) {
                    tried.add("find:${f.absolutePath}")
                    return f.absolutePath
                }
                if (f.isDirectory && depth < maxDepth) {
                    val key = f.absolutePath
                    if (seen.add(key)) queue.add(f to (depth + 1))
                }
            }
        }
        tried.add("find:miss name=$name checked=$checked")
        return null
    }

    /** content://.../document/primary:Download%2Fmodel.gguf → /storage/emulated/0/Download/model.gguf */
    private fun pathFromDocumentId(uri: Uri): String? {
        return try {
            val docId = when {
                DocumentsContract.isDocumentUri(this, uri) ->
                    DocumentsContract.getDocumentId(uri)
                else -> uri.lastPathSegment ?: return null
            }
            Log.i("szop", "documentId=$docId")
            val parts = docId.split(":", limit = 2)
            if (parts.size < 2) return null
            val type = parts[0]
            val relPath = parts[1] // getDocumentId() already returns it decoded
            when {
                type.equals("primary", true) -> {
                    File(Environment.getExternalStorageDirectory(), relPath).absolutePath
                }
                type.matches(Regex("[A-Fa-f0-9]{4}-[A-Fa-f0-9]{4}")) -> {
                    // removable volume
                    File("/storage/$type/$relPath").absolutePath
                }
                else -> null
            }
        } catch (e: Exception) {
            Log.w("szop", "pathFromDocumentId", e)
            null
        }
    }

    private fun readlinkPath(fd: Int): String? {
        return try {
            Os.readlink("/proc/self/fd/$fd")
        } catch (e: Exception) {
            Log.w("szop", "readlink", e)
            null
        }
    }

    private fun isUsablePath(p: String): Boolean {
        if (p.startsWith("/proc/")) return false
        if (p.startsWith("/dev/")) return false
        return p.startsWith("/")
    }

    private fun requireReadable(p: String) {
        if (!File(p).canRead()) throw IllegalStateException("cannot read $p")
    }

    private fun queryDataColumn(uri: Uri): String? {
        return try {
            contentResolver.query(uri, arrayOf("_data"), null, null, null)?.use { c ->
                if (c.moveToFirst()) {
                    val i = c.getColumnIndex("_data")
                    if (i >= 0) c.getString(i) else null
                } else null
            }
        } catch (_: Exception) { null }
    }

    private fun rememberRecent(uri: String, name: String, path: String?) {
        val arr = try { JSONArray(prefs.getString("recent", "[]")) } catch (_: Exception) { JSONArray() }
        val next = JSONArray()
        next.put(JSONObject().put("uri", uri).put("name", name).put("path", path ?: ""))
        for (i in 0 until arr.length()) {
            val o = arr.getJSONObject(i)
            if (o.optString("uri") != uri) next.put(o)
            if (next.length() >= 8) break
        }
        prefs.edit().putString("recent", next.toString()).apply()
    }

    private fun stopServer() {
        stopProc(proc, "main")
        proc = null
    }

    private fun stopDaemon() {
        stopProc(daemonProc, "daemon")
        daemonProc = null
    }

    /**
     * Start a second llama-server on port 9181 for the physical-state daemon.
     * Uses a smaller context and fewer threads so it coexists with the main model.
     * Does not serve the WebView (no --path). Optional grammar file if present in assets.
     */
    private fun startDaemon() {
        val myGen = genDaemon.incrementAndGet()
        val path = daemonRealPath
        if (path.isNullOrBlank() || !File(path).canRead()) {
            Log.i("szop", "daemon: no model path")
            thread { synchronized(serverLock) { stopDaemon() } }
            return
        }
        thread {
            try {
                val exe = File(applicationInfo.nativeLibraryDir, "libllama_server.so")
                if (!exe.exists()) {
                    Log.e("szop", "daemon: missing libllama_server.so")
                    return@thread
                }
                // Grammar is applied per-request from the UI for phys updates only.
                // Do NOT load --grammar-file globally — document reading needs free-form output.
                val args = mutableListOf(
                    exe.path, "-m", path,
                    "--host", "127.0.0.1", "--port", "9181",
                    "-c", "2048", "-t", "2", "--jinja", "-np", "1"
                ) + keyArgs()
                Log.i("szop", "daemon llama-server -m $path :9181")
                val p: Process
                synchronized(serverLock) {
                    if (genDaemon.get() != myGen) return@thread
                    stopDaemon()
                    p = launch(args, "daemon")
                    daemonProc = p
                }
                thread {
                    try {
                        p.inputStream.bufferedReader().forEachLine { line ->
                            Log.d("daemon", line)
                            synchronized(daemonLogBuf) {
                                if (daemonLogBuf.length > 4000) daemonLogBuf.delete(0, daemonLogBuf.length - 2000)
                                daemonLogBuf.append(line).append('\n')
                            }
                        }
                    } catch (_: Exception) {}
                }
                // Wait briefly for health
                repeat(60) {
                    if (genDaemon.get() != myGen) return@thread
                    if (!p.isAlive) {
                        Log.e("szop", "daemon exited early: ${synchronized(daemonLogBuf){daemonLogBuf.toString().takeLast(400)}}")
                        return@thread
                    }
                    try {
                        val c = URL("http://127.0.0.1:9181/health").openConnection() as HttpURLConnection
                        c.connectTimeout = 600; c.readTimeout = 600
                        if (c.responseCode == 200) {
                            Log.i("szop", "daemon ready on 9181")
                            return@thread
                        }
                    } catch (_: Exception) {}
                    Thread.sleep(500)
                }
                Log.w("szop", "daemon health check timed out")
            } catch (e: Exception) {
                Log.e("szop", "startDaemon", e)
            }
        }
    }

    private fun stopEmbed() {
        stopProc(embedProc, "embed")
        embedProc = null
    }

    /**
     * Lazy embedding server on port 9182 (nomic-embed-text or similar).
     * Started only when the frontend asks for it — not at boot.
     */
    private fun startEmbed() {
        if (embedProc?.isAlive == true) return
        val myGen = genEmbed.incrementAndGet()
        val path = embedRealPath
        if (path.isNullOrBlank() || !File(path).canRead()) {
            Log.i("szop", "embed: no model path")
            return
        }
        thread {
            try {
                val exe = File(applicationInfo.nativeLibraryDir, "libllama_server.so")
                if (!exe.exists()) return@thread
                Log.i("szop", "embed llama-server -m $path :9182")
                val p: Process
                synchronized(serverLock) {
                    if (genEmbed.get() != myGen) return@thread
                    stopEmbed()
                    // --embeddings is required for /v1/embeddings; without it the endpoint errors and
                    // the UI silently falls back to "no semantic lore".
                    p = launch(listOf(
                        exe.path, "-m", path,
                        "--host", "127.0.0.1", "--port", "9182",
                        "-c", "512", "-t", "2", "--embeddings", "-np", "1"
                    ) + keyArgs(), "embed")
                    embedProc = p
                }
                thread {
                    try {
                        p.inputStream.bufferedReader().forEachLine { line ->
                            Log.d("embed", line)
                            synchronized(embedLogBuf) {
                                if (embedLogBuf.length > 3000) embedLogBuf.delete(0, embedLogBuf.length - 1500)
                                embedLogBuf.append(line).append('\n')
                            }
                        }
                    } catch (_: Exception) {}
                }
                repeat(90) {
                    if (genEmbed.get() != myGen) return@thread
                    if (!p.isAlive) {
                        Log.e("szop", "embed exited: ${synchronized(embedLogBuf){embedLogBuf.toString().takeLast(300)}}")
                        return@thread
                    }
                    try {
                        val c = URL("http://127.0.0.1:9182/health").openConnection() as HttpURLConnection
                        c.connectTimeout = 600; c.readTimeout = 600
                        if (c.responseCode == 200) {
                            Log.i("szop", "embed ready on 9182")
                            return@thread
                        }
                    } catch (_: Exception) {}
                    Thread.sleep(500)
                }
                Log.w("szop", "embed health check timed out")
            } catch (e: Exception) {
                Log.e("szop", "startEmbed", e)
            }
        }
    }


    /** Copy bundled Szop UI into app-private storage. Always the Szop index.html — never Kojot. */
    private fun installWww() {
        wwwDir.mkdirs()
        assets.open("index.html").use { i ->
            File(wwwDir, "index.html").outputStream().use { i.copyTo(it) }
        }
    }

    private fun loadSzopUi() {
        installWww()
        val f = File(wwwDir, "index.html")
        web.stopLoading()
        web.clearCache(true)
        web.loadUrl(f.toURI().toString() + "?app=szop&v=" + System.currentTimeMillis())
        Log.i("szop", "loaded Szop UI from ${f.absolutePath}")
    }

    private fun startServer() {
        val myGen = genMain.incrementAndGet()
        logBuf.setLength(0)
        val path = modelRealPath
        if (path.isNullOrBlank() || !File(path).canRead()) {
            msg.visibility = View.VISIBLE
            web.visibility = View.GONE
            msg.text = "No readable model path.\nTap to pick a .gguf."
            msg.setOnClickListener { pick() }
            return
        }
        msg.visibility = View.VISIBLE
        web.visibility = View.GONE
        msg.text = "Loading model…\n$path"
        thread {
            try {
                runOnUiThread { installWww() }
                val exe = File(applicationInfo.nativeLibraryDir, "libllama_server.so")
                if (!exe.exists()) {
                    runOnUiThread { msg.text = "Missing libllama_server.so. Rebuild APK via Actions." }
                    return@thread
                }
                // Cap context by device RAM: a 128k KV cache on a phone just gets the process killed.
                val ramGb = try {
                    val mi = ActivityManager.MemoryInfo()
                    (getSystemService(ACTIVITY_SERVICE) as ActivityManager).getMemoryInfo(mi)
                    mi.totalMem / (1024L * 1024L * 1024L)
                } catch (_: Exception) { 8L }
                val ctxCap = if (ramGb >= 11) 65536 else 32768
                val nCtx = prefs.getInt("n_ctx", 4096).coerceIn(512, ctxCap)
                val nThreads = prefs.getInt("n_threads", 4).coerceIn(1, 16)
                val flashAttn = prefs.getBoolean("flash_attn", false)
                val args = mutableListOf(
                    exe.path, "-m", path,
                    "--host", "127.0.0.1", "--port", "9180",
                    "-c", nCtx.toString(), "-t", nThreads.toString(), "--jinja", "-np", "1"
                )
                // llama.cpp now requires an explicit value: on | off | auto
                args.addAll(listOf("--flash-attn", if (flashAttn) "on" else "off"))
                args.addAll(keyArgs())
                Log.i("szop", "llama-server -m $path -c $nCtx -t $nThreads fa=$flashAttn")
                val p: Process
                synchronized(serverLock) {
                    if (genMain.get() != myGen) return@thread
                    stopServer()
                    p = launch(args, "main")
                    proc = p
                }
                thread {
                    try {
                        p.inputStream.bufferedReader().forEachLine { line ->
                            Log.d("llama", line)
                            synchronized(logBuf) {
                                if (logBuf.length > 8000) logBuf.delete(0, logBuf.length - 4000)
                                logBuf.append(line).append('\n')
                            }
                        }
                    } catch (_: Exception) {}
                }
                repeat(300) {
                    if (genMain.get() != myGen) return@thread
                    if (!p.isAlive) {
                        val tail = synchronized(logBuf) { logBuf.toString().trim().takeLast(1200) }
                        runOnUiThread {
                            msg.text = "Model server exited (code ${p.exitValue()}).\n\n$tail\n\nTap to pick another model."
                            msg.setOnClickListener { pick() }
                        }
                        return@thread
                    }
                    try {
                        val c = URL("http://127.0.0.1:9180/health").openConnection() as HttpURLConnection
                        c.connectTimeout = 800; c.readTimeout = 800
                        if (c.responseCode == 200) {
                            runOnUiThread {
                                msg.visibility = View.GONE
                                web.visibility = View.VISIBLE
                                loadSzopUi()
                            }
                            return@thread
                        }
                    } catch (_: Exception) {}
                    Thread.sleep(1000)
                }
                val tail = synchronized(logBuf) { logBuf.toString().trim().takeLast(600) }
                runOnUiThread {
                    msg.text = "Server didn't become ready in time.\n\n$tail\n\nTap to retry."
                    msg.setOnClickListener { startServer() }
                }
            } catch (e: Exception) {
                Log.e("szop", "startServer", e)
                runOnUiThread {
                    msg.text = "Failed to start: ${e.message}\nTap to pick another model."
                    msg.setOnClickListener { pick() }
                }
            }
        }
    }

    /**
     * TRIM_MEMORY_UI_HIDDEN fires on every ordinary "went to background" — never kill the model
     * there. COMPLETE means we are next in the LRU kill list, so release the children now.
     * (Deprecated / not delivered on API 34+, where the watchdog above is what matters.)
     */
    @Suppress("DEPRECATION")
    override fun onTrimMemory(level: Int) {
        super.onTrimMemory(level)
        if (level >= TRIM_MEMORY_COMPLETE) {
            killedOnTrim = true
            stopAllChildren()
        }
    }

    override fun onRestart() {
        super.onRestart()
        // We released the servers under extreme memory pressure but the process survived.
        if (killedOnTrim) {
            killedOnTrim = false
            if (modelRealPath != null && proc?.isAlive != true) startServer()
            if (daemonRealPath != null && daemonProc?.isAlive != true) startDaemon()
        }
    }

    override fun onDestroy() {
        // Invalidate any in-flight starts, then signal (not wait): the watchdog finishes the job.
        genMain.incrementAndGet(); genDaemon.incrementAndGet(); genEmbed.incrementAndGet()
        killNow("main"); killNow("daemon"); killNow("embed")
        try { proc?.destroy() } catch (_: Exception) {}
        try { daemonProc?.destroy() } catch (_: Exception) {}
        try { embedProc?.destroy() } catch (_: Exception) {}
        try { modelPfd?.close() } catch (_: Exception) {}
        modelPfd = null
        try { daemonPfd?.close() } catch (_: Exception) {}
        daemonPfd = null
        try { embedPfd?.close() } catch (_: Exception) {}
        embedPfd = null
        super.onDestroy()
    }

    /** Resolve a readable filesystem path for a GGUF URI without mutating main-model state. */
    private fun resolvePathOnly(u: Uri): Pair<String, ParcelFileDescriptor?> {
        if ("file".equals(u.scheme, true)) {
            val p = u.path ?: throw IllegalStateException("empty file path")
            requireReadable(p)
            return p to null
        }
        val tried = mutableListOf<String>()
        pathFromDocumentId(u)?.let {
            tried.add("docId:$it")
            if (File(it).canRead()) return it to null
        }
        val pfd = contentResolver.openFileDescriptor(u, "r")
            ?: throw IllegalStateException("openFileDescriptor returned null")
        readlinkPath(pfd.fd)?.let {
            tried.add("readlink:$it")
            if (isUsablePath(it) && File(it).canRead()) return it to pfd
        }
        try {
            val canon = File("/proc/self/fd/${pfd.fd}").canonicalPath
            tried.add("canon:$canon")
            if (isUsablePath(canon) && File(canon).canRead()) return canon to pfd
        } catch (e: Exception) {
            tried.add("canon:err:${e.message}")
        }
        queryDataColumn(u)?.let {
            tried.add("data:$it")
            if (File(it).canRead()) { try { pfd.close() } catch (_: Exception) {}; return it to null }
        }
        val name = displayName(u)
        if (name.isNotBlank()) {
            val roots = mutableListOf<File>()
            try { roots.add(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS)) } catch (_: Exception) {}
            listOf(
                "/storage/emulated/0/Download", "/storage/emulated/0/Downloads",
                "/sdcard/Download", "/sdcard/Downloads",
                "/storage/emulated/0/Download/Local_Models",
                "/storage/emulated/0/Downloads/Local_Models",
                "/sdcard/Download/Local_Models"
            ).forEach { roots.add(File(it)) }
            val found = findFileNamed(name, roots, maxDepth = 6, tried = tried, size = displaySize(u))
            if (found != null) { try { pfd.close() } catch (_: Exception) {}; return found to null }
        }
        try { pfd.close() } catch (_: Exception) {}
        throw IllegalStateException(
            "No readable path for \"${displayName(u)}\". Tried:\n" + tried.take(16).joinToString("\n")
        )
    }

    private fun openDaemonFromUri(u: Uri) {
        try { daemonPfd?.close() } catch (_: Exception) {}
        daemonPfd = null
        daemonRealPath = null
        val (path, pfd) = resolvePathOnly(u)
        daemonRealPath = path
        daemonPfd = pfd
    }

    inner class Bridge {
        @JavascriptInterface
        fun getModelInfo(): String {
            val o = JSONObject()
            o.put("name", prefs.getString("model_name", null) ?: "")
            o.put("uri", prefs.getString("model_uri", null) ?: "")
            o.put("path", prefs.getString("model_path", null) ?: "")
            o.put("recent", try { JSONArray(prefs.getString("recent", "[]")) } catch (_: Exception) { JSONArray() })
            // Daemon status
            o.put("daemonName", prefs.getString("daemon_name", null) ?: "")
            o.put("daemonUri", prefs.getString("daemon_uri", null) ?: "")
            o.put("daemonPath", prefs.getString("daemon_path", null) ?: "")
            o.put("daemonRunning", daemonProc?.isAlive == true)
            o.put("daemonRecent", try { JSONArray(prefs.getString("daemon_recent", "[]")) } catch (_: Exception) { JSONArray() })
            // Embed status
            o.put("embedName", prefs.getString("embed_name", null) ?: "")
            o.put("embedUri", prefs.getString("embed_uri", null) ?: "")
            o.put("embedPath", prefs.getString("embed_path", null) ?: "")
            o.put("embedRunning", embedProc?.isAlive == true)
            o.put("embedRecent", try { JSONArray(prefs.getString("embed_recent", "[]")) } catch (_: Exception) { JSONArray() })
            return o.toString()
        }

        @JavascriptInterface
        fun setEngine(nCtx: Int, nThreads: Int, flashAttn: Boolean) {
            prefs.edit()
                .putInt("n_ctx", nCtx.coerceIn(512, 131072))
                .putInt("n_threads", nThreads.coerceIn(1, 16))
                .putBoolean("flash_attn", flashAttn)
                .apply()
            runOnUiThread {
                if (modelRealPath != null) startServer()
            }
        }

        @JavascriptInterface
        fun pickModel() { runOnUiThread { pick() } }

        /** Bearer key for the local servers; the page's fetch shim adds it to 127.0.0.1:918x calls. */
        @JavascriptInterface
        fun localKey(): String = if (USE_API_KEY) localKey else ""

        @JavascriptInterface
        fun useModel(uriStr: String) {
            // Path resolution can walk thousands of directories: keep it off the UI thread.
            thread {
                try {
                    openFromUri(Uri.parse(uriStr))
                    prefs.edit()
                        .putString("model_uri", uriStr)
                        .putString("model_name", displayName(Uri.parse(uriStr)))
                        .putString("model_path", modelRealPath)
                        .apply()
                    runOnUiThread { startServer() }
                } catch (e: Exception) {
                    runOnUiThread {
                        msg.visibility = View.VISIBLE
                        web.visibility = View.GONE
                        msg.text = "Could not reopen model:\n${e.message}\nTap to pick again."
                        msg.setOnClickListener { pick() }
                    }
                }
            }
        }

        @JavascriptInterface
        fun pickDaemon() {
            // Re-use the main file picker flow but tag the result for the daemon
            runOnUiThread {
                pickingDaemon = true
                pick()
            }
        }

        @JavascriptInterface
        fun useDaemon(uriStr: String) {
            thread {
                try {
                    openDaemonFromUri(Uri.parse(uriStr))
                    prefs.edit()
                        .putString("daemon_uri", uriStr)
                        .putString("daemon_name", displayName(Uri.parse(uriStr)))
                        .putString("daemon_path", daemonRealPath)
                        .apply()
                    rememberDaemonRecent(uriStr, displayName(Uri.parse(uriStr)), daemonRealPath)
                    startDaemon()
                } catch (e: Exception) {
                    Log.e("szop", "useDaemon", e)
                }
            }
        }

        @JavascriptInterface
        fun startDaemonJs() { runOnUiThread { startDaemon() } }

        @JavascriptInterface
        fun stopDaemonJs() { genDaemon.incrementAndGet(); thread { synchronized(serverLock) { stopDaemon() } } }

        @JavascriptInterface
        fun clearDaemonJs() {
            genDaemon.incrementAndGet()
            thread {
                synchronized(serverLock) { stopDaemon() }
                try { daemonPfd?.close() } catch (_: Exception) {}
                daemonPfd = null
                daemonRealPath = null
                prefs.edit()
                    .remove("daemon_uri")
                    .remove("daemon_name")
                    .remove("daemon_path")
                    .apply()
            }
        }

        @JavascriptInterface
        fun pickEmbed() {
            runOnUiThread {
                pickingEmbed = true
                pick()
            }
        }

        @JavascriptInterface
        fun useEmbed(uriStr: String) {
            thread {
                try {
                    openEmbedFromUri(Uri.parse(uriStr))
                    prefs.edit()
                        .putString("embed_uri", uriStr)
                        .putString("embed_name", displayName(Uri.parse(uriStr)))
                        .putString("embed_path", embedRealPath)
                        .apply()
                    rememberEmbedRecent(uriStr, displayName(Uri.parse(uriStr)), embedRealPath)
                    // Lazy: do not auto-start; frontend calls startEmbedJs when needed
                } catch (e: Exception) {
                    Log.e("szop", "useEmbed", e)
                }
            }
        }

        @JavascriptInterface
        fun startEmbedJs() { runOnUiThread { startEmbed() } }

        @JavascriptInterface
        fun stopEmbedJs() { genEmbed.incrementAndGet(); thread { synchronized(serverLock) { stopEmbed() } } }

        /** True once /health on 9182 answers (not merely "process exists"). Called off the UI thread. */
        @JavascriptInterface
        fun embedReady(): Boolean {
            if (embedProc?.isAlive != true) return false
            return try {
                val c = URL("http://127.0.0.1:9182/health").openConnection() as HttpURLConnection
                c.connectTimeout = 400; c.readTimeout = 400
                val ok = c.responseCode == 200
                c.disconnect()
                ok
            } catch (_: Exception) { false }
        }
    }

    private var pickingDaemon = false

    private fun openEmbedFromUri(u: Uri) {
        try { embedPfd?.close() } catch (_: Exception) {}
        embedPfd = null
        embedRealPath = null
        val (path, pfd) = resolvePathOnly(u)
        embedRealPath = path
        embedPfd = pfd
    }

    private fun rememberDaemonRecent(uri: String, name: String, path: String?) {
        try {
            val arr = try { JSONArray(prefs.getString("daemon_recent", "[]")) } catch (_: Exception) { JSONArray() }
            val next = JSONArray()
            val o = JSONObject().put("uri", uri).put("name", name)
            if (path != null) o.put("path", path)
            next.put(o)
            for (i in 0 until arr.length()) {
                val x = arr.getJSONObject(i)
                if (x.optString("uri") != uri) next.put(x)
                if (next.length() >= 5) break
            }
            prefs.edit().putString("daemon_recent", next.toString()).apply()
        } catch (_: Exception) {}
    }

    private fun rememberEmbedRecent(uri: String, name: String, path: String?) {
        try {
            val arr = try { JSONArray(prefs.getString("embed_recent", "[]")) } catch (_: Exception) { JSONArray() }
            val next = JSONArray()
            val o = JSONObject().put("uri", uri).put("name", name)
            if (path != null) o.put("path", path)
            next.put(o)
            for (i in 0 until arr.length()) {
                val x = arr.getJSONObject(i)
                if (x.optString("uri") != uri) next.put(x)
                if (next.length() >= 5) break
            }
            prefs.edit().putString("embed_recent", next.toString()).apply()
        } catch (_: Exception) {}
    }
}
