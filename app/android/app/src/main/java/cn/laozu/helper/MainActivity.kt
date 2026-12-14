package cn.laozu.helper

import android.accessibilityservice.AccessibilityServiceInfo
import android.app.Activity
import android.content.Intent
import android.graphics.Color
import android.os.Bundle
import android.provider.Settings
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.accessibility.AccessibilityManager
import android.webkit.WebView
import android.widget.*

class MainActivity : Activity() {
    private lateinit var status: TextView
    private lateinit var toggle: Button

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        getSharedPreferences("overlay", MODE_PRIVATE).edit().remove("exited").apply()
        HelperService.instance?.resumeAssistant()
        window.decorView.windowInsetsController?.setSystemBarsAppearance(
            WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS,
            WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS)
        val gap = (24 * resources.displayMetrics.density).toInt()
        val column = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(gap, gap, gap, gap)
        }
        fun label(value: String, size: Float = 16f) = TextView(this).apply {
            text = value
            textSize = size
            setTextColor(Color.rgb(27,66,56))
            setLineSpacing(3f, 1.15f)
            setPadding(0, gap/2, 0, gap/2)
            column.addView(this)
        }
        fun button(value: String, action: () -> Unit) = Button(this).apply {
            text = value
            setOnClickListener { action() }
            column.addView(this)
        }
        label("老祖背包助手", 28f)
        status = label("", 18f)
        label(getString(R.string.disclosure))
        button("打开无障碍设置") { startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }
        toggle = button("悬浮球") {
            HelperService.instance?.toggleBall()
            update()
        }
        label("① 在系统无障碍设置中启用「老祖背包助手」。退出后再打开应用即可恢复悬浮球。\n\n② 打开背包，确保上方所有装备完整可见。点击「包」，选好模式后点「开始优化」。\n\n③ 核对数量和落点，先试一步再连续摆放。暂停或停止会阻止后续动作，已经按下的手势可能完成。")
        label("Android ${android.os.Build.VERSION.RELEASE} · WebView ${WebView.getCurrentWebViewPackage()?.versionName ?: "不可用"}\n如引擎无法启动，请更新系统 WebView。", 14f)
        setContentView(ScrollView(this).apply {
            setBackgroundColor(Color.rgb(248,246,239))
            setOnApplyWindowInsetsListener { view, insets ->
                val bars = insets.getInsets(WindowInsets.Type.systemBars())
                view.setPadding(bars.left, bars.top, bars.right, bars.bottom)
                insets
            }
            addView(column)
        })
    }

    override fun onResume() {
        super.onResume()
        update()
        status.postDelayed({ update() }, 1000)
    }

    private fun update() {
        val connected = HelperService.instance
        val enabled = getSystemService(AccessibilityManager::class.java)
            .getEnabledAccessibilityServiceList(AccessibilityServiceInfo.FEEDBACK_ALL_MASK)
            .any { it.resolveInfo.serviceInfo.packageName == packageName }
        status.text = when {
            connected != null -> "● 服务已连接"
            enabled -> "服务尚未连接，请重新启用"
            else -> "尚未启用无障碍服务"
        }
        toggle.isEnabled = connected != null
        toggle.text = if (connected?.visible == true) "隐藏悬浮球" else "恢复悬浮球"
    }
}
