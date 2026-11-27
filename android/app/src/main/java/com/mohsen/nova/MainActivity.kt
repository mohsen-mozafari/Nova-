package com.mohsen.nova

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.chaquo.python.Python
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent { NovaApp() }
    }
}

private enum class NovaPage(val label: String) {
    HOME("نمای کلی"), ANALYSIS("تحلیل"), BACKTEST("بک‌تست"), PAPER("پیپر"),
    JOURNAL("دفتر و یادگیری"), MODELS("مدل‌ها"), HEALTH("اتصال و تنظیمات"), GUIDE("راهنما")
}

private object PythonBridge {
    private fun module() = Python.getInstance().getModule("android_bridge")
    fun initialize(stateDir: String, geminiKey: String, newsKey: String): String =
        module().callAttr("initialize", stateDir, geminiKey, newsKey, true).toString()
    fun call(name: String, vararg args: Any): String = module().callAttr(name, *args).toString()
}

@Composable
private fun NovaApp() {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var page by remember { mutableStateOf(NovaPage.HOME) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    var statusJson by remember { mutableStateOf("{}") }
    var strategies by remember { mutableStateOf(listOf("trend_follow_rsi")) }
    var analysisJson by remember { mutableStateOf("") }
    var backtestJson by remember { mutableStateOf("") }
    var paperJson by remember { mutableStateOf("") }
    var journalJson by remember { mutableStateOf("") }
    var learningJson by remember { mutableStateOf("") }
    var modelsJson by remember { mutableStateOf("") }
    var healthJson by remember { mutableStateOf("") }

    var geminiKey by remember { mutableStateOf(SecretVault.get(context, "gemini") ?: "") }
    var newsKey by remember { mutableStateOf(SecretVault.get(context, "newsapi") ?: "") }
    var showGeminiKey by remember { mutableStateOf(false) }
    var showNewsKey by remember { mutableStateOf(false) }

    var synthetic by remember { mutableStateOf(false) }
    var useNews by remember { mutableStateOf(false) }
    var useAi by remember { mutableStateOf(false) }
    var useOrderbook by remember { mutableStateOf(false) }
    var record by remember { mutableStateOf(true) }

    var btSymbol by remember { mutableStateOf("BTC/USDT") }
    var btStrategy by remember { mutableStateOf("trend_follow_rsi") }
    var btBalance by remember { mutableStateOf("10000") }
    var btRisk by remember { mutableStateOf("1.0") }
    var btSynthetic by remember { mutableStateOf(true) }

    var manualId by remember { mutableStateOf("") }
    var manualType by remember { mutableStateOf("price") }
    var manualValue by remember { mutableStateOf("") }
    var manualFeedback by remember { mutableStateOf("") }
    var updateOutcomes by remember { mutableStateOf(false) }
    var minSamples by remember { mutableStateOf("120") }

    var includeGeminiHealth by remember { mutableStateOf(false) }
    var healthTimeout by remember { mutableStateOf("5") }

    fun task(action: suspend () -> String, onSuccess: (String) -> Unit) {
        scope.launch {
            busy = true
            error = ""
            try {
                val answer = withContext(Dispatchers.IO) { action() }
                val obj = try { JSONObject(answer) } catch (_: Exception) { JSONObject() }
                if (obj.has("ok") && !obj.optBoolean("ok", true)) {
                    error = obj.optString("error", "خطای نامشخص")
                } else {
                    onSuccess(answer)
                }
            } catch (e: Exception) {
                error = "${e.javaClass.simpleName}: ${e.message ?: "خطای نامشخص"}"
            } finally {
                busy = false
            }
        }
    }

    fun refreshStatus() {
        task({ PythonBridge.call("status_json") }) { statusJson = it }
    }
    fun saveKeysAndInit() {
        SecretVault.put(context, "gemini", geminiKey)
        SecretVault.put(context, "newsapi", newsKey)
        task({
            PythonBridge.initialize(
                context.filesDir.resolve("nova_state").absolutePath,
                geminiKey,
                newsKey
            )
            PythonBridge.call("status_json")
        }) { statusJson = it }
    }

    LaunchedEffect(Unit) {
        task({
            PythonBridge.initialize(
                context.filesDir.resolve("nova_state").absolutePath,
                geminiKey,
                newsKey
            )
            val s = PythonBridge.call("status_json")
            val st = PythonBridge.call("strategies_json")
            withContext(Dispatchers.Main) {
                try {
                    val arr = JSONObject(st).optJSONArray("strategies") ?: JSONArray()
                    strategies = (0 until arr.length()).map { arr.optString(it) }.ifEmpty { listOf("trend_follow_rsi") }
                    if (btStrategy !in strategies) btStrategy = strategies.first()
                } catch (_: Exception) { }
            }
            s
        }) { statusJson = it }
    }

    CompositionLocalProvider(LocalLayoutDirection provides LayoutDirection.Rtl) {
        MaterialTheme(colorScheme = lightColorScheme(
            primary = MaterialTheme.colorScheme.primary,
            background = MaterialTheme.colorScheme.background,
            surface = MaterialTheme.colorScheme.surface
        )) {
            Scaffold(
                topBar = {
                    Column(Modifier.fillMaxWidth()) {
                        Row(
                            Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 10.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween
                        ) {
                            Column {
                                Text("NOVA", style = MaterialTheme.typography.headlineSmall)
                                Text("V15.5.0 · اجرای محلی روی گوشی", style = MaterialTheme.typography.labelSmall)
                            }
                            AssistChip(onClick = {}, label = { Text("PAPER ONLY · بدون سفارش واقعی") })
                        }
                        ScrollableTabRow(selectedTabIndex = NovaPage.values().indexOf(page)) {
                            NovaPage.values().forEach { item ->
                                Tab(selected = page == item, onClick = { page = item }, text = { Text(item.label) })
                            }
                        }
                    }
                }
            ) { inner ->
                Column(
                    Modifier.fillMaxSize().padding(inner).verticalScroll(rememberScrollState()).padding(16.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp)
                ) {
                    if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                    if (error.isNotBlank()) {
                        Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.errorContainer)) {
                            Text(error, Modifier.padding(12.dp), color = MaterialTheme.colorScheme.onErrorContainer)
                        }
                    }
                    when (page) {
                        NovaPage.HOME -> HomePage(statusJson, busy, ::refreshStatus)
                        NovaPage.ANALYSIS -> AnalysisPage(
                            synthetic, { synthetic = it }, useNews, { useNews = it }, useAi, { useAi = it },
                            useOrderbook, { useOrderbook = it }, record, { record = it },
                            geminiKey.isNotBlank(), busy, analysisJson,
                            onRun = {
                                task({ PythonBridge.call("analysis_json", synthetic, useNews, useAi, useOrderbook, record) }) {
                                    analysisJson = it
                                }
                            }
                        )
                        NovaPage.BACKTEST -> BacktestPage(
                            btSymbol, { btSymbol = it }, btStrategy, { btStrategy = it }, strategies,
                            btBalance, { btBalance = it }, btRisk, { btRisk = it }, btSynthetic, { btSynthetic = it },
                            busy, backtestJson,
                            onRun = {
                                val balance = btBalance.toDoubleOrNull() ?: 0.0
                                val risk = btRisk.toDoubleOrNull() ?: 0.0
                                task({ PythonBridge.call("backtest_json", btSymbol, btStrategy, balance, risk, btSynthetic) }) { backtestJson = it }
                            }
                        )
                        NovaPage.PAPER -> DataPage("وضعیت Paper Trading · فقط خواندنی", paperJson, busy, {
                            task({ PythonBridge.call("paper_json") }) { paperJson = it }
                        }, "بارگذاری وضعیت")
                        NovaPage.JOURNAL -> JournalPage(
                            journalJson, learningJson, manualId, { manualId = it }, manualType, { manualType = it },
                            manualValue, { manualValue = it }, manualFeedback, { manualFeedback = it },
                            updateOutcomes, { updateOutcomes = it }, minSamples, { minSamples = it }, busy,
                            onLoad = { task({ PythonBridge.call("journal_json") }) { journalJson = it } },
                            onSave = {
                                val value = manualValue.toDoubleOrNull() ?: 0.0
                                task({ PythonBridge.call("manual_outcome_json", manualId, manualType, value, manualFeedback) }) {
                                    manualValue = ""; manualFeedback = ""
                                    task({ PythonBridge.call("journal_json") }) { journalJson = it }
                                }
                            },
                            onLearn = {
                                val samples = minSamples.toIntOrNull() ?: 120
                                task({ PythonBridge.call("learning_json", updateOutcomes, samples) }) { learningJson = it }
                            }
                        )
                        NovaPage.MODELS -> DataPage("مدل‌ها و Champion registry", modelsJson, busy, {
                            task({ PythonBridge.call("models_json") }) { modelsJson = it }
                        }, "بارگذاری مدل‌ها")
                        NovaPage.HEALTH -> HealthPage(
                            geminiKey, { geminiKey = it }, newsKey, { newsKey = it }, showGeminiKey, { showGeminiKey = it },
                            showNewsKey, { showNewsKey = it }, includeGeminiHealth, { includeGeminiHealth = it },
                            healthTimeout, { healthTimeout = it }, healthJson, busy,
                            onSave = ::saveKeysAndInit,
                            onRun = {
                                val timeout = healthTimeout.toDoubleOrNull() ?: 5.0
                                task({ PythonBridge.call("health_json", includeGeminiHealth, timeout) }) { healthJson = it }
                            }
                        )
                        NovaPage.GUIDE -> GuidePage()
                    }
                    Spacer(Modifier.height(20.dp))
                }
            }
        }
    }
}

@Composable
private fun HomePage(statusJson: String, busy: Boolean, refresh: () -> Unit) {
    val s = remember(statusJson) { try { JSONObject(statusJson) } catch (_: Exception) { JSONObject() } }
    val summary = s.optJSONObject("summary") ?: JSONObject()
    Text("نمای کلی سیستم", style = MaterialTheme.typography.titleLarge)
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        MetricCard("تحلیل‌های ثبت‌شده", s.optString("journal_entries", "—"), Modifier.weight(1f))
        MetricCard("نتایج ارزیابی‌شده", s.optString("resolved_entries", "—"), Modifier.weight(1f))
    }
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        MetricCard("مدل‌های Champion", s.optString("champion_manifests", "—"), Modifier.weight(1f))
        MetricCard("حالت اجرا", s.optString("mode", "paper").uppercase(), Modifier.weight(1f))
    }
    InfoCard("نسخه ${s.optString("version", "15.5.0")} · حالت ایمن PAPER ONLY")
    InfoCard(summary.optString("note", "برای مشاهدهٔ عملکرد، ابتدا تحلیل‌ها باید ثبت و پس از افق ارزیابی نتیجه‌گیری شوند."))
    Button(onClick = refresh, enabled = !busy, modifier = Modifier.fillMaxWidth()) { Text("به‌روزرسانی وضعیت") }
}

@Composable
private fun AnalysisPage(
    synthetic: Boolean, setSynthetic: (Boolean) -> Unit,
    useNews: Boolean, setNews: (Boolean) -> Unit,
    useAi: Boolean, setAi: (Boolean) -> Unit,
    useOrderbook: Boolean, setOrderbook: (Boolean) -> Unit,
    record: Boolean, setRecord: (Boolean) -> Unit,
    hasGemini: Boolean, busy: Boolean, result: String, onRun: () -> Unit
) {
    Text("تحلیل Watchlist اصلی NOVA", style = MaterialTheme.typography.titleLarge)
    InfoCard("دارایی‌ها: عیار، سیلور، BTC و ETH. تمام امتیازها و تصمیم‌ها از هستهٔ اصلی NOVA می‌آیند؛ رابط اندروید سیگنال مستقلی نمی‌سازد.")
    ToggleRow("دموی مصنوعی (فقط آزمایش)", synthetic, setSynthetic)
    ToggleRow("افزودن تحلیل خبر", useNews, setNews, enabled = !synthetic)
    ToggleRow("افزودن Order Book نوبیتکس", useOrderbook, setOrderbook, enabled = !synthetic)
    ToggleRow("نظر دوم مستقل Gemini", useAi, setAi, enabled = !synthetic && hasGemini)
    ToggleRow("ثبت تحلیل واقعی در دفتر", record, setRecord, enabled = !synthetic)
    if (synthetic) InfoCard("دادهٔ دمو مصنوعی است؛ در دفتر واقعی ثبت نمی‌شود و نباید مبنای تصمیم مالی باشد.")
    Button(onClick = onRun, enabled = !busy, modifier = Modifier.fillMaxWidth()) { Text("اجرای تحلیل NOVA") }
    if (result.isNotBlank()) AnalysisResults(result)
}

@Composable
private fun AnalysisResults(raw: String) {
    val root = remember(raw) { try { JSONObject(raw) } catch (_: Exception) { JSONObject() } }
    val payload = root.optJSONObject("result")
    if (payload == null) { JsonPanel("نتیجهٔ تحلیل", raw); return }
    val assets = payload.optJSONArray("assets") ?: JSONArray()
    Text("گزارش تحلیل · ${payload.optInt("asset_count", assets.length())} از ۴ دارایی", style = MaterialTheme.typography.titleMedium)
    if (payload.optBoolean("is_synthetic")) {
        InfoCard(payload.optString("note", "دادهٔ مصنوعی؛ صرفاً برای آزمایش."))
    } else if (assets.length() < 4) {
        InfoCard("هشدار: Watchlist ناقص است. خروجی ناقص پیشنهاد نهایی محسوب نمی‌شود.")
    }
    for (index in 0 until assets.length()) {
        val asset = assets.optJSONObject(index) ?: continue
        val gate = asset.optJSONObject("decision_gate") ?: JSONObject()
        val decision = asset.optJSONObject("final_decision") ?: JSONObject()
        val factors = asset.optJSONArray("factors") ?: JSONArray()
        val history = asset.optJSONArray("history") ?: JSONArray()
        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(7.dp)) {
                Text(asset.optString("symbol", "دارایی"), style = MaterialTheme.typography.titleMedium)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MetricCard("قیمت", asset.optString("price", "—"), Modifier.weight(1f))
                    MetricCard("امتیاز", asset.optString("score", "—"), Modifier.weight(1f))
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MetricCard("کیفیت داده", percentText(asset.opt("data_quality")), Modifier.weight(1f))
                    MetricCard("احتمال صعود", percentText(asset.opt("probability_up")), Modifier.weight(1f))
                }
                Text("جهت عوامل: ${asset.optString("factor_recommendation", "نامشخص")}")
                if (decision.length() > 0) {
                    Text("تصمیم نهایی: ${decision.optString("label", "نامشخص")} · Risk gate: ${decision.optString("risk_gate", "نامشخص")}", style = MaterialTheme.typography.bodyMedium)
                    if (decision.optString("reasoning").isNotBlank()) Text(decision.optString("reasoning"), style = MaterialTheme.typography.bodySmall)
                }
                if (gate.optString("status") == "NO_TRADE") {
                    Text("NO_TRADE: ${gate.optJSONArray("reasons")?.let { arr -> (0 until arr.length()).joinToString("، ") { arr.optString(it) } } ?: "شواهد کافی نیست"}", color = MaterialTheme.colorScheme.error)
                }
                Text("افق: ${asset.optString("horizon", "—")} · رژیم: ${asset.optString("regime", "—")} · وضعیت احتمال: ${asset.optString("probability_status", "unavailable")}", style = MaterialTheme.typography.labelSmall)
                if (history.length() >= 2) {
                    Text("روند قیمت · ${history.length()} نقطه", style = MaterialTheme.typography.labelLarge)
                    HistoryChart(history)
                }
                if (factors.length() > 0) {
                    Text("عوامل تحلیل", style = MaterialTheme.typography.titleSmall)
                    for (i in 0 until factors.length()) {
                        val factor = factors.optJSONObject(i) ?: continue
                        Text("• ${factor.optString("name", "عامل")}: ${factor.optString("score", "—")} · وزن ${factor.optString("weight", "—")}", style = MaterialTheme.typography.bodySmall)
                        if (factor.optString("detail").isNotBlank()) Text(factor.optString("detail"), style = MaterialTheme.typography.labelSmall)
                    }
                }
                JsonPanel("شواهد، منبع و فراداده", asset.toString())
            }
        }
    }
    if (payload.optBoolean("recorded")) InfoCard("ثبت تحلیل در دفتر انجام شد.")
}

private fun percentText(value: Any?): String {
    if (value == null || value == JSONObject.NULL) return "در دسترس نیست"
    val number = value.toString().toDoubleOrNull() ?: return value.toString()
    return if (kotlin.math.abs(number) <= 1.0) String.format(java.util.Locale.US, "%.1f%%", number * 100.0)
           else String.format(java.util.Locale.US, "%.1f%%", number)
}

@Composable
private fun HistoryChart(history: JSONArray) {
    val values = remember(history) {
        (0 until history.length()).mapNotNull { index ->
            val item = history.optJSONObject(index) ?: return@mapNotNull null
            item.optDouble("close", Double.NaN).takeIf { it.isFinite() }
        }
    }
    if (values.size < 2) return
    val lineColor = MaterialTheme.colorScheme.primary
    Canvas(Modifier.fillMaxWidth().height(116.dp)) {
        val minimum = values.minOrNull() ?: return@Canvas
        val maximum = values.maxOrNull() ?: return@Canvas
        val range = (maximum - minimum).takeIf { it > 0.0 } ?: 1.0
        val path = Path()
        values.forEachIndexed { index, value ->
            val x = size.width * index.toFloat() / (values.size - 1).toFloat()
            val y = size.height - (((value - minimum) / range).toFloat() * (size.height - 8.dp.toPx())) - 4.dp.toPx()
            if (index == 0) path.moveTo(x, y) else path.lineTo(x, y)
        }
        drawPath(path, lineColor, style = Stroke(width = 3.dp.toPx()))
    }
}

@Composable
private fun BacktestPage(
    symbol: String, setSymbol: (String) -> Unit, strategy: String, setStrategy: (String) -> Unit,
    strategies: List<String>, balance: String, setBalance: (String) -> Unit,
    risk: String, setRisk: (String) -> Unit, synthetic: Boolean, setSynthetic: (Boolean) -> Unit,
    busy: Boolean, result: String, onRun: () -> Unit
) {
    Text("بک‌تست با موتور NOVA", style = MaterialTheme.typography.titleLarge)
    InfoCard("بک‌تست تضمین‌کنندهٔ عملکرد آینده نیست. در حالت دمو دادهٔ مصنوعی استفاده می‌شود و سفارشی ارسال نمی‌شود.")
    ToggleRow("دادهٔ دمو مصنوعی", synthetic, setSynthetic)
    OutlinedTextField(symbol, setSymbol, label = { Text("نماد") }, modifier = Modifier.fillMaxWidth(), singleLine = true)
    OutlinedTextField(strategy, setStrategy, label = { Text("نام استراتژی (از لیست زیر)") }, modifier = Modifier.fillMaxWidth(), singleLine = true)
    Text("استراتژی‌های موجود: ${strategies.joinToString("، ")}", style = MaterialTheme.typography.bodySmall)
    OutlinedTextField(balance, setBalance, label = { Text("سرمایهٔ فرضی") }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal), modifier = Modifier.fillMaxWidth())
    OutlinedTextField(risk, setRisk, label = { Text("ریسک هر معامله (%) · حداکثر ۵") }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal), modifier = Modifier.fillMaxWidth())
    Button(onClick = onRun, enabled = !busy, modifier = Modifier.fillMaxWidth()) { Text("اجرای بک‌تست") }
    if (result.isNotBlank()) JsonPanel("خروجی و معاملات شبیه‌سازی‌شده", result)
}

@Composable
private fun DataPage(title: String, value: String, busy: Boolean, onLoad: () -> Unit, buttonLabel: String) {
    Text(title, style = MaterialTheme.typography.titleLarge)
    Button(onClick = onLoad, enabled = !busy, modifier = Modifier.fillMaxWidth()) { Text(buttonLabel) }
    if (value.isNotBlank()) JsonPanel("دادهٔ ذخیره‌شده", value)
    else InfoCard("برای مشاهدهٔ اطلاعات ذخیره‌شده، دکمهٔ بارگذاری را بزن.")
}

@Composable
private fun JournalPage(
    journal: String, learning: String,
    entryId: String, setEntryId: (String) -> Unit,
    outcomeType: String, setOutcomeType: (String) -> Unit,
    value: String, setValue: (String) -> Unit,
    feedback: String, setFeedback: (String) -> Unit,
    updateOutcomes: Boolean, setUpdateOutcomes: (Boolean) -> Unit,
    minSamples: String, setMinSamples: (String) -> Unit,
    busy: Boolean, onLoad: () -> Unit, onSave: () -> Unit, onLearn: () -> Unit
) {
    Text("دفتر تصمیم‌ها و چرخهٔ یادگیری", style = MaterialTheme.typography.titleLarge)
    Button(onClick = onLoad, enabled = !busy, modifier = Modifier.fillMaxWidth()) { Text("بارگذاری دفتر تصمیم‌ها") }
    if (journal.isNotBlank()) JsonPanel("دفتر تصمیم‌ها", journal)
    Divider()
    Text("ثبت دستی نتیجهٔ یک تحلیل", style = MaterialTheme.typography.titleMedium)
    val unresolved = remember(journal) {
        try {
            val rows = JSONObject(journal).optJSONArray("entries") ?: JSONArray()
            (0 until rows.length()).mapNotNull { idx ->
                val row = rows.optJSONObject(idx) ?: return@mapNotNull null
                if (row.isNull("outcome_return_pct")) row else null
            }
        } catch (_: Exception) { emptyList() }
    }
    unresolved.forEach { row ->
        val id = row.optString("id", "")
        if (id.isNotBlank()) {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween) {
                Column(Modifier.weight(1f)) {
                    Text(row.optString("symbol", "نماد نامشخص"), style = MaterialTheme.typography.bodyMedium)
                    Text(row.optString("date", ""), style = MaterialTheme.typography.labelSmall)
                }
                TextButton(onClick = { setEntryId(id) }) { Text("انتخاب") }
            }
        }
    }
    OutlinedTextField(entryId, setEntryId, label = { Text("شناسهٔ رکورد (ID)") }, modifier = Modifier.fillMaxWidth())
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        FilterChip(selected = outcomeType == "price", onClick = { setOutcomeType("price") }, label = { Text("قیمت نتیجه") })
        FilterChip(selected = outcomeType == "return", onClick = { setOutcomeType("return") }, label = { Text("بازده درصدی") })
    }
    OutlinedTextField(value, setValue, label = { Text(if (outcomeType == "price") "قیمت نتیجه" else "بازده بازار (%)") }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal), modifier = Modifier.fillMaxWidth())
    OutlinedTextField(feedback, setFeedback, label = { Text("بازخورد اختیاری") }, modifier = Modifier.fillMaxWidth())
    Button(onClick = onSave, enabled = !busy && entryId.isNotBlank() && (value.toDoubleOrNull() != null), modifier = Modifier.fillMaxWidth()) { Text("ثبت نتیجه") }
    Divider()
    Text("اجرای یادگیری", style = MaterialTheme.typography.titleMedium)
    ToggleRow("ابتدا نتایج سررسیدشده را از providerهای واقعی به‌روزرسانی کن", updateOutcomes, setUpdateOutcomes)
    OutlinedTextField(minSamples, setMinSamples, label = { Text("حداقل نمونه برای یادگیری (پیش‌فرض ۱۲۰)") }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number), modifier = Modifier.fillMaxWidth())
    Button(onClick = onLearn, enabled = !busy && (minSamples.toIntOrNull() ?: 0) >= 20, modifier = Modifier.fillMaxWidth()) { Text("اجرای چرخهٔ یادگیری") }
    if (learning.isNotBlank()) JsonPanel("گزارش یادگیری", learning)
    InfoCard("نمونهٔ کم، مدل قابل‌اعتماد نمی‌سازد. آموزش و ارتقای Champion همچنان تابع gateهای پژوهشی هسته است.")
}

@Composable
private fun HealthPage(
    gemini: String, setGemini: (String) -> Unit, news: String, setNews: (String) -> Unit,
    showGemini: Boolean, setShowGemini: (Boolean) -> Unit,
    showNews: Boolean, setShowNews: (Boolean) -> Unit,
    includeGemini: Boolean, setIncludeGemini: (Boolean) -> Unit,
    timeout: String, setTimeout: (String) -> Unit,
    health: String, busy: Boolean, onSave: () -> Unit, onRun: () -> Unit
) {
    Text("سلامت اتصال و تنظیمات", style = MaterialTheme.typography.titleLarge)
    InfoCard("هسته و محاسبات روی گوشی اجرا می‌شوند. بررسی زیر فقط درخواست‌های read-only به providerها می‌فرستد؛ هیچ سفارش معاملاتی ایجاد نمی‌کند.")
    Text("کلیدهای API · به‌صورت رمزگذاری‌شده در حافظهٔ خصوصی گوشی ذخیره می‌شوند", style = MaterialTheme.typography.titleMedium)
    SecretField("Gemini API Key", gemini, setGemini, showGemini, setShowGemini)
    SecretField("NewsAPI Key", news, setNews, showNews, setShowNews)
    Button(onClick = onSave, enabled = !busy, modifier = Modifier.fillMaxWidth()) { Text("ذخیرهٔ امن کلیدها") }
    Divider()
    ToggleRow("بررسی Gemini در Health Check", includeGemini, setIncludeGemini, enabled = gemini.isNotBlank())
    OutlinedTextField(timeout, setTimeout, label = { Text("Timeout (ثانیه، ۳ تا ۱۵)") }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number), modifier = Modifier.fillMaxWidth())
    Button(onClick = onRun, enabled = !busy && (timeout.toDoubleOrNull() ?: 0.0) in 3.0..15.0, modifier = Modifier.fillMaxWidth()) { Text("اجرای Read-only Health Check") }
    if (health.isNotBlank()) JsonPanel("گزارش سلامت providerها", health)
}

@Composable
private fun SecretField(label: String, value: String, onChange: (String) -> Unit,
                        visible: Boolean, setVisible: (Boolean) -> Unit) {
    OutlinedTextField(
        value = value, onValueChange = onChange, label = { Text(label) },
        visualTransformation = if (visible) androidx.compose.ui.text.input.VisualTransformation.None else PasswordVisualTransformation(),
        trailingIcon = { TextButton(onClick = { setVisible(!visible) }) { Text(if (visible) "مخفی" else "نمایش") } },
        singleLine = true, modifier = Modifier.fillMaxWidth()
    )
}

@Composable
private fun GuidePage() {
    Text("راهنمای استفاده از NOVA", style = MaterialTheme.typography.titleLarge)
    InfoCard("۱) ابتدا وضعیت اتصال providerها را بررسی کن. ۲) برای آزمایش اولیه از دمو استفاده کن. ۳) سپس تحلیل واقعی را اجرا کن و کامل‌بودن چهار دارایی را بررسی کن. ۴) تحلیل‌های واقعی مجاز می‌توانند در دفتر تصمیم ثبت شوند. ۵) پس از رسیدن افق ارزیابی، نتیجه‌ها را ثبت و چرخهٔ یادگیری را به‌صورت صریح اجرا کن.")
    InfoCard("هستهٔ تصمیم، امتیاز عوامل، کیفیت داده، مدل‌های احتمالی، news/event intelligence، ریسک، بک‌تست، PIT و یادگیری همان ماژول‌های اصلی پروژه هستند. اپ اندروید نقش رابط و پل اجرا را دارد.")
    InfoCard("این نسخه research / shadow / paper-only است و مسیر سفارش واقعی ندارد. دمو با دادهٔ مصنوعی است و نباید مبنای تصمیم مالی قرار بگیرد. NOVA سود را تضمین نمی‌کند.")
    InfoCard("بدون اینترنت، پردازش داده و مدل‌های ذخیره‌شده روی گوشی باقی می‌مانند؛ اما دریافت قیمت و خبر زنده و استفاده از Gemini به اینترنت و سرویس‌های مربوط نیاز دارد.")
}

@Composable
private fun ToggleRow(label: String, checked: Boolean, onChange: (Boolean) -> Unit, enabled: Boolean = true) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween) {
        Text(label, modifier = Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
        Switch(checked = checked, onCheckedChange = onChange, enabled = enabled)
    }
}

@Composable
private fun MetricCard(label: String, value: String, modifier: Modifier = Modifier) {
    Card(modifier) { Column(Modifier.padding(14.dp)) { Text(label, style = MaterialTheme.typography.labelMedium); Text(value, style = MaterialTheme.typography.titleLarge) } }
}

@Composable
private fun InfoCard(text: String) {
    Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(14.dp)) { Text(text, Modifier.padding(14.dp), style = MaterialTheme.typography.bodyMedium) }
}

@Composable
private fun JsonPanel(title: String, raw: String) {
    val pretty = remember(raw) {
        try {
            val t = raw.trim()
            if (t.startsWith("{")) JSONObject(t).toString(2)
            else if (t.startsWith("[")) JSONArray(t).toString(2)
            else raw
        } catch (_: Exception) { raw }
    }
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(12.dp)) {
            Text(title, style = MaterialTheme.typography.titleMedium)
            Spacer(Modifier.height(8.dp))
            Text(pretty, fontFamily = FontFamily.Monospace, fontSize = 11.sp)
        }
    }
}

private object SecretVault {
    private const val PREFS = "nova_secure_settings"
    private const val ALIAS = "nova.android.settings.aesgcm.v1"

    private fun secretKey(): java.security.SecretKey {
        val keyStore = java.security.KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        val old = keyStore.getKey(ALIAS, null) as? java.security.SecretKey
        if (old != null) return old
        val generator = javax.crypto.KeyGenerator.getInstance(android.security.keystore.KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        val spec = android.security.keystore.KeyGenParameterSpec.Builder(
            ALIAS,
            android.security.keystore.KeyProperties.PURPOSE_ENCRYPT or android.security.keystore.KeyProperties.PURPOSE_DECRYPT
        ).setBlockModes(android.security.keystore.KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(android.security.keystore.KeyProperties.ENCRYPTION_PADDING_NONE)
            .setRandomizedEncryptionRequired(true)
            .build()
        generator.init(spec)
        return generator.generateKey()
    }

    fun put(context: android.content.Context, name: String, value: String) {
        val prefs = context.getSharedPreferences(PREFS, android.content.Context.MODE_PRIVATE)
        if (value.isBlank()) { prefs.edit().remove(name).apply(); return }
        val cipher = javax.crypto.Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(javax.crypto.Cipher.ENCRYPT_MODE, secretKey())
        val encrypted = cipher.iv + cipher.doFinal(value.toByteArray(Charsets.UTF_8))
        val encoded = android.util.Base64.encodeToString(encrypted, android.util.Base64.NO_WRAP)
        prefs.edit().putString(name, encoded).apply()
    }

    fun get(context: android.content.Context, name: String): String? {
        val encoded = context.getSharedPreferences(PREFS, android.content.Context.MODE_PRIVATE).getString(name, null) ?: return null
        return try {
            val bytes = android.util.Base64.decode(encoded, android.util.Base64.NO_WRAP)
            if (bytes.size <= 12) return null
            val iv = bytes.copyOfRange(0, 12)
            val payload = bytes.copyOfRange(12, bytes.size)
            val cipher = javax.crypto.Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(javax.crypto.Cipher.DECRYPT_MODE, secretKey(), javax.crypto.spec.GCMParameterSpec(128, iv))
            String(cipher.doFinal(payload), Charsets.UTF_8)
        } catch (_: Exception) { null }
    }
}
