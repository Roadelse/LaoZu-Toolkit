package cn.laozu.helper

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.app.KeyguardManager
import android.app.ActivityManager
import android.content.*
import android.content.res.Configuration
import android.graphics.*
import android.os.*
import android.view.Display
import android.view.WindowManager
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityWindowInfo
import android.webkit.JavascriptInterface
import android.widget.Toast
import org.json.JSONObject
import java.nio.ByteBuffer
import java.util.concurrent.Executors

class HelperService : AccessibilityService() {
    companion object {
        var instance: HelperService? = null
            private set
    }

    private val main = Handler(Looper.getMainLooper())
    private val pixels = Executors.newSingleThreadExecutor()
    private val prefs by lazy { getSharedPreferences("overlay", MODE_PRIVATE) }
    val visible get() = prefs.getBoolean("visible",true)
    private var overlay: Overlay? = null
    private data class Game(val id: Int, val pkg: String, val bounds: Rect, val screen: Rect)
    private var game: Game? = null
    private var generation = 0
    private var step = 0
    private var mode = ""
    private var awaitingMove = false
    private var dragMs = 480L
    private var settleMs = 650L
    private var hideMs = 160L
    private var prepareMs = 100L
    private var timings = JSONObject()
    private var lastMark = 0L
    private fun mark(label: String) {
        val now = SystemClock.elapsedRealtime()
        timings.put(label, timings.optLong(label) + now - lastMark)
        lastMark = now
    }
    private val busy get() = mode.isNotEmpty()
    private val executing get() = mode == "one" || mode == "auto"

    fun available() = visible && getSystemService(PowerManager::class.java).isInteractive &&
        !getSystemService(KeyguardManager::class.java).isKeyguardLocked

    private val screenReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            if (intent.action == Intent.ACTION_SCREEN_OFF) cancel("已锁屏，请重新优化")
            else overlay?.restore()
        }
    }

    override fun onServiceConnected() {
        if (instance === this) return
        instance = this
        registerReceiver(screenReceiver, IntentFilter().apply {
            addAction(Intent.ACTION_SCREEN_OFF)
            addAction(Intent.ACTION_SCREEN_ON)
            addAction(Intent.ACTION_USER_PRESENT)
        })
        if (!prefs.getBoolean("exited",false)) createOverlay()
    }

    fun resumeAssistant() {
        if (overlay == null) createOverlay()
    }

    private fun exitAssistant() {
        cancel("已退出")
        prefs.edit().putBoolean("exited",true).apply()
        val old = overlay
        overlay = null
        old?.destroy()
        getSystemService(ActivityManager::class.java).appTasks.forEach { it.finishAndRemoveTask() }
    }

    private fun createOverlay() {
        overlay = Overlay(this,Bridge()) {
            main.post {
                if (instance !== this || overlay == null) return@post
                val old = overlay
                overlay = null
                cancel("引擎已重启")
                old?.destroy()
                createOverlay()
                Toast.makeText(this,"引擎已重启，请重新识别",Toast.LENGTH_LONG).show()
            }
        }
    }

    fun toggleBall() {
        prefs.edit().putBoolean("visible", !visible).apply()
        cancel("请重新优化")
        overlay?.restore()
    }

    private fun foreground(): Game? {
        if (!available()) return null
        val app = windows.firstOrNull { it.isFocused && it.type == AccessibilityWindowInfo.TYPE_APPLICATION }
            ?: return null
        val pkg = app.root?.packageName?.toString() ?: return null
        if (pkg == packageName || pkg == "com.android.systemui") return null
        val bounds = Rect()
        app.getBoundsInScreen(bounds)
        return Game(app.id,pkg,bounds,getSystemService(WindowManager::class.java).maximumWindowMetrics.bounds)
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent) {
        if (game != null && foreground() != game) cancel("前台窗口已变化，请重新优化")
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        cancel("显示配置已变化，请重新优化")
        overlay?.restore()
    }

    override fun onInterrupt() = cancel("服务中断，请重新优化")

    override fun onDestroy() {
        if (instance === this) {
            instance = null
            unregisterReceiver(screenReceiver)
        }
        generation++
        main.removeCallbacksAndMessages(null)
        overlay?.destroy()
        overlay = null
        pixels.shutdownNow()
        super.onDestroy()
    }

    private fun valid(token: Int): Boolean {
        if (token != generation || !busy || instance !== this) return false
        if (game != null && game == foreground()) return true
        cancel("前台窗口已变化，请重新优化")
        return false
    }

    private fun cancel(reason: String, show: Boolean = false, reset: Boolean = true) {
        generation++
        mode = ""
        awaitingMove = false
        if (reset) game = null
        overlay?.apply {
            engine.frame = null
            engine.runScript("window.cancelTask?.(${JSONObject.quote(reason)},$reset)")
            if (show) showPanel() else collapse()
        }
    }

    fun pause() = cancel("已暂停，再次执行将重新核对棋盘",true,!executing)
    fun stopTask() = cancel("已停止，请重新优化",true)

    private inner class Bridge {
        @JavascriptInterface fun exit() { main.post { if (!busy) exitAssistant() } }
        @JavascriptInterface fun hide() { main.post { if (!busy) overlay?.collapse() } }
        @JavascriptInterface fun start(action: String, drag: Int, settle: Int, hide: Int, prepare: Int) {
            main.post {
                if (busy || overlay == null || action !in listOf("quick","deep","one","auto")) return@post
                dragMs = drag.coerceIn(150,1000).toLong()
                settleMs = settle.coerceIn(100,1500).toLong()
                hideMs = hide.coerceIn(50,300).toLong()
                prepareMs = prepare.coerceIn(30,300).toLong()
                val front = foreground()
                if (front == null || (action in listOf("one","auto") && game != front)) {
                    cancel("请回到游戏完整背包界面重新优化，无法确认前台窗口",true)
                    return@post
                }
                game = front
                mode = action
                step = 0
                val token = ++generation
                timings = JSONObject()
                lastMark = SystemClock.elapsedRealtime()
                overlay?.engine?.runScript("begin($token,'$action')")
                capture(token)
            }
        }
        @JavascriptInterface fun finish(token: Int) {
            main.post {
                if (!valid(token)) return@post
                mode = ""
                awaitingMove = false
                overlay?.engine?.frame = null
                overlay?.showPanel()
            }
        }
        @JavascriptInterface fun drag(token: Int, index: Int, x: Int, y: Int, a: Int, b: Int) {
            main.post {
                if (!valid(token) || !executing || !awaitingMove || index != step) return@post
                awaitingMove = false
                val safe = Rect(game!!.bounds)
                safe.inset(12,12)
                if (!safe.contains(x,y) || !safe.contains(a,b) || (x == a && y == b) || step >= 64) {
                    cancel("坐标越界或超过步数限制，请重新检查",true)
                    return@post
                }
                val margin = (100 * resources.displayMetrics.density).toInt()
                val atBottom = minOf(y,b) < margin
                if (atBottom && maxOf(y,b) > game!!.screen.height()-margin) {
                    cancel("拖动路径可能经过控制条，请手动移动",true)
                    return@post
                }
                overlay?.busy("第 ${step+1} 步",bottom=atBottom)
                lastMark = SystemClock.elapsedRealtime()
                main.postDelayed({ if (valid(token)) performDrag(token,x,y,a,b) },prepareMs)
            }
        }
    }

    private fun capture(token: Int, retry: Boolean = false) {
        if (!valid(token)) return
        val index = step
        overlay?.busy("截图",hide=true)
        main.postDelayed({
            if (!valid(token)) return@postDelayed
            mark(if (retry) "截图重试等待" else "浮层隐藏等待")
            takeScreenshot(Display.DEFAULT_DISPLAY,mainExecutor,object : TakeScreenshotCallback {
                override fun onFailure(errorCode: Int) {
                    if (!valid(token)) return
                    mark("系统截图")
                    if (!retry && errorCode == ERROR_TAKE_SCREENSHOT_INTERVAL_TIME_SHORT) capture(token,true)
                    else cancel("系统截图失败（$errorCode），请检查权限或受保护画面",true)
                }

                override fun onSuccess(result: ScreenshotResult) {
                    val buffer = result.hardwareBuffer
                    if (!valid(token)) { buffer.close(); return }
                    mark("系统截图")
                    val stats = timings
                    val copiedAt = lastMark
                    val screen = game!!.screen
                    overlay?.busy(if (executing) "复核 $index" else "优化中")
                    pixels.execute {
                        val bytes = runCatching {
                            buffer.use {
                                require(it.width == screen.width() && it.height == screen.height())
                                require(it.width.toLong()*it.height <= 24_000_000)
                                val hardware = requireNotNull(Bitmap.wrapHardwareBuffer(it,result.colorSpace))
                                val bitmap = try {
                                    requireNotNull(hardware.copy(Bitmap.Config.ARGB_8888,false))
                                } finally { hardware.recycle() }
                                stats.put("位图复制与排队",SystemClock.elapsedRealtime()-copiedAt)
                                try { rgba(bitmap) } finally { bitmap.recycle() }
                            }
                        }.getOrNull()
                        main.post {
                            if (!valid(token) || step != index) return@post
                            if (bytes == null) {
                                cancel("截图尺寸与屏幕不符或无法读取画面",true)
                                return@post
                            }
                            awaitingMove = executing
                            stats.put("RGBA 提取与回传",SystemClock.elapsedRealtime()-copiedAt-stats.getLong("位图复制与排队"))
                            timings = JSONObject()
                            overlay?.engine?.apply {
                                frame = "frame/$token/$index" to bytes
                                runScript("frameReady($token,'$mode',$index,$stats,${screen.width()},${screen.height()})")
                            }
                        }
                    }
                }
            })
        }, if (retry) 650 else hideMs)
        main.postDelayed({
            if (valid(token) && step == index) cancel("第 ${index+1} 步超时，请检查系统 WebView",true)
        },if (executing) 20000 else 95000)
    }

    private fun rgba(bitmap: Bitmap): ByteArray {
        // Android ARGB_8888 在内存中的通道顺序为 RGBA。宽色域先转为 sRGB。
        val source = if (bitmap.colorSpace?.isSrgb == true) bitmap else
            Bitmap.createBitmap(bitmap.width,bitmap.height,Bitmap.Config.ARGB_8888).also {
                Canvas(it).drawBitmap(bitmap,0f,0f,null)
            }
        try {
            val data = ByteArray(source.byteCount)
            source.copyPixelsToBuffer(ByteBuffer.wrap(data))
            val row = source.width * 4
            if (row == source.rowBytes) return data
            val packed = ByteArray(row * source.height)
            for (y in 0 until source.height) {
                System.arraycopy(data,y*source.rowBytes,packed,y*row,row)
            }
            return packed
        } finally { if (source !== bitmap) source.recycle() }
    }

    private fun performDrag(token: Int, x: Int, y: Int, a: Int, b: Int) {
        val slide = GestureDescription.StrokeDescription(Path().apply {
            moveTo(x.toFloat(),y.toFloat())
            lineTo(a.toFloat(),b.toFloat())
        },0,dragMs)
        val gesture = GestureDescription.Builder().addStroke(slide).build()
        mark("手势准备")
        val accepted = dispatchGesture(gesture,object : GestureResultCallback() {
            override fun onCompleted(gestureDescription: GestureDescription) {
                if (!valid(token)) return
                mark("拖动手势")
                step++
                main.postDelayed({
                    if (valid(token)) {
                        mark("动画等待")
                        capture(token)
                    }
                },settleMs)
            }
            override fun onCancelled(gestureDescription: GestureDescription) {
                if (valid(token)) cancel("第 ${step+1} 步手势被中断",true)
            }
        },main)
        if (!accepted) cancel("系统拒绝派发手势",true)
    }
}
