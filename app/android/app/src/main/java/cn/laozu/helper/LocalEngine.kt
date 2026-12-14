package cn.laozu.helper

import android.content.Context
import android.webkit.*
import java.io.ByteArrayInputStream

private const val ORIGIN = "https://helper.invalid/"

class LocalEngine(context: Context, bridge: Any, onCrash: () -> Unit) : WebView(context) {
    @Volatile var frame: Pair<String,ByteArray>? = null

    init {
        settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = false
            allowContentAccess = false
            cacheMode = WebSettings.LOAD_NO_CACHE
        }
        webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest) = true

            override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                onCrash()
                return true
            }

            override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse {
                val url = request.url.toString()
                fun denied() = WebResourceResponse("text/plain", "utf-8", 404, "Unavailable",
                    emptyMap(), ByteArrayInputStream(ByteArray(0)))
                if (!url.startsWith(ORIGIN)) return denied()
                val path = url.removePrefix(ORIGIN)
                if (".." in path) return denied()
                val shot = frame
                if (shot != null && path == shot.first) {
                    return WebResourceResponse("application/octet-stream", null, ByteArrayInputStream(shot.second))
                }
                val mime = when (path.substringAfterLast('.')) {
                    "html" -> "text/html"
                    "mjs", "js" -> "text/javascript"
                    "wasm" -> "application/wasm"
                    "json" -> "application/json"
                    "bin", "zip" -> "application/octet-stream"
                    else -> return denied()
                }
                return try {
                    WebResourceResponse(mime, if (mime.startsWith("text")) "utf-8" else null,
                        context.assets.open(path))
                } catch (_: java.io.IOException) { denied() }
            }
        }
        addJavascriptInterface(bridge, "Native")
        loadUrl(ORIGIN + "index.html")
    }

    fun runScript(script: String) = evaluateJavascript(script, null)
}
