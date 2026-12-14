package cn.laozu.helper

import android.content.Context
import android.graphics.Color
import android.graphics.PixelFormat
import android.graphics.drawable.GradientDrawable
import android.view.*
import android.view.WindowManager.LayoutParams
import android.widget.LinearLayout
import android.widget.TextView
import kotlin.math.*

class Overlay(private val service: HelperService, bridge: Any, crash: () -> Unit) {
    private val wm = service.getSystemService(WindowManager::class.java)
    private val prefs = service.getSharedPreferences("overlay", Context.MODE_PRIVATE)
    private fun dp(v: Int) = (service.resources.displayMetrics.density*v).roundToInt()
    private val size get() = wm.maximumWindowMetrics.bounds
    private fun params(w: Int, h: Int) = LayoutParams(w,h,LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
        LayoutParams.FLAG_NOT_FOCUSABLE or LayoutParams.FLAG_HARDWARE_ACCELERATED,
        PixelFormat.TRANSLUCENT)
    private fun chip(label: String) = TextView(service).apply {
        text = label
        gravity = Gravity.CENTER
        textSize = 16f
        minimumHeight = dp(48)
        setTextColor(Color.WHITE)
        setPadding(dp(10),0,dp(10),0)
        background = GradientDrawable().apply {
            cornerRadius = dp(26).toFloat()
            setColor(Color.rgb(20,99,79))
            setStroke(dp(1),Color.WHITE)
        }
    }
    val engine = LocalEngine(service,bridge,crash)
    private val ball = chip("包")
    private val ballParams = params(dp(50),dp(50)).apply { gravity = Gravity.TOP or Gravity.LEFT }
    private val status = chip("识别中")
    private val controls = LinearLayout(service).apply {
        addView(status)
        addView(chip("暂停").apply { setOnClickListener { service.pause() } })
        addView(chip("停止").apply { setOnClickListener { service.stopTask() } })
    }
    private val panel = params(1,1)
    private val bar = params(LayoutParams.WRAP_CONTENT,dp(48)).apply { gravity = Gravity.TOP or Gravity.CENTER_HORIZONTAL }

    init {
        wm.addView(engine,panel)
        wm.addView(controls,bar)
        wm.addView(ball,ballParams)
        var x = 0f
        var y = 0f
        var left = 0
        var top = 0
        var moved = false
        ball.setOnClickListener { showPanel() }
        ball.setOnTouchListener { _, e ->
            when (e.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    x = e.rawX
                    y = e.rawY
                    left = ballParams.x
                    top = ballParams.y
                    moved = false
                }
                MotionEvent.ACTION_MOVE -> {
                    if (hypot(e.rawX-x,e.rawY-y) > dp(5)) moved = true
                    if (moved) position(left+(e.rawX-x).toInt(),top+(e.rawY-y).toInt())
                }
                MotionEvent.ACTION_UP -> if (!moved) ball.performClick() else prefs.edit()
                    .putFloat("x",ballParams.x.toFloat()/size.width())
                    .putFloat("y",ballParams.y.toFloat()/size.height()).apply()
            }
            true
        }
        restore()
    }

    private fun position(x: Int, y: Int) {
        ballParams.x = x.coerceIn(0,max(0,size.width()-dp(52)))
        ballParams.y = y.coerceIn(0,max(0,size.height()-dp(145)))
        wm.updateViewLayout(ball,ballParams)
    }

    fun restore() {
        position((prefs.getFloat("x",0.86f)*size.width()).toInt(),
            (prefs.getFloat("y",0.35f)*size.height()).toInt())
        collapse()
    }

    private fun panel(open: Boolean) {
        panel.width = min(dp(440), (size.width()*0.93).toInt())
        panel.height = (size.height()*0.78).toInt()
        panel.alpha = if (open) 1f else 0f
        panel.flags = if (open) panel.flags and LayoutParams.FLAG_NOT_TOUCHABLE.inv()
            else panel.flags or LayoutParams.FLAG_NOT_TOUCHABLE
        wm.updateViewLayout(engine,panel)
    }

    fun collapse() {
        panel(false)
        controls.visibility = View.GONE
        ball.visibility = if (service.available()) View.VISIBLE else View.GONE
    }

    fun showPanel() {
        if (!service.available()) return collapse()
        controls.visibility = View.GONE
        ball.visibility = View.GONE
        panel(true)
    }

    fun busy(label: String, hide: Boolean = false, bottom: Boolean = false) {
        panel(false)
        ball.visibility = View.GONE
        status.text = label
        bar.gravity = (if (bottom) Gravity.BOTTOM else Gravity.TOP) or Gravity.CENTER_HORIZONTAL
        wm.updateViewLayout(controls,bar)
        controls.visibility = if (hide) View.GONE else View.VISIBLE
    }

    fun destroy() {
        listOf(ball,controls,engine).forEach { wm.removeViewImmediate(it) }
        engine.destroy()
    }
}
