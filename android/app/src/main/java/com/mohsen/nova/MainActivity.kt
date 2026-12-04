package com.mohsen.nova

import android.os.Bundle
import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import android.content.Intent
import android.net.Uri
import androidx.activity.ComponentActivity
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.activity.compose.setContent
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.clickable
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.geometry.Offset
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
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.draw.clip
import coil.compose.AsyncImage
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.chaquo.python.Python
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

class MainActivity : ComponentActivity() {
    @Suppress("DEPRECATION")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.statusBarColor = android.graphics.Color.BLACK
        window.navigationBarColor = android.graphics.Color.BLACK
        window.decorView.systemUiVisibility = 0
        setContent { NovaApp() }
    }
}

private enum class NovaPage(val label: String) {
    HOME("خانه"), ANALYSIS("تحلیل"), NEWS("اخبار"), TOOLS("امکانات"), WEB("جست‌وجوی وب"),
    BACKTEST("بک‌تست"), PAPER("پیپر"), JOURNAL("دفتر"), MODELS("مدل‌ها"),
    HEALTH("تنظیمات"), UPDATES("آپدیت"), GUIDE("راهنما"), REPORT("گزارش برنامه")
}

internal object PythonBridge {
    private fun module() = Python.getInstance().getModule("android_bridge")
    fun initialize(
        stateDir: String,
        geminiKey: String,
        xaiKey: String,
        cloudflareToken: String,
        cloudflareAccount: String,
        openRouterKey: String,
        firecrawlKey: String
    ): String = module().callAttr(
        "initialize", stateDir, geminiKey, "", true,
        xaiKey, cloudflareToken, cloudflareAccount, openRouterKey, firecrawlKey
    ).toString()
    fun call(name: String, vararg args: Any): String = module().callAttr(name, *args).toString()
}

private object NovaLocalStorage {
    private const val PREFS = "nova_local_ui_state"
    fun preferences(context: android.content.Context) =
        context.getSharedPreferences(PREFS, android.content.Context.MODE_PRIVATE)
    fun string(context: android.content.Context, key: String, fallback: String) =
        preferences(context).getString(key, fallback) ?: fallback
    fun bool(context: android.content.Context, key: String, fallback: Boolean) =
        preferences(context).getBoolean(key, fallback)

    fun learningSampleThreshold(context: android.content.Context): String {
        val prefs = preferences(context)
        val migrationKey = "learning_threshold_15_18_migrated"
        val alreadyMigrated = prefs.getBoolean(migrationKey, false)
        val stored = prefs.getString("min_samples", null)
        // The previous default of 100 kept existing installations on the old
        // threshold after updating. Migrate that untouched default once, while
        // preserving any custom threshold explicitly chosen by the user.
        val selected = when {
            stored.isNullOrBlank() -> "40"
            !alreadyMigrated && stored == "100" -> "40"
            else -> stored
        }
        if (!alreadyMigrated) {
            prefs.edit()
                .putString("min_samples", selected)
                .putBoolean(migrationKey, true)
                .apply()
        }
        return selected
    }
    private fun snapshotFile(context: android.content.Context, name: String): java.io.File {
        val directory = java.io.File(context.filesDir, "nova_state/ui_cache")
        if (!directory.exists()) directory.mkdirs()
        return java.io.File(directory, name)
    }
    fun readSnapshot(context: android.content.Context, name: String): String = try {
        val file = snapshotFile(context, name)
        if (file.isFile && file.length() <= 8L * 1024L * 1024L) file.readText(Charsets.UTF_8) else ""
    } catch (_: Exception) { "" }
    fun writeSnapshot(context: android.content.Context, name: String, value: String) {
        if (value.isBlank() || value.length > 8 * 1024 * 1024) return
        try {
            val file = snapshotFile(context, name)
            val temporary = java.io.File(file.parentFile, file.name + ".tmp")
            temporary.writeText(value, Charsets.UTF_8)
            if (!temporary.renameTo(file)) {
                file.writeText(value, Charsets.UTF_8)
                temporary.delete()
            }
        } catch (_: Exception) { }
    }
}

@Composable
private fun NovaApp() {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val installedVersionName = remember(context) {
        runCatching { context.packageManager.getPackageInfo(context.packageName, 0).versionName }
            .getOrNull() ?: "نامشخص"
    }
    val isDebugInstall = remember(context) {
        (context.applicationInfo.flags and android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE) != 0
            || context.packageName.endsWith(".debug")
    }
    val lifecycleOwner = context as? ComponentActivity
    var isForeground by remember {
        mutableStateOf(lifecycleOwner?.lifecycle?.currentState?.isAtLeast(Lifecycle.State.STARTED) == true)
    }
    DisposableEffect(lifecycleOwner) {
        val observer = LifecycleEventObserver { _, event ->
            when (event) {
                Lifecycle.Event.ON_START -> isForeground = true
                Lifecycle.Event.ON_STOP -> isForeground = false
                else -> Unit
            }
        }
        lifecycleOwner?.lifecycle?.addObserver(observer)
        onDispose { lifecycleOwner?.lifecycle?.removeObserver(observer) }
    }
    val uiPrefs = remember(context) { NovaLocalStorage.preferences(context) }
    val notificationSymbol = remember(context) {
        (context as? ComponentActivity)?.intent?.getStringExtra(NovaSignalNotifications.EXTRA_SIGNAL_SYMBOL).orEmpty()
    }
    var page by remember {
        mutableStateOf(
            if (notificationSymbol.isNotBlank()) NovaPage.ANALYSIS else NovaPage.HOME
        )
    }
    var showBackgroundConsent by remember {
        mutableStateOf(!uiPrefs.getBoolean("background_setup_decided", false))
    }
    val notificationPermissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        uiPrefs.edit().putBoolean("notification_permission_granted", granted).apply()
    }
    var showMorePages by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var coreReady by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    var statusJson by remember { mutableStateOf(NovaLocalStorage.readSnapshot(context, "status.json").ifBlank { "{}" }) }
    var strategies by remember { mutableStateOf(listOf("trend_follow_rsi")) }
    var analysisJson by remember { mutableStateOf(NovaLocalStorage.readSnapshot(context, "analysis.json")) }
    var backtestJson by remember { mutableStateOf(NovaLocalStorage.readSnapshot(context, "backtest.json")) }
    var paperJson by remember { mutableStateOf(NovaLocalStorage.readSnapshot(context, "paper.json")) }
    var journalJson by remember { mutableStateOf(NovaLocalStorage.readSnapshot(context, "journal.json")) }
    var learningJson by remember { mutableStateOf(NovaLocalStorage.readSnapshot(context, "learning.json")) }
    var modelsJson by remember { mutableStateOf(NovaLocalStorage.readSnapshot(context, "models.json")) }
    var healthJson by remember { mutableStateOf(NovaLocalStorage.readSnapshot(context, "health.json")) }
    var providerStatusJson by remember { mutableStateOf(NovaLocalStorage.readSnapshot(context, "providers.json")) }
    var newsJson by remember { mutableStateOf(NovaLocalStorage.readSnapshot(context, "news.json")) }
    var marketSourcesJson by remember { mutableStateOf(NovaLocalStorage.readSnapshot(context, "market_sources.json")) }
    var webJson by remember { mutableStateOf(NovaLocalStorage.readSnapshot(context, "web.json")) }
    var updateJson by remember { mutableStateOf(NovaLocalStorage.readSnapshot(context, "updates.json")) }
    var activityJson by remember { mutableStateOf("") }
    var lastNewsAutoKey by remember { mutableStateOf("") }
    var lastReportAutoLoad by remember { mutableStateOf(false) }

    var geminiKey by remember { mutableStateOf(SecretVault.get(context, "gemini") ?: "") }
    var xaiKey by remember { mutableStateOf(SecretVault.get(context, "xai") ?: "") }
    var cloudflareToken by remember { mutableStateOf(SecretVault.get(context, "cloudflare_token") ?: "") }
    var cloudflareAccount by remember { mutableStateOf(SecretVault.get(context, "cloudflare_account") ?: "") }
    var openRouterKey by remember { mutableStateOf(SecretVault.get(context, "openrouter") ?: "") }
    var firecrawlKey by remember { mutableStateOf(SecretVault.get(context, "firecrawl") ?: "") }
    var showGeminiKey by remember { mutableStateOf(false) }
    var showXaiKey by remember { mutableStateOf(false) }
    var showCloudflareToken by remember { mutableStateOf(false) }
    var showOpenRouterKey by remember { mutableStateOf(false) }
    var showFirecrawlKey by remember { mutableStateOf(false) }
    var newsAsset by remember { mutableStateOf(NovaLocalStorage.string(context, "news_asset", "all")) }
    var webQuery by remember { mutableStateOf(NovaLocalStorage.string(context, "web_query", "تحلیل بازار طلا نقره بیت کوین اتریوم")) }

    var synthetic by remember { mutableStateOf(false) }
    var useNews by remember { mutableStateOf(NovaLocalStorage.bool(context, "use_news", true)) }
    var useAi by remember { mutableStateOf(NovaLocalStorage.bool(context, "use_ai", false)) }
    var useOrderbook by remember { mutableStateOf(NovaLocalStorage.bool(context, "use_orderbook", true)) }
    var record by remember { mutableStateOf(NovaLocalStorage.bool(context, "record", true)) }

    var btSymbol by remember { mutableStateOf(NovaLocalStorage.string(context, "bt_symbol", "BTC/USDT")) }
    var btStrategy by remember { mutableStateOf(NovaLocalStorage.string(context, "bt_strategy", "trend_follow_rsi")) }
    var btBalance by remember { mutableStateOf(NovaLocalStorage.string(context, "bt_balance", "10000")) }
    var btRisk by remember { mutableStateOf(NovaLocalStorage.string(context, "bt_risk", "1.0")) }
    var btSynthetic by remember { mutableStateOf(NovaLocalStorage.bool(context, "bt_synthetic", false)) }

    var manualId by remember { mutableStateOf(NovaLocalStorage.string(context, "manual_id", "")) }
    var manualType by remember { mutableStateOf(NovaLocalStorage.string(context, "manual_type", "price")) }
    var manualValue by remember { mutableStateOf(NovaLocalStorage.string(context, "manual_value", "")) }
    var manualFeedback by remember { mutableStateOf(NovaLocalStorage.string(context, "manual_feedback", "")) }
    var updateOutcomes by remember { mutableStateOf(NovaLocalStorage.bool(context, "update_outcomes", true)) }
    var minSamples by remember { mutableStateOf(NovaLocalStorage.learningSampleThreshold(context)) }

    var includeGeminiHealth by remember { mutableStateOf(NovaLocalStorage.bool(context, "include_gemini_health", false)) }
    var healthTimeout by remember { mutableStateOf(NovaLocalStorage.string(context, "health_timeout", "5")) }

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
    fun initializeLocal(): String = PythonBridge.initialize(
        context.filesDir.resolve("nova_state").absolutePath,
        geminiKey, xaiKey, cloudflareToken, cloudflareAccount, openRouterKey, firecrawlKey
    )

    fun saveKeysAndInit() {
        SecretVault.put(context, "gemini", geminiKey)
        SecretVault.put(context, "xai", xaiKey)
        SecretVault.put(context, "cloudflare_token", cloudflareToken)
        SecretVault.put(context, "cloudflare_account", cloudflareAccount)
        SecretVault.put(context, "openrouter", openRouterKey)
        SecretVault.put(context, "firecrawl", firecrawlKey)
        task({
            initializeLocal()
            val status = PythonBridge.call("status_json")
            val providers = PythonBridge.call("provider_status_json")
            val prices = PythonBridge.call("market_sources_json")
            withContext(Dispatchers.Main) {
                providerStatusJson = providers
                marketSourcesJson = prices
            }
            status
        }) { statusJson = it; coreReady = true }
    }

    fun openExternal(url: String) {
        try {
            if (url.startsWith("https://") || url.startsWith("http://")) {
                context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
            } else error = "نشانی معتبر برای بازکردن وجود ندارد."
        } catch (e: Exception) {
            error = "بازکردن پیوند انجام نشد: ${e.message ?: "خطای نامشخص"}"
        }
    }

    val aiConfigured = geminiKey.isNotBlank() || xaiKey.isNotBlank() ||
        (cloudflareToken.isNotBlank() && cloudflareAccount.isNotBlank()) || openRouterKey.isNotBlank()

    LaunchedEffect(aiConfigured) {
        // Keep the user's choice. A configured provider is available, not mandatory.
        if (!aiConfigured) useAi = false
    }

    LaunchedEffect(
        page, newsAsset, webQuery, synthetic, useNews, useAi, useOrderbook, record,
        btSymbol, btStrategy, btBalance, btRisk, btSynthetic, manualId, manualType,
        manualValue, manualFeedback, updateOutcomes, minSamples, includeGeminiHealth, healthTimeout
    ) {
        uiPrefs.edit()
            .putString("page", page.name)
            .putString("news_asset", newsAsset)
            .putString("web_query", webQuery)
            .putBoolean("synthetic", synthetic)
            .putBoolean("use_news", useNews)
            .putBoolean("use_ai", useAi)
            .putBoolean("use_orderbook", useOrderbook)
            .putBoolean("record", record)
            .putString("bt_symbol", btSymbol)
            .putString("bt_strategy", btStrategy)
            .putString("bt_balance", btBalance)
            .putString("bt_risk", btRisk)
            .putBoolean("bt_synthetic", btSynthetic)
            .putString("manual_id", manualId)
            .putString("manual_type", manualType)
            .putString("manual_value", manualValue)
            .putString("manual_feedback", manualFeedback)
            .putBoolean("update_outcomes", updateOutcomes)
            .putString("min_samples", minSamples)
            .putBoolean("include_gemini_health", includeGeminiHealth)
            .putString("health_timeout", healthTimeout)
            .apply()
    }

    LaunchedEffect(
        statusJson, analysisJson, backtestJson, paperJson, journalJson, learningJson,
        modelsJson, healthJson, providerStatusJson, newsJson, marketSourcesJson, webJson, updateJson
    ) {
        withContext(Dispatchers.IO) {
            NovaLocalStorage.writeSnapshot(context, "status.json", statusJson)
            NovaLocalStorage.writeSnapshot(context, "analysis.json", analysisJson)
            NovaLocalStorage.writeSnapshot(context, "backtest.json", backtestJson)
            NovaLocalStorage.writeSnapshot(context, "paper.json", paperJson)
            NovaLocalStorage.writeSnapshot(context, "journal.json", journalJson)
            NovaLocalStorage.writeSnapshot(context, "learning.json", learningJson)
            NovaLocalStorage.writeSnapshot(context, "models.json", modelsJson)
            NovaLocalStorage.writeSnapshot(context, "health.json", healthJson)
            NovaLocalStorage.writeSnapshot(context, "providers.json", providerStatusJson)
            NovaLocalStorage.writeSnapshot(context, "news.json", newsJson)
            NovaLocalStorage.writeSnapshot(context, "market_sources.json", marketSourcesJson)
            NovaLocalStorage.writeSnapshot(context, "web.json", webJson)
            NovaLocalStorage.writeSnapshot(context, "updates.json", updateJson)
        }
    }

    LaunchedEffect(isForeground, coreReady) {
        if (isForeground && coreReady) {
            while (isActive) {
                delay(15_000L)
                if (!busy) {
                    try {
                        val fresh = withContext(Dispatchers.IO) {
                            PythonBridge.call("market_sources_json")
                        }
                        val payload = JSONObject(fresh)
                        if (payload.optBoolean("ok", false)) marketSourcesJson = fresh
                    } catch (_: Exception) {
                        // Keep the last locally saved quote snapshot on temporary network errors.
                    }
                }
            }
        }
    }

    LaunchedEffect(Unit) {
        NovaSignalNotifications.ensureChannel(context)
        task({
            initializeLocal()
            val s = PythonBridge.call("status_json")
            val providers = PythonBridge.call("provider_status_json")
            val prices = PythonBridge.call("market_sources_json")
            withContext(Dispatchers.Main) {
                providerStatusJson = providers
                marketSourcesJson = prices
            }
            val st = PythonBridge.call("strategies_json")
            withContext(Dispatchers.Main) {
                try {
                    val arr = JSONObject(st).optJSONArray("strategies") ?: JSONArray()
                    strategies = (0 until arr.length()).map { arr.optString(it) }.ifEmpty { listOf("trend_follow_rsi") }
                    if (btStrategy !in strategies) btStrategy = strategies.first()
                } catch (_: Exception) { }
            }
            s
        }) { statusJson = it; coreReady = true }
    }

    LaunchedEffect(coreReady, showBackgroundConsent) {
        if (coreReady && !showBackgroundConsent) {
            NovaBackgroundScheduler.ensureEnabled(context)
        }
    }

    LaunchedEffect(page, newsAsset, coreReady, busy) {
        // Do not lose the one-shot auto-load when another task is busy during
        // navigation. Re-run as soon as busy becomes false, and mark the key
        // before scheduling task() so its busy=true recomposition cannot launch
        // a duplicate request.
        if (page != NovaPage.NEWS) {
            lastNewsAutoKey = ""
        } else if (coreReady && !busy && lastNewsAutoKey != newsAsset) {
            lastNewsAutoKey = newsAsset
            task({ PythonBridge.call("news_json", newsAsset, 40, false) }) { newsJson = it }
        }

        if (page != NovaPage.REPORT) {
            lastReportAutoLoad = false
        } else if (coreReady && !busy && !lastReportAutoLoad) {
            lastReportAutoLoad = true
            task({ PythonBridge.call("activity_log_json", 60) }) { activityJson = it }
        }
    }

    val primaryPages = listOf(NovaPage.HOME, NovaPage.ANALYSIS, NovaPage.NEWS, NovaPage.TOOLS)

    CompositionLocalProvider(LocalLayoutDirection provides LayoutDirection.Rtl) {
        MaterialTheme(colorScheme = darkColorScheme(
            primary = Color(0xFFB7E4D7),
            onPrimary = Color(0xFF10231D),
            primaryContainer = Color(0xFF1C332B),
            onPrimaryContainer = Color(0xFFDDF5EC),
            secondary = Color(0xFFC4B49B),
            onSecondary = Color(0xFF20242B),
            tertiary = Color(0xFFE7C78D),
            background = Color(0xFF08110C),
            onBackground = Color(0xFFF2F3F5),
            surface = Color(0xFF101A14),
            onSurface = Color(0xFFF2F3F5),
            surfaceVariant = Color(0xFF17251D),
            onSurfaceVariant = Color(0xFFADB4BE),
            outline = Color(0xFF395042),
            error = Color(0xFFFF7B83),
            errorContainer = Color(0xFF3A2025),
            onErrorContainer = Color(0xFFFFE8EA)
        )) {
            CompositionLocalProvider(LocalContentColor provides MaterialTheme.colorScheme.onSurface) {
            Box(
                Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background)
            ) {
                Scaffold(
                    containerColor = Color.Transparent,
                topBar = {
                    NovaTopBar(
                        page = page,
                        primaryPages = primaryPages,
                        showMorePages = showMorePages,
                        onShowMore = { showMorePages = true },
                        onDismissMore = { showMorePages = false },
                        onNavigate = { page = it }
                    )
                },
                bottomBar = {
                    NovaBottomBar(
                        page = page,
                        primaryPages = primaryPages,
                        onNavigate = { page = it }
                    )
                }
            ) { inner ->
                // Bound the page viewport to the space between Scaffold bars.
                // Only the inner page column scrolls, preventing cards from colliding with navigation.
                Column(
                    Modifier.fillMaxSize().padding(inner).imePadding(),
                    horizontalAlignment = Alignment.CenterHorizontally
                ) {
                    Column(
                        Modifier.weight(1f).fillMaxWidth().widthIn(max = 760.dp)
                            .verticalScroll(rememberScrollState())
                            .padding(horizontal = 14.dp, vertical = 12.dp),
                        verticalArrangement = Arrangement.spacedBy(12.dp)
                    ) {
                    if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                    if (error.isNotBlank()) {
                        Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.errorContainer)) {
                            Text(error, Modifier.padding(12.dp), color = MaterialTheme.colorScheme.onErrorContainer)
                        }
                    }
                    when (page) {
                        NovaPage.HOME -> HomePage(
                            statusJson, analysisJson, busy, aiConfigured, marketSourcesJson,
                            onOpenBackgroundSettings = { showBackgroundConsent = true },
                            onRefreshPrices = {
                                task({ PythonBridge.call("market_sources_json") }) { marketSourcesJson = it }
                            },
                            refresh = ::refreshStatus,
                            onAnalyze = {
                                task({
                                    PythonBridge.call("analysis_json", false, useNews, useAi, useOrderbook, record)
                                }) { analysisJson = it }
                            },
                            onOpenTools = { page = NovaPage.TOOLS }
                        )
                        NovaPage.TOOLS -> ToolsPage(onNavigate = { page = it })
                        NovaPage.REPORT -> ProgramReportPage(
                            activityJson, busy,
                            onRefresh = { task({ PythonBridge.call("activity_log_json", 60) }) { activityJson = it } }
                        )
                        NovaPage.ANALYSIS -> AnalysisPage(
                            synthetic, { synthetic = it }, useNews, { useNews = it }, useAi, { useAi = it },
                            useOrderbook, { useOrderbook = it }, record, { record = it },
                            aiConfigured, busy, analysisJson,
                            onRun = {
                                task({
                                    PythonBridge.call("analysis_json", false, useNews, useAi, useOrderbook, record)
                                }) {
                                    analysisJson = it
                                }
                            },
                            focusSymbol = notificationSymbol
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
                        NovaPage.NEWS -> NewsPage(
                            newsAsset, { newsAsset = it }, newsJson, busy,
                            onLoad = { task({ PythonBridge.call("news_json", newsAsset, 40, false) }) { newsJson = it } },
                            onOpenUrl = ::openExternal
                        )
                        NovaPage.WEB -> WebPage(
                            webQuery, { webQuery = it }, webJson, busy,
                            onSearch = { task({ PythonBridge.call("web_search_json", webQuery, 6) }) { webJson = it } },
                            onOpenUrl = ::openExternal
                        )
                        NovaPage.PAPER -> DataPage("وضعیت شبیه‌سازی · فقط خواندنی", paperJson, busy, {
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
                                task({ PythonBridge.call("learning_json", updateOutcomes, samples) }) {
                                    learningJson = it
                                    task({ PythonBridge.call("journal_json") }) { journalJson = it }
                                }
                            }
                        )
                        NovaPage.MODELS -> DataPage("مدل‌ها و Champion registry", modelsJson, busy, {
                            task({ PythonBridge.call("models_json") }) { modelsJson = it }
                        }, "بارگذاری مدل‌ها")
                        NovaPage.HEALTH -> HealthPage(
                            geminiKey, { geminiKey = it }, xaiKey, { xaiKey = it },
                            cloudflareToken, { cloudflareToken = it }, cloudflareAccount, { cloudflareAccount = it },
                            openRouterKey, { openRouterKey = it }, firecrawlKey, { firecrawlKey = it },
                            showGeminiKey, { showGeminiKey = it }, showXaiKey, { showXaiKey = it },
                            showCloudflareToken, { showCloudflareToken = it }, showOpenRouterKey, { showOpenRouterKey = it },
                            showFirecrawlKey, { showFirecrawlKey = it },
                            includeGeminiHealth, { includeGeminiHealth = it },
                            healthTimeout, { healthTimeout = it }, healthJson, providerStatusJson,
                            marketSourcesJson, busy,
                            onSave = ::saveKeysAndInit,
                            onRun = {
                                val timeout = healthTimeout.toDoubleOrNull() ?: 5.0
                                task({
                                    val health = PythonBridge.call("health_json", includeGeminiHealth, timeout)
                                    providerStatusJson = PythonBridge.call("provider_status_json")
                                    health
                                }) { healthJson = it }
                            },
                            onMarketCheck = {
                                task({ PythonBridge.call("market_sources_json") }) { marketSourcesJson = it }
                            },
                            onOpenUrl = ::openExternal
                        )
                        NovaPage.UPDATES -> UpdatesPage(
                            updateJson, busy, isDebugInstall, installedVersionName,
                            onCheck = { task({ PythonBridge.call("app_update_json") }) { updateJson = it } },
                            onOpenUrl = ::openExternal
                        )
                        NovaPage.GUIDE -> GuidePage()
                    }
                    Spacer(Modifier.height(20.dp))
                    if (showBackgroundConsent) {
                        AlertDialog(
                            onDismissRequest = { },
                            title = { Text("فعال‌سازی اعلان و پردازش پس‌زمینه") },
                            text = {
                                Text(
                                    "با تأیید، NOVA در پس‌زمینه و با زمان‌بندی استاندارد اندروید، قیمت‌ها، خبرهای طلا و نقره و رمزارزها را بررسی می‌کند، تحلیل چهار دارایی را به‌روز می‌کند و فقط در موقعیت‌های مهم و تأییدشده اعلان می‌فرستد. WorkManager زودتر از هر ۱۵ دقیقه اجرا نمی‌شود و زمان اجرای واقعی به اینترنت، باتری و محدودیت‌های اندروید بستگی دارد؛ اندروید مجوز جداگانه‌ای برای اجرای بی‌وقفه ارائه نمی‌کند. با توقف اجباری برنامه، اجرای کارها تا بازشدن دوباره متوقف می‌شود. NOVA هیچ سفارش خرید یا فروش ثبت نمی‌کند."
                                )
                            },
                            confirmButton = {
                                TextButton(onClick = {
                                    uiPrefs.edit()
                                        .putBoolean("background_setup_decided", true)
                                        .putBoolean(NovaBackgroundScheduler.ENABLED_KEY, true)
                                        .apply()
                                    if (Build.VERSION.SDK_INT >= 33 &&
                                        context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
                                    ) {
                                        notificationPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                                    }
                                    showBackgroundConsent = false
                                }) { Text("اجازه می‌دهم") }
                            },
                            dismissButton = {
                                TextButton(onClick = {
                                    uiPrefs.edit()
                                        .putBoolean("background_setup_decided", true)
                                        .putBoolean(NovaBackgroundScheduler.ENABLED_KEY, false)
                                        .apply()
                                    NovaBackgroundScheduler.disable(context)
                                    showBackgroundConsent = false
                                }) { Text("فعلاً نه") }
                            }
                        )
                    }
                    }
                }
            }
            if (showMorePages) {
                Box(
                    Modifier.fillMaxSize()
                        .background(Color.Black.copy(alpha = 0.72f))
                        .clickable { showMorePages = false }
                ) {
                    Column(
                        Modifier.align(Alignment.CenterStart)
                            .fillMaxHeight()
                            .widthIn(max = 288.dp)
                            .background(Color(0xFF121E17), RoundedCornerShape(topStart = 18.dp, bottomStart = 18.dp))
                            .clickable { }
                            .verticalScroll(rememberScrollState())
                            .padding(horizontal = 14.dp, vertical = 16.dp),
                        verticalArrangement = Arrangement.spacedBy(7.dp)
                    ) {
                        Row(
                            Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween
                        ) {
                            Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                Text("NOVA", style = MaterialTheme.typography.titleLarge,
                                    color = MaterialTheme.colorScheme.primary)
                                Text("دسترسی سریع", style = MaterialTheme.typography.labelSmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                            TextButton(onClick = { showMorePages = false }) { Text("بستن") }
                        }
                        Divider(color = MaterialTheme.colorScheme.outline)
                        NovaPage.values().filter { it !in primaryPages }.forEach { target ->
                            Surface(
                                modifier = Modifier.fillMaxWidth().heightIn(min = 44.dp).clickable {
                                    page = target
                                    showMorePages = false
                                },
                                color = if (page == target) MaterialTheme.colorScheme.primaryContainer else Color(0xFF121212),
                                shape = RoundedCornerShape(11.dp)
                            ) {
                                Row(
                                    Modifier.fillMaxWidth().padding(horizontal = 13.dp, vertical = 10.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.SpaceBetween
                                ) {
                                    Text(target.label, style = MaterialTheme.typography.bodyMedium,
                                        color = if (page == target) MaterialTheme.colorScheme.onPrimaryContainer
                                                else MaterialTheme.colorScheme.onSurface)
                                    Text("›", color = MaterialTheme.colorScheme.onSurfaceVariant)
                                }
                            }
                        }
                    }
                }
            }
            }
            }
        }
    }
}


@Composable
private fun NovaTopBar(
    page: NovaPage,
    primaryPages: List<NovaPage>,
    showMorePages: Boolean,
    onShowMore: () -> Unit,
    onDismissMore: () -> Unit,
    onNavigate: (NovaPage) -> Unit
) {
    Surface(
        modifier = Modifier.fillMaxWidth().statusBarsPadding()
            .padding(horizontal = 12.dp, vertical = 5.dp),
        shape = RoundedCornerShape(22.dp),
        color = Color(0xE80D1411),
        border = BorderStroke(
            1.dp,
            Brush.linearGradient(
                listOf(
                    Color.White.copy(alpha = 0.30f),
                    Color(0xFFB7E4D7).copy(alpha = 0.34f),
                    Color(0xFF8A744C).copy(alpha = 0.20f),
                    Color.White.copy(alpha = 0.08f)
                )
            )
        ),
        shadowElevation = 9.dp
    ) {
        Row(
            modifier = Modifier.fillMaxWidth().height(56.dp).padding(horizontal = 9.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(9.dp)
        ) {
            Surface(
                modifier = Modifier.size(40.dp).clickable { onShowMore() },
                shape = RoundedCornerShape(14.dp),
                color = Color(0xFF17211C),
                border = BorderStroke(1.dp, Color(0xFFB7E4D7).copy(alpha = 0.22f))
            ) {
                Box(contentAlignment = Alignment.Center) {
                    Text("☰", fontSize = 21.sp, color = MaterialTheme.colorScheme.primary)
                }
            }
            Column(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(1.dp)
            ) {
                Text(
                    page.label,
                    style = MaterialTheme.typography.titleMedium,
                    color = Color(0xFFF3F7F4),
                    fontWeight = androidx.compose.ui.text.font.FontWeight.SemiBold,
                    maxLines = 1
                )
                Text(
                    "پژوهش بازار · چهار دارایی",
                    style = MaterialTheme.typography.labelSmall,
                    color = Color(0xFF9DAEA5),
                    maxLines = 1
                )
            }
            Surface(
                shape = RoundedCornerShape(13.dp),
                color = Color(0xFF17241D),
                border = BorderStroke(1.dp, Color(0xFFB7E4D7).copy(alpha = 0.24f))
            ) {
                Text(
                    "NOVA",
                    Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
                    style = MaterialTheme.typography.labelLarge,
                    color = MaterialTheme.colorScheme.primary,
                    letterSpacing = 1.8.sp,
                    fontWeight = androidx.compose.ui.text.font.FontWeight.Bold
                )
            }
        }
    }
}

@Composable
private fun NovaBottomBar(
    page: NovaPage,
    primaryPages: List<NovaPage>,
    onNavigate: (NovaPage) -> Unit
) {
    val activePage = when (page) {
        NovaPage.WEB, NovaPage.BACKTEST, NovaPage.PAPER, NovaPage.JOURNAL,
        NovaPage.MODELS, NovaPage.HEALTH, NovaPage.UPDATES, NovaPage.GUIDE,
        NovaPage.REPORT -> NovaPage.TOOLS
        else -> page
    }
    Box(
        Modifier.fillMaxWidth().navigationBarsPadding()
            .padding(horizontal = 13.dp, vertical = 5.dp)
    ) {
        Surface(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(25.dp),
            color = Color(0xE80B100D),
            border = BorderStroke(
                1.dp,
                Brush.linearGradient(
                    listOf(
                        Color.White.copy(alpha = 0.28f),
                        Color(0xFFB7E4D7).copy(alpha = 0.28f),
                        Color(0xFF8A744C).copy(alpha = 0.18f),
                        Color.White.copy(alpha = 0.07f)
                    )
                )
            ),
            shadowElevation = 13.dp
        ) {
            Row(
                modifier = Modifier.fillMaxWidth().height(70.dp).padding(horizontal = 5.dp, vertical = 4.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(3.dp)
            ) {
                primaryPages.forEach { item ->
                    val selected = activePage == item
                    Surface(
                        modifier = Modifier.weight(1f).fillMaxHeight().clickable { onNavigate(item) },
                        shape = RoundedCornerShape(18.dp),
                        color = if (selected) Color(0xFF1B3027) else Color.Transparent,
                        border = if (selected)
                            BorderStroke(1.dp, Color(0xFFB7E4D7).copy(alpha = 0.28f))
                        else null
                    ) {
                        Column(
                            Modifier.fillMaxSize().padding(vertical = 5.dp),
                            horizontalAlignment = Alignment.CenterHorizontally,
                            verticalArrangement = Arrangement.Center
                        ) {
                            Text(
                                when (item) {
                                    NovaPage.HOME -> "⌂"
                                    NovaPage.ANALYSIS -> "✧"
                                    NovaPage.NEWS -> "▤"
                                    NovaPage.TOOLS -> "▦"
                                    else -> "◈"
                                },
                                fontSize = if (selected) 19.sp else 17.sp,
                                color = if (selected) Color(0xFFB7E4D7) else Color(0xFF87958D)
                            )
                            Text(
                                item.label,
                                fontSize = 10.sp,
                                maxLines = 1,
                                color = if (selected) Color(0xFFE0F3E9) else Color(0xFF929D97)
                            )
                        }
                    }
                }
            }
        }
    }
}
@Composable
private fun GlassTag(text: String, tint: Color) {
    Surface(
        shape = RoundedCornerShape(50),
        color = tint.copy(alpha = 0.10f),
        border = BorderStroke(1.dp, tint.copy(alpha = 0.26f))
    ) {
        Text(text, Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
            color = tint, style = MaterialTheme.typography.labelSmall, letterSpacing = 0.35.sp)
    }
}

@Composable
private fun PriceSnapshotPanel(raw: String, busy: Boolean, onRefresh: () -> Unit) {
    val root = remember(raw) { try { JSONObject(raw) } catch (_: Exception) { JSONObject() } }
    val result = root.optJSONObject("result")
    val quotes = result?.optJSONArray("quotes") ?: JSONArray()
    val wanted = listOf("عیار", "سیلور", "BTCIRT", "ETHIRT", "USD_IRR", "USDT_IRR")
    val selected = wanted.mapNotNull { symbol ->
        (0 until quotes.length()).asSequence()
            .mapNotNull { quotes.optJSONObject(it) }
            .firstOrNull { it.optString("symbol") == symbol }
    }
    Card(
        Modifier.fillMaxWidth(), shape = RoundedCornerShape(18.dp),
        colors = CardDefaults.cardColors(containerColor = Color(0xFF1A2921)),
        border = BorderStroke(1.dp, Brush.linearGradient(listOf(
            Color.White.copy(alpha = 0.25f), Color(0xFF425448), Color.White.copy(alpha = 0.06f)
        )))
    ) {
        Column(Modifier.padding(13.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("قیمت چهار دارایی و نرخ ارز مرجع", style = MaterialTheme.typography.titleMedium)
                    Text("نوبیتکس، TSETMC، دلار آزاد و تتر · بروزرسانی هنگام بازبودن برنامه", style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                TextButton(onClick = onRefresh, enabled = !busy) { Text("به‌روزرسانی") }
            }
            if (selected.isEmpty()) {
                Text("هنوز قیمت دریافت نشده است. اتصال شبکه را بررسی و به‌روزرسانی را اجرا کن.",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
            } else {
                selected.forEachIndexed { index, quote ->
                    val price = quote.optDouble("price", Double.NaN)
                    val symbol = quote.optString("symbol")
                    val unit = quote.optString("unit")
                    val value = if (price.isFinite()) {
                        if (unit == "تومان" || unit == "ریال") String.format(java.util.Locale.US, "%,.0f", price)
                        else String.format(java.util.Locale.US, "%,.4f", price)
                    } else "—"
                    val stamp = quote.optString("last_trade_at", quote.optString("as_of"))
                    val localFund = quote.optString("provider_id") == "tsetmc"
                    val providerName = quote.optString("provider", "منبع عمومی")
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                            Text(quote.optString("label", symbol), style = MaterialTheme.typography.bodyMedium)
                            val quoteIsLive = quote.optBoolean("is_live_quote")
                            val isStale = quote.optBoolean("stale") || (quote.has("is_live_quote") && !quoteIsLive)
                            Text(
                                (if (isStale) "مظنهٔ قدیمی / نیازمند بررسی"
                                 else if (localFund) "آخرین معاملهٔ تأییدشده"
                                 else "آخرین نرخ دریافت‌شده") +
                                    " · " + providerName +
                                    if (stamp.isNotBlank()) " · $stamp" else "",
                                style = MaterialTheme.typography.labelSmall,
                                color = if (isStale) MaterialTheme.colorScheme.error
                                        else MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }
                        Text("$value $unit", style = MaterialTheme.typography.titleSmall,
                            color = MaterialTheme.colorScheme.primary)
                    }
                    if (index < selected.lastIndex) Divider(color = Color.White.copy(alpha = 0.07f))
                }
            }
            result?.optString("note")?.takeIf { it.isNotBlank() }?.let {
                Text(it, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
}


@Composable
private fun MarketSessionStrip(raw: String) {
    val root = remember(raw) { try { JSONObject(raw) } catch (_: Exception) { JSONObject() } }
    val result = root.optJSONObject("result") ?: return
    val sessions = result.optJSONObject("market_sessions") ?: return
    val items = listOf(
        Triple("عیار", "gold_fund", "بورس ایران"),
        Triple("سیلور", "silver_fund", "بازار نقره"),
        Triple("BTC / ETH", "crypto", "نوبیتکس · ۲۴ساعته")
    )
    Card(
        Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(18.dp),
        colors = CardDefaults.cardColors(containerColor = Color(0xFF0D1110)),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline.copy(alpha = 0.42f))
    ) {
        Column(Modifier.padding(10.dp), verticalArrangement = Arrangement.spacedBy(7.dp)) {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text("وضعیت ساعت معاملات", style = MaterialTheme.typography.labelLarge)
                Text("آخرین بررسی UTC · " + result.optString("market_sessions_as_of").take(16).replace("T", " "),
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                items.forEach { (label, key, venue) ->
                    val session = sessions.optJSONObject(key) ?: JSONObject()
                    val isOpen = if (session.has("is_open") && !session.isNull("is_open"))
                        session.optBoolean("is_open") else null
                    val reason = session.optString("reason")
                    val sessionName = session.optString("session")
                    val hoursApproximate = session.optBoolean("hours_are_approximate")
                    val tint = when (isOpen) {
                        false -> Color(0xFFFF858D)
                        true -> Color(0xFF70D6AC)
                        null -> Color(0xFFE6C36A)
                    }
                    val stateLabel = when {
                        reason == "24x7" -> "باز · ۲۴ ساعته"
                        reason == "iran_weekend_thu_fri" -> "بسته · تعطیل هفتگی"
                        reason == "holiday_provider" || sessionName == "HOLIDAY" -> "بسته · تعطیل رسمی"
                        sessionName == "PRE_OPEN_WAIT" || sessionName == "PRE_OPEN" -> "بسته · پیش‌گشایش"
                        sessionName == "POST_CLOSE" -> "بسته · پایان معاملات"
                        sessionName == "CLOSED" || sessionName == "CLOSED_WEEKEND" -> "بسته · خارج از ساعت"
                        isOpen == false -> "بسته · خارج از ساعت"
                        isOpen == true -> "باز · در حال معامله"
                        else -> "وضعیت نامشخص"
                    }
                    val hours = session.optJSONObject("intraday_hours_local")
                    fun clock(keyName: String): String {
                        val pair = hours?.optJSONArray(keyName) ?: return ""
                        if (pair.length() < 2) return ""
                        return String.format(java.util.Locale.US, "%02d:%02d", pair.optInt(0), pair.optInt(1))
                    }
                    val open = clock("open")
                    val close = clock("close")
                    val hoursLabel = if (session.optBoolean("hours_are_approximate") && open.isNotBlank() && close.isNotBlank())
                        "ساعت تقریبی تهران $open–$close"
                    else if (reason == "24x7") "شبانه‌روزی"
                    else venue
                    Surface(
                        modifier = Modifier.weight(1f),
                        shape = RoundedCornerShape(13.dp),
                        color = tint.copy(alpha = 0.10f),
                        border = BorderStroke(1.dp, tint.copy(alpha = 0.42f))
                    ) {
                        Column(Modifier.padding(horizontal = 6.dp, vertical = 8.dp),
                            verticalArrangement = Arrangement.spacedBy(3.dp)) {
                            Text(label, style = MaterialTheme.typography.labelMedium,
                                color = MaterialTheme.colorScheme.onSurface, maxLines = 1)
                            Text(stateLabel, style = MaterialTheme.typography.labelSmall,
                                color = tint, maxLines = 2, minLines = 2)
                            Text(hoursLabel, fontSize = 8.sp, lineHeight = 10.sp,
                                color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 2, minLines = 2)
                        }
                    }
                }
            }
            Text(
                "وضعیت از تقویم هر بازار محاسبه می‌شود؛ ساعت صندوق‌های ایران تقریبی و به وقت تهران است.",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        }
    }
}


@Composable
private fun HomePage(
    statusJson: String, analysisJson: String, busy: Boolean, aiConfigured: Boolean,
    marketSourcesJson: String, onOpenBackgroundSettings: () -> Unit,
    onRefreshPrices: () -> Unit,
    refresh: () -> Unit, onAnalyze: () -> Unit, onOpenTools: () -> Unit
) {
    val status = remember(statusJson) { try { JSONObject(statusJson) } catch (_: Exception) { JSONObject() } }
    val summary = status.optJSONObject("summary") ?: JSONObject()
    val analysisRoot = remember(analysisJson) { try { JSONObject(analysisJson) } catch (_: Exception) { JSONObject() } }
    val payload = analysisRoot.optJSONObject("result")
    val assets = payload?.optJSONArray("assets") ?: JSONArray()
    val slots = listOf("عیار" to "عیار", "سیلور" to "سیلور", "بیت‌کوین" to "BTC", "اتریوم" to "ETH")

    MarketSessionStrip(marketSourcesJson)
    if (payload != null) OpportunityBoard(payload)

    Card(
        Modifier.fillMaxWidth(), shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = Color(0xFF121E17)),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline)
    ) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(7.dp)) {
            Text("NOVA  ·  نمای کلی بازار", style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.primary)
            Text("جمع‌بندی چهار دارایی", style = MaterialTheme.typography.titleMedium)
            if (payload == null) {
                Text("هنوز گزارشی برای نمایش وجود ندارد. تحلیل را به‌روز کن تا وضعیت عیار، سیلور، بیت‌کوین و اتریوم کنار هم بررسی شود.",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            } else {
                Text(
                    if (payload.optBoolean("complete_watchlist", false)) "هر چهار دارایی در آخرین بررسی دریافت شدند."
                    else "گزارش آخرین نوبت کامل نیست؛ علت کمبود داده در تب تحلیل مشخص شده است.",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                slots.forEach { (label, symbolKey) ->
                    val asset = (0 until assets.length()).asSequence()
                        .mapNotNull { assets.optJSONObject(it) }
                        .firstOrNull {
                            val symbol = it.optString("symbol").uppercase()
                            when (symbolKey) {
                                "عیار" -> symbol.contains("عیار")
                                "سیلور" -> symbol.contains("سیلور") || symbol.contains("نقره")
                                "BTC" -> symbol.contains("BTC")
                                else -> symbol.contains("ETH")
                            }
                        }
                    val decision = asset?.optJSONObject("final_decision") ?: JSONObject()
                    val gate = asset?.optJSONObject("decision_gate") ?: JSONObject()
                    val signal = asset?.optJSONObject("internal_research_signal") ?: JSONObject()
                    val riskGate = decision.optString("risk_gate", "unknown")
                    val decisionCode = decision.optString("decision_code", "WAIT").uppercase()
                    val approved = gate.optString("status") == "READY" &&
                        riskGate.equals("passed", ignoreCase = true) &&
                        decisionCode in setOf("BUY", "SELL")
                    val researchDirection = signal.optString("recommendation", "WAIT").uppercase()
                    val direction = when {
                        !approved -> "صبر / عدم اقدام"
                        decisionCode == "BUY" -> "خرید"
                        decisionCode == "SELL" -> "فروش"
                        else -> "صبر / عدم اقدام"
                    }
                    val researchLabel = when (researchDirection) {
                        "BUY" -> "گرایش پژوهشی: صعودی"
                        "SELL" -> "گرایش پژوهشی: نزولی"
                        "WAIT" -> "گرایش پژوهشی: خنثی"
                        else -> "گرایش پژوهشی: در دسترس نیست"
                    }
                    val price = asset?.optDouble("price", Double.NaN) ?: Double.NaN
                    val priceUnit = asset?.optString("price_unit", "") ?: ""
                    val priceNumber = if (price.isFinite() && price > 0.0)
                        String.format(java.util.Locale.US, "%,.2f", price) else ""
                    val priceText = when {
                        priceNumber.isBlank() -> ""
                        priceUnit == "ریال" -> "$priceNumber ریال · " +
                            String.format(java.util.Locale.US, "%,.2f", price / 10.0) + " تومان"
                        priceUnit.isNotBlank() -> "$priceNumber $priceUnit"
                        else -> priceNumber
                    }
                    Row(Modifier.fillMaxWidth().padding(vertical = 3.dp),
                        horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                            Text(label, style = MaterialTheme.typography.bodyMedium)
                            if (priceText.isNotBlank()) Text("آخرین قیمت گزارش: $priceText",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        Column(horizontalAlignment = Alignment.End, verticalArrangement = Arrangement.spacedBy(2.dp)) {
                            Text("تصمیم: $direction", style = MaterialTheme.typography.labelLarge,
                                color = when {
                                    approved && decisionCode == "BUY" -> Color(0xFF70D6AC)
                                    approved && decisionCode == "SELL" -> Color(0xFFFF858D)
                                    else -> Color(0xFFE6C36A)
                                })
                            Text(researchLabel, style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                    if (!approved) {
                        Text("کنترل اعتبار معامله: " + humanRiskGate(riskGate),
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    if (label != "اتریوم") Divider(color = MaterialTheme.colorScheme.outline.copy(alpha = 0.35f))
                }
                Text("جهت پژوهشی، نتیجهٔ بررسی شواهد است؛ کنترل اعتبار مدل و ریسک جداگانه نمایش داده می‌شود. NOVA قیمت ورود یا هدفی را که محاسبه نکرده باشد حدس نمی‌زند.",
                    style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Text("برای دلیل، سطح ریسک و جزئیات هر دارایی وارد تب تحلیل شو.",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.primary)
        }
    }

    Button(onClick = onAnalyze, enabled = !busy, modifier = Modifier.fillMaxWidth().height(44.dp),
        shape = RoundedCornerShape(12.dp)) {
        Text(if (analysisJson.isBlank()) "اجرای تحلیل چهار دارایی" else "به‌روزرسانی تحلیل چهار دارایی")
    }
    OutlinedButton(onClick = onOpenBackgroundSettings, modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(12.dp)) { Text("تنظیم اعلان‌ها و فعالیت پس‌زمینه") }
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        MetricCard("ثبت‌های دفتر", status.optString("journal_entries", "۰"), Modifier.weight(1f))
        MetricCard("نتایج ارزیابی‌شده", status.optString("resolved_entries", "۰"), Modifier.weight(1f))
    }
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        MetricCard("مدل‌های تأییدشده", status.optString("champion_manifests", "۰"), Modifier.weight(1f))
        MetricCard("کلید هوش مصنوعی", if (aiConfigured) "تنظیم شده" else "تنظیم نشده", Modifier.weight(1f))
    }
    OutlinedButton(onClick = onOpenTools, modifier = Modifier.fillMaxWidth().height(42.dp),
        shape = RoundedCornerShape(12.dp)) { Text("همهٔ امکانات NOVA") }
    OutlinedButton(onClick = refresh, enabled = !busy, modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(12.dp)) { Text("به‌روزرسانی وضعیت برنامه") }
    Text("NOVA · دادهٔ واقعی در صورت دسترس‌بودن منبع · بدون ثبت سفارش",
        style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    if (summary.optString("note").isNotBlank()) {
        Text(summary.optString("note"), style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

private data class FeatureEntry(
    val page: NovaPage,
    val title: String,
    val description: String,
    val glyph: String
)

@Composable
private fun ToolsPage(onNavigate: (NovaPage) -> Unit) {
    Text("مرکز امکانات NOVA", style = MaterialTheme.typography.headlineSmall)
    Text("همهٔ بخش‌های برنامه از این صفحه در دسترس‌اند؛ هیچ ابزار اصلی در منوی مخفی جا نمانده است.",
        style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
    val features = listOf(
        FeatureEntry(NovaPage.WEB, "جست‌وجوی وب", "پژوهش صفحه‌ها و شواهد بیرونی با Firecrawl", "⌕"),
        FeatureEntry(NovaPage.BACKTEST, "بک‌تست", "آزمون تاریخی، هزینه و گزارش عملکرد", "▥"),
        FeatureEntry(NovaPage.JOURNAL, "دفتر و یادگیری", "تصمیم‌ها، نتیجه‌ها، بازخورد و چرخهٔ یادگیری", "▧"),
        FeatureEntry(NovaPage.MODELS, "مدل‌ها", "وضعیت مدل‌های احتمالی و Champion registry", "⌘"),
        FeatureEntry(NovaPage.PAPER, "پیپر و شبیه‌سازی", "وضعیت محلی و داده‌های فقط‌خواندنی", "◫"),
        FeatureEntry(NovaPage.HEALTH, "اتصال‌ها و تنظیمات", "کلیدهای امن، سلامت منابع و تنظیم پس‌زمینه", "⚙"),
        FeatureEntry(NovaPage.REPORT, "گزارش برنامه", "جست‌وجوها، خبرهای خوانده‌شده، تحلیل‌ها و خطاها", "≡"),
        FeatureEntry(NovaPage.UPDATES, "به‌روزرسانی", "بررسی نسخه و دریافت Release", "↻"),
        FeatureEntry(NovaPage.GUIDE, "راهنما", "روش استفاده، محدودیت‌ها و معنی خروجی‌ها", "ⓘ")
    )
    features.chunked(2).forEach { pair ->
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            pair.forEach { item ->
                FeatureShortcut(
                    title = item.title, description = item.description, glyph = item.glyph,
                    onClick = { onNavigate(item.page) }, modifier = Modifier.weight(1f)
                )
            }
            if (pair.size == 1) Spacer(Modifier.weight(1f))
        }
    }
}

@Composable
private fun FeatureShortcut(
    title: String, description: String, glyph: String,
    onClick: () -> Unit, modifier: Modifier = Modifier
) {
    Card(
        modifier = modifier.clickable(onClick = onClick),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline)
    ) {
        Column(
            Modifier.fillMaxWidth()
                .padding(13.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            Surface(
                shape = RoundedCornerShape(15.dp),
                color = MaterialTheme.colorScheme.primary.copy(alpha = 0.10f),
                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline)
            ) {
                Text(glyph, Modifier.padding(horizontal = 11.dp, vertical = 7.dp),
                    color = MaterialTheme.colorScheme.primary, fontSize = 16.sp)
            }
            Text(title, style = MaterialTheme.typography.titleSmall, color = MaterialTheme.colorScheme.onSurface)
            Text(description, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Text("ورود به بخش  →", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.primary)
        }
    }
}

@Composable
private fun AnalysisPage(
    synthetic: Boolean, setSynthetic: (Boolean) -> Unit,
    useNews: Boolean, setNews: (Boolean) -> Unit,
    useAi: Boolean, setAi: (Boolean) -> Unit,
    useOrderbook: Boolean, setOrderbook: (Boolean) -> Unit,
    record: Boolean, setRecord: (Boolean) -> Unit,
    hasGemini: Boolean, busy: Boolean, result: String, onRun: () -> Unit,
    focusSymbol: String = ""
) {
    var settingsExpanded by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Card(
            Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(20.dp),
            colors = CardDefaults.cardColors(containerColor = Color(0xFF101713)),
            border = BorderStroke(1.dp, Color(0xFFB7E4D7).copy(alpha = 0.20f))
        ) {
            Row(
                Modifier.fillMaxWidth().padding(horizontal = 13.dp, vertical = 11.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(10.dp)
            ) {
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    Text("تحلیل چهار دارایی", style = MaterialTheme.typography.titleMedium)
                    Text(
                        "عیار · سیلور · بیت‌کوین · اتریوم",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
                Button(
                    onClick = onRun,
                    enabled = !busy,
                    modifier = Modifier.widthIn(min = 116.dp).height(42.dp),
                    shape = RoundedCornerShape(14.dp)
                ) {
                    Text(if (result.isBlank()) "تحلیل" else "به‌روزرسانی")
                }
            }
        }

        Surface(
            modifier = Modifier.fillMaxWidth().clickable { settingsExpanded = !settingsExpanded },
            shape = RoundedCornerShape(16.dp),
            color = MaterialTheme.colorScheme.surfaceVariant,
            border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline.copy(alpha = 0.38f))
        ) {
            Row(
                Modifier.fillMaxWidth().padding(horizontal = 13.dp, vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    Text("تنظیمات تحلیل", style = MaterialTheme.typography.labelLarge)
                    Text(
                        "خبر، عمق بازار، نظر دوم AI و ثبت یادگیری",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
                Text(
                    if (settingsExpanded) "بستن  ⌃" else "تنظیمات  ⌄",
                    style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.primary
                )
            }
        }
        if (settingsExpanded) {
            Card(
                Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(16.dp),
                colors = CardDefaults.cardColors(containerColor = Color(0xFF0D1110)),
                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline.copy(alpha = 0.36f))
            ) {
                Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                    ToggleRow("بررسی خبرهای مرتبط", useNews, setNews)
                    ToggleRow("بررسی عمق سفارش نوبیتکس", useOrderbook, setOrderbook)
                    ToggleRow("نظر دوم مستقل هوش مصنوعی", useAi, setAi, enabled = hasGemini)
                    ToggleRow("ثبت تحلیل در دفتر یادگیری", record, setRecord)
                }
            }
        }

        if (result.isNotBlank()) {
            AnalysisResults(result, focusSymbol)
        } else {
            Card(
                Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(18.dp),
                colors = CardDefaults.cardColors(containerColor = Color(0xFF0D1110)),
                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline.copy(alpha = 0.34f))
            ) {
                Column(Modifier.padding(17.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text("هنوز گزارشی تولید نشده", style = MaterialTheme.typography.titleSmall)
                    Text(
                        "تحلیل را اجرا کن تا چهار دارایی جداگانه بررسی شوند. پس از دریافت گزارش، با چهار تب بالای بخش دارایی‌ها بین آن‌ها جابه‌جا می‌شوی.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
            }
        }
    }
}


@Composable
private fun OpportunityBoard(payload: JSONObject) {
    val board = payload.optJSONObject("opportunity_board") ?: return
    val rows = board.optJSONArray("ranked_assets") ?: JSONArray()
    if (rows.length() == 0) return
    Card(
        Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(18.dp),
        colors = CardDefaults.cardColors(containerColor = Color(0xFF101713)),
        border = BorderStroke(1.dp, Color(0xFFB7E4D7).copy(alpha = 0.26f))
    ) {
        Column(Modifier.padding(13.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("فرص قابل‌پیگیری بازار", style = MaterialTheme.typography.titleMedium)
            Text(
                board.optString("message"),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            Text(
                "رتبه بر اساس قدرت شواهد و کیفیت داده است؛ درصد احتمال سود نیست.",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            val candidates = (0 until rows.length()).mapNotNull { index ->
                rows.optJSONObject(index)
            }.filter { it.optBoolean("eligible", false) }
            if (candidates.isNotEmpty()) {
                val best = candidates.first()
                val unit = best.optString("price_unit").ifBlank { "" }
                Text(
                    "اولویت اول · " + best.optString("symbol") + " · " +
                        opportunityStatusLabel(best.optString("status")),
                    style = MaterialTheme.typography.titleSmall,
                    color = MaterialTheme.colorScheme.primary
                )
                Text(best.optString("reason"), style = MaterialTheme.typography.bodySmall)
                Text(
                    "محرک ورود مشروط: " + opportunityNumber(best, "entry_trigger") + " " + unit,
                    style = MaterialTheme.typography.bodyMedium
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MetricCard(
                        "حد ابطال سناریو",
                        opportunityNumber(best, "stop_loss") + " " + unit,
                        Modifier.weight(1f)
                    )
                    MetricCard(
                        "هدف اول",
                        opportunityNumber(best, "target_1") + " " + unit,
                        Modifier.weight(1f)
                    )
                }
                Text(
                    "هدف دوم: " + opportunityNumber(best, "target_2") + " " + unit +
                        " · RSI14: " + opportunityNumber(best, "rsi_14") +
                        " · اولویت: " + opportunityNumber(best, "priority_score") + "/100",
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                Text(
                    best.optString("trigger_rule") + "؛ " + best.optString("risk_rule"),
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                if (!best.optBoolean("trade_approved")) {
                    InfoCard(
                        "این فقط سناریوی قابل‌پیگیری است؛ گیت نهایی خرید هنوز عبور نکرده و NOVA هیچ سفارشی ثبت نمی‌کند."
                    )
                } else {
                    InfoCard(
                        "کنترل پژوهشی عبور کرده است؛ همچنان فقط برای بررسی و پیپر است و سفارش واقعی ثبت نمی‌شود."
                    )
                }
            } else {
                InfoCard("اکنون هیچ ستاپ خریدی تمام شروط روند، مومنتوم، کیفیت و اجماع عوامل را ندارد.")
            }
            Divider(color = MaterialTheme.colorScheme.outline.copy(alpha = 0.35f))
            Text("رتبه‌بندی چهار دارایی", style = MaterialTheme.typography.titleSmall)
            for (index in 0 until rows.length()) {
                val item = rows.optJSONObject(index) ?: continue
                Row(
                    Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.Top,
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    Text(
                        item.optInt("rank", index + 1).toString(),
                        color = MaterialTheme.colorScheme.primary,
                        style = MaterialTheme.typography.labelLarge
                    )
                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        Text(
                            item.optString("symbol") + " · " + opportunityStatusLabel(item.optString("status")),
                            style = MaterialTheme.typography.bodyMedium
                        )
                        Text(
                            item.optString("reason"),
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                    Text(
                        opportunityNumber(item, "priority_score") + "/100",
                        style = MaterialTheme.typography.labelMedium,
                        color = MaterialTheme.colorScheme.onSurface
                    )
                }
                if (index < rows.length() - 1) Divider(color = MaterialTheme.colorScheme.outline.copy(alpha = 0.25f))
            }
        }
    }
}

private fun opportunityStatusLabel(status: String): String = when (status) {
    "APPROVED_RESEARCH" -> "گیت پژوهشی عبور کرد"
    "WATCH_BREAKOUT" -> "قابل‌پیگیری · انتظار شکست"
    "FORMING" -> "در حال شکل‌گیری"
    "WEAK_CONFIRMATION" -> "اجماع عوامل ناکافی"
    "BEARISH" -> "گرایش نزولی · عدم ورود تازه"
    "BLOCKED_DATA" -> "دادهٔ نامعتبر یا کهنه"
    "RISK_BLOCKED" -> "توقف به‌علت ریسک"
    "INSUFFICIENT_HISTORY" -> "تاریخچه ناکافی"
    "DEMO_ONLY" -> "دمو · غیرواقعی"
    else -> "جهت روشن ندارد"
}

private fun opportunityNumber(item: JSONObject, key: String): String {
    if (!item.has(key) || item.isNull(key)) return "—"
    val value = item.optDouble(key, Double.NaN)
    return if (value.isFinite()) {
        String.format(java.util.Locale.US, "%,.2f", value)
    } else {
        "—"
    }
}

@Composable
private fun AnalysisResults(raw: String, focusSymbol: String = "") {
    val root = remember(raw) { try { JSONObject(raw) } catch (_: Exception) { JSONObject() } }
    val payload = root.optJSONObject("result")
    if (payload == null) {
        JsonPanel("نتیجهٔ تحلیل", raw)
        return
    }

    val assets = payload.optJSONArray("assets") ?: JSONArray()
    val summary = payload.optJSONObject("analysis_summary") ?: JSONObject()
    val completed = payload.optInt("asset_count", assets.length())
    val complete = payload.optBoolean("complete_watchlist", completed == 4)
    val diagnostics = payload.optJSONObject("diagnostics") ?: JSONObject()
    val marketErrors = diagnostics.optJSONArray("market_errors") ?: JSONArray()

    val assetTabs: List<Pair<String, (String) -> Boolean>> = listOf(
        "عیار" to { symbol: String -> symbol.contains("عیار", ignoreCase = true) },
        "سیلور" to { symbol: String -> symbol.contains("سیلور", ignoreCase = true) || symbol.contains("نقره", ignoreCase = true) },
        "بیت‌کوین" to { symbol: String -> symbol.contains("BTC", ignoreCase = true) },
        "اتریوم" to { symbol: String -> symbol.contains("ETH", ignoreCase = true) }
    )
    val orderedAssets = (0 until assets.length()).mapNotNull { index -> assets.optJSONObject(index) }
    val initialIndex = remember(raw, focusSymbol) {
        if (focusSymbol.isBlank()) 0
        else assetTabs.indexOfFirst { tab -> tab.second(focusSymbol) }.let { if (it < 0) 0 else it }
    }
    var selectedIndex by remember(raw, focusSymbol) { mutableStateOf(initialIndex) }
    var summaryExpanded by remember(raw) { mutableStateOf(false) }
    val currentTab = assetTabs[selectedIndex.coerceIn(0, assetTabs.lastIndex)]
    val selectedAsset = orderedAssets.firstOrNull { currentTab.second(it.optString("symbol")) }
    val readiness = payload.optJSONObject("data_readiness")
    val readinessMessage = readiness?.optString("message").orEmpty()
    OpportunityBoard(payload)

    fun errorsFor(slot: String): String {
        val matches = (0 until marketErrors.length()).mapNotNull { index ->
            val item = marketErrors.optJSONObject(index) ?: return@mapNotNull null
            val provider = item.optString("provider")
            val rawError = item.optString("error")
            val providerText = provider.uppercase()
            val belongs = when (slot) {
                "عیار" -> provider.contains("عیار")
                "سیلور" -> provider.contains("سیلور") || provider.contains("نقره")
                "بیت‌کوین" -> providerText.contains("BTC") || providerText.contains("BITCOIN")
                else -> providerText.contains("ETH") || providerText.contains("ETHEREUM")
            }
            if (belongs) provider + ": " + readableDiagnosticError(rawError) else null
        }
        return matches.joinToString(" · ").ifBlank {
            "منبع این دارایی دادهٔ قابل‌استفاده برنگرداند؛ جزئیات در وضعیت منابع بررسی شود."
        }
    }

    Card(
        Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(18.dp),
        colors = CardDefaults.cardColors(containerColor = Color(0xFF101512)),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.primary.copy(alpha = 0.18f))
    ) {
        Column(Modifier.padding(horizontal = 13.dp, vertical = 10.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(
                Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    Text("گزارش NOVA", style = MaterialTheme.typography.titleSmall)
                    Text(
                        "$completed از ۴ دارایی · " + if (complete) "دادهٔ اصلی کامل" else "گزارش ناقص",
                        style = MaterialTheme.typography.labelSmall,
                        color = if (complete) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.error
                    )
                }
                TextButton(onClick = { summaryExpanded = !summaryExpanded }) {
                    Text(if (summaryExpanded) "خلاصه کمتر" else "خلاصه کامل")
                }
            }
            if (summaryExpanded) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MetricCard("کیفیت میانگین داده", percentText(summary.opt("average_data_quality_pct")), Modifier.weight(1f))
                    MetricCard("مدل احتمال تأییدشده", summary.optString("calibrated_probability_models", "۰"), Modifier.weight(1f))
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MetricCard("عامل‌های دارای داده", summary.optString("factors_active", "۰"), Modifier.weight(1f))
                    MetricCard("گیت‌های عبورکرده", summary.optString("decisions_passed_risk_gates", "۰"), Modifier.weight(1f))
                }
                Text(
                    "پوشش خبر و وب · خبر: " + summary.optInt("assets_with_news_evidence", 0) +
                        "/۴ · وب: " + summary.optInt("assets_with_web_evidence", 0) +
                        "/۴ · نتایج وب استفاده‌شده: " + summary.optInt("web_results_used", 0),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.primary
                )
                Text(
                    "جست‌وجوی وب موفق: " + summary.optInt("web_searches_succeeded", 0) +
                        " از " + summary.optInt("web_searches_attempted", 0) +
                        " · جست‌وجوی وب به کلید Firecrawl نیاز دارد؛ خبرخوان RSS مستقل است.",
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                if (summary.optInt("calibrated_probability_models", 0) == 0) {
                    Text(
                        "هنوز مدل احتمالاتی با آزمون مستقل و کالیبراسیون قابل‌قبول تأیید نشده است؛ قیمت و شواهد مستقل همچنان جداگانه تحلیل می‌شوند.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
                Text(
                    "زمان تولید: " + payload.optString("generated_at", "نامشخص"),
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                val prefetchSeconds = diagnostics.optDouble("market_prefetch_seconds", Double.NaN)
                val elapsedSeconds = diagnostics.optDouble("analysis_elapsed_seconds", Double.NaN)
                if (prefetchSeconds.isFinite() && elapsedSeconds.isFinite()) {
                    Text(
                        "دریافت موازی بازار: " +
                            String.format(java.util.Locale.US, "%.1f ثانیه", prefetchSeconds) +
                            " · کل زمان تحلیل: " +
                            String.format(java.util.Locale.US, "%.1f ثانیه", elapsedSeconds),
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
            }
        }
    }

    Row(
        Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.spacedBy(6.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        assetTabs.forEachIndexed { index, tab ->
            val asset = orderedAssets.firstOrNull { tab.second(it.optString("symbol")) }
            val selected = selectedIndex == index
            val decision = asset?.optJSONObject("final_decision") ?: JSONObject()
            val code = decision.optString("decision_code", "WAIT").uppercase()
            val subtitle = if (asset == null) "بدون داده" else when (code) {
                "BUY" -> "خرید"
                "SELL" -> "فروش"
                else -> "صبر"
            }
            val decisionTint = when {
                asset == null -> MaterialTheme.colorScheme.error
                code == "BUY" -> Color(0xFF70D6AC)
                code == "SELL" -> Color(0xFFFF858D)
                else -> Color(0xFFE6C36A)
            }
            Surface(
                modifier = Modifier.weight(1f).clickable { selectedIndex = index },
                shape = RoundedCornerShape(14.dp),
                color = decisionTint.copy(alpha = if (selected) 0.20f else 0.08f),
                border = BorderStroke(1.dp, decisionTint.copy(alpha = if (selected) 0.82f else 0.42f))
            ) {
                Column(
                    Modifier.fillMaxWidth().padding(horizontal = 3.dp, vertical = 8.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(2.dp)
                ) {
                    Text(
                        tab.first,
                        style = MaterialTheme.typography.labelMedium,
                        color = if (selected) decisionTint else MaterialTheme.colorScheme.onSurface
                    )
                    Text(
                        subtitle,
                        fontSize = 9.sp,
                        maxLines = 1,
                        color = decisionTint
                    )
                }
            }
        }
    }
    Text(
        "صفحهٔ ${selectedIndex + 1} از ۴ · ${currentTab.first}",
        style = MaterialTheme.typography.labelSmall,
        color = MaterialTheme.colorScheme.onSurfaceVariant
    )

    if (payload.optBoolean("is_synthetic")) {
        InfoCard(payload.optString("note", "این گزارش با دادهٔ مصنوعی تولید شده و فقط برای آزمایش رابط است."))
    } else if (!complete) {
        val missingAssets = payload.optJSONArray("missing_assets") ?: JSONArray()
        val fallbackMessage = "تحلیل چهار دارایی کامل نیست؛ دارایی‌های ناموجود: " +
            (0 until missingAssets.length()).joinToString("، ") { missingAssets.optString(it) }
        InfoCard(readinessMessage.ifBlank { fallbackMessage })
    } else if (!payload.optBoolean("decision_evidence_ready")) {
        InfoCard("هر چهار دارایی دریافت شده‌اند؛ اما شواهد لازم برای تصمیم نهایی کامل نیست. دلیل دقیق در کارت همین دارایی نمایش داده می‌شود.")
    }
    val fullNote = payload.optString("note").trim()
    val supplementalNote = if (readinessMessage.isNotBlank()) fullNote.removePrefix(readinessMessage).trim(' ', '؛', '.') else fullNote
    if (summaryExpanded && supplementalNote.isNotBlank()) {
        Text(supplementalNote, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }

    if (selectedAsset != null) {
        AssetResearchCard(selectedAsset)
    } else {
        MissingAssetCard(currentTab.first, errorsFor(currentTab.first))
    }

    DiagnosticsSummaryPanel(diagnostics, complete, readiness)
    if (payload.optBoolean("recorded")) {
        Text(
            "تحلیل‌های مجاز در دفتر تصمیم ذخیره شدند.",
            style = MaterialTheme.typography.labelSmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )
    }
}

@Composable
private fun MissingAssetCard(assetName: String, reason: String) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(18.dp),
        colors = CardDefaults.cardColors(containerColor = Color(0xFF121E17)),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.error.copy(alpha = 0.55f))
    ) {
        Column(
            Modifier.fillMaxWidth().padding(15.dp),
            verticalArrangement = Arrangement.spacedBy(7.dp)
        ) {
            Row(
                Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(assetName, style = MaterialTheme.typography.titleMedium,
                    color = MaterialTheme.colorScheme.onSurface)
                Surface(
                    shape = RoundedCornerShape(30.dp),
                    color = MaterialTheme.colorScheme.errorContainer
                ) {
                    Text(
                        "داده دریافت نشد",
                        Modifier.padding(horizontal = 9.dp, vertical = 5.dp),
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onErrorContainer
                    )
                }
            }
            Text(
                "برای این دارایی قیمت، تحلیل یا سیگنال ساخته نشده است؛ جای خالی با عدد یا سیگنال حدسی پر نمی‌شود.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            Text(
                reason,
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.error
            )
        }
    }
}

private fun humanModelHealth(raw: String): String {
    return when (raw.substringAfterLast(':').lowercase()) {
        "ok" -> "مدل آموزش‌دیده و ارزیابی‌شده"
        "not_fitted" -> "مسیر یادگیری تدریجی؛ هنوز دادهٔ مستقل کافی برای احتمال کالیبره جمع نشده است"
        "uncalibrated" -> "مدل هنوز با نمونه‌های مستقل کالیبره نشده است"
        "insufficient_oos" -> "نمونهٔ مستقل خارج از آموزش برای ارزیابی این افق کافی نیست"
        "profit_insufficient_oos" -> "مدل سودآوری نمونهٔ مستقل کافی برای ارزیابی ندارد"
        "profit_uncalibrated" -> "مدل برآورد سودآوری هنوز کالیبره نشده است"
        "profit_poor_calibration" -> "خطای کالیبراسیون مدل سودآوری بیش از حد مجاز است"
        "probability_missing_or_invalid" -> "خروجی احتمال خالی یا خارج از بازهٔ معتبر است"
        "weak_selection_auc" -> "قدرت تفکیک مدل در ارزیابی مستقل کافی نیست"
        "no_selection_brier_skill" -> "مدل در معیار خطای احتمال از خط مبنا بهتر نیست"
        "poor_selection_calibration" -> "خطای کالیبراسیون مدل بیشتر از حد مجاز است"
        "no_valid_champion" -> "نسخهٔ منتخب و معتبر مدل وجود ندارد"
        "drift_high" -> "رفتار فعلی بازار با دادهٔ آموزش فاصلهٔ زیادی دارد"
        "drift_unknown" -> "تغییر رفتار بازار قابل ارزیابی نیست"
        "unavailable" -> "مدل احتمال در دسترس نیست"
        else -> "نیازمند بررسی: " + raw.take(90)
    }
}

private fun humanRiskGate(raw: String): String {
    val value = raw.lowercase()
    return when {
        "blocked:model:" in value -> humanModelHealth(value.substringAfter("blocked:model:"))
        "blocked:evidence_gate" in value -> "کنترل کامل بودن گزارش چهار دارایی عبور نکرده است؛ نتیجهٔ این نوبت صبر است."
        "blocked:data_quality" in value -> "کیفیت یا تازگی دادهٔ این دارایی به حد لازم نرسیده است."
        "blocked:directional_evidence_insufficient" in value -> "مدل در مسیر یادگیری است؛ تعداد یا هم‌جهتی عامل‌های معتبر برای پیشنهاد جهت‌دار کافی نیست."
        "blocked:market:" in value -> "وضعیت بازار یا زمان مجاز معامله تأیید نشده است."
        "blocked:extreme_volatility" in value -> "نوسان نسبت به خط پایهٔ اخیر غیرعادی است؛ فعلاً ورود نکن."
        "blocked:event_risk_unavailable" in value -> "ارزیابی ریسک خبرها و رویدادها در دسترس نیست؛ ورود متوقف است."
        "blocked:event_risk" in value -> "ریسک رویداد یا خبر مهم بالاست."
        "blocked:disagreement" in value -> "منابع مستقل جهت یکسانی ندارند."
        "blocked:low_profit_probability" in value -> "برآورد سودآوری مدل به حداقل تعیین‌شده نرسیده است."
        "blocked:negative_net_edge" in value -> "بازده خالص برآوردی پس از هزینه‌ها از حد اقتصادی پایین‌تر است."
        "blocked:meta_quality" in value -> "کیفیت مجموعهٔ شواهد برای پیشنهاد جهت‌دار کافی نیست."
        "blocked:weak_edge" in value -> "قدرت جهت بازار برای خرید یا فروش کافی نیست."
        value == "passed" -> "کنترل‌های مدل و ریسک عبور کرده‌اند."
        value == "no_trade" -> "شرایط این دارایی برای اقدام مناسب نیست."
        else -> raw.ifBlank { "علت توقف در این نوبت مشخص نشده است." }
    }
}

private fun humanAgreement(raw: String): String {
    return when (raw.lowercase()) {
        "agree" -> "شواهد مستقلِ در دسترس هم‌جهت‌اند"
        "partial" -> "فقط بخشی از شواهد هم‌جهت است؛ اجماع کامل نداریم"
        "disagree" -> "جهت منابع مستقل با یکدیگر تعارض دارد"
        "unavailable" -> "منابع کافی برای محاسبهٔ اجماع در دسترس نیست"
        else -> "اجماع در این نوبت ارزیابی نشده است"
    }
}

private fun humanVolatility(raw: String): String {
    return when (raw.lowercase()) {
        "normal" -> "عادی نسبت به خط پایهٔ نوسان اخیر"
        "elevated" -> "بالاتر از معمول؛ اطمینان تحلیل کاهش یافته"
        "extreme" -> "بسیار شدید؛ ورود جدید متوقف است"
        "low" -> "پایین‌تر از معمول"
        else -> "قابل ارزیابی نیست"
    }
}

private fun readableDiagnosticError(raw: String): String {
    val value = raw.lowercase()
    return when {
        "403" in value || "forbidden" in value -> "دسترسی درخواست از سمت سرویس‌دهنده رد شد (HTTP 403)."
        "429" in value || "too many requests" in value || "rate limit" in value -> "محدودیت تعداد درخواست‌های سرویس‌دهنده فعال شده است (HTTP 429)."
        "timeout" in value || "timed out" in value -> "سرویس در مهلت تعیین‌شده پاسخ نداد؛ اتصال یا زمان پاسخ را بررسی کن."
        "connectionerror" in value || "name resolution" in value || "name or service not known" in value -> "اتصال به سرویس برقرار نشد؛ اینترنت یا دسترسی شبکه را بررسی کن."
        "sslerror" in value || "certificate verify failed" in value -> "اعتبارسنجی اتصال امن سرویس ناموفق بود."
        "four_asset_reports_incomplete" in value || "required_assets_missing" in value ->
            "گزارش یک یا چند دارایی اصلی کامل نیست؛ برای همهٔ نمادها فعلاً صبر ثبت می‌شود."
        "not_fitted" in value || "no champion model" in value ->
            "مدل احتمالاتی هنوز در مسیر یادگیری و ثبت نسخهٔ منتخب است؛ فعلاً درصد احتمال معتبر منتشر نمی‌شود."
        "uncalibrated" in value ->
            "مدل آموزش‌دیده است، اما ارزیابی کالیبراسیون مستقل را نگذرانده است."
        "insufficient_oos" in value ->
            "نمونهٔ خارج از آموزش برای اعتبارسنجی مدل کافی نیست."
        "empty" in value || "no candles" in value || "no data" in value -> "سرویس داده‌ای برای این نماد یا بازه برنگرداند."
        else -> raw.take(280).ifBlank { "علت فنی از سوی سرویس گزارش نشده است." }
    }
}

@Composable
private fun DiagnosticList(title: String, items: JSONArray, fallback: Boolean = false) {
    if (items.length() == 0) return
    Column(verticalArrangement = Arrangement.spacedBy(5.dp)) {
        Text(title, style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary)
        for (index in 0 until minOf(items.length(), 6)) {
            val item = items.optJSONObject(index) ?: continue
            val provider = item.optString(
                "provider",
                item.optString("asset", item.optString("primary_provider", "منبع داده"))
            )
            val raw = item.optString(
                "message",
                item.optString("error", item.optString("fallback_reason", item.optString("reason", "")))
            )
            val message = if (fallback && raw.isBlank()) {
                "از منبع جایگزین استفاده شد."
            } else readableDiagnosticError(raw)
            Column(
                Modifier.fillMaxWidth()
                    .background(MaterialTheme.colorScheme.surface.copy(alpha = 0.45f), RoundedCornerShape(10.dp))
                    .padding(9.dp),
                verticalArrangement = Arrangement.spacedBy(3.dp)
            ) {
                Text(provider, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurface)
                Text(message, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
        if (items.length() > 6) {
            Text("${items.length() - 6} مورد دیگر", style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

@Composable
private fun DiagnosticsSummaryPanel(
    diagnostics: JSONObject,
    complete: Boolean,
    readiness: JSONObject?
) {
    val marketErrors = diagnostics.optJSONArray("market_errors") ?: JSONArray()
    val macroErrors = diagnostics.optJSONArray("macro_errors") ?: JSONArray()
    val aiErrors = diagnostics.optJSONArray("ai_errors") ?: JSONArray()
    val fallbacks = diagnostics.optJSONArray("provider_fallbacks") ?: JSONArray()
    val hasDetails = marketErrors.length() + macroErrors.length() + aiErrors.length() + fallbacks.length() > 0
    val missing = readiness?.optJSONArray("missing_assets") ?: JSONArray()
    if (complete && !hasDetails) return

    var expanded by remember(diagnostics.toString(), complete) { mutableStateOf(false) }
    val blocking = !complete
    val title = if (blocking) "دریافت دادهٔ اصلی ناقص است" else "وضعیت منابع جانبی"
    val subtitle = if (blocking) {
        val count = readiness?.optInt("received_assets", 0) ?: 0
        val missingText = (0 until missing.length()).joinToString("، ") { missing.optString(it) }
        "${count} از ۴ دارایی اصلی دریافت شده‌اند؛ موارد ناموجود: ${missingText.ifBlank { "نامشخص" }}"
    } else {
        "تحلیل چهار دارایی انجام شده است؛ خطاهای زیر فقط مربوط به تلاش‌های جانبی یا منابع جایگزین هستند."
    }

    Card(
        Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline.copy(alpha = 0.7f))
    ) {
        Column(Modifier.padding(13.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(
                Modifier.fillMaxWidth().clickable { expanded = !expanded },
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    Text(title, style = MaterialTheme.typography.titleSmall,
                        color = if (blocking) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurface)
                    Text(subtitle, style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                Text(if (expanded) "بستن" else "جزئیات", color = MaterialTheme.colorScheme.primary,
                    style = MaterialTheme.typography.labelLarge)
            }
            if (expanded) {
                if (marketErrors.length() > 0) {
                    DiagnosticList(
                        if (blocking) "خطاهای دریافت دارایی‌های اصلی" else "خطاهای اولیه‌ای که بازیابی شده‌اند",
                        marketErrors
                    )
                }
                if (macroErrors.length() > 0) DiagnosticList("منابع جانبی بازار و ارز (غیرمسدودکننده)", macroErrors)
                if (aiErrors.length() > 0) DiagnosticList("نظر دوم هوش مصنوعی (اختیاری)", aiErrors)
                if (fallbacks.length() > 0) DiagnosticList("منابع جایگزین استفاده‌شده", fallbacks, fallback = true)
                if (!hasDetails) {
                    Text("جزئیات خطای provider ثبت نشده است؛ اتصال شبکه و دسترسی به منابع اصلی را بررسی کن.",
                        style = MaterialTheme.typography.bodySmall)
                }
            }
        }
    }
}

@Composable
private fun ResearchStanceCard(signal: JSONObject, showDetails: Boolean = true) {
    val stance = signal.optString("recommendation", "WAIT")
    val directionLabel = when (stance) {
        "BUY" -> "گرایش صعودی"
        "SELL" -> "گرایش نزولی"
        else -> "خنثی / شواهد ناکافی"
    }
    val tint = when (stance) {
        "BUY" -> Color(0xFF5FE0B4)
        "SELL" -> Color(0xFFFF858D)
        else -> Color(0xFFE4C47B)
    }
    fun scoreText(key: String): String {
        val raw = signal.opt(key)
        if (raw == null || raw == JSONObject.NULL) return "—"
        return String.format(java.util.Locale.US, "%+.0f%%", signal.optDouble(key) * 100.0)
    }
    val limitations = signal.optJSONArray("limitations") ?: JSONArray()
    Card(
        Modifier.fillMaxWidth(), shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = tint.copy(alpha = 0.07f)),
        border = BorderStroke(1.dp, tint.copy(alpha = 0.28f))
    ) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(7.dp)) {
            Text("جهت پژوهشی پیش از کنترل ریسک · غیر اجرایی", style = MaterialTheme.typography.labelLarge, color = tint)
            Text(directionLabel, style = MaterialTheme.typography.titleMedium, color = tint)
            Text(
                signal.optString("label", "شواهد کافی برای جهت‌گیری وجود ندارد") +
                    " · این گرایش به‌تنهایی پیشنهاد معامله نیست و ممکن است در تصمیم نهایی رد شود.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                MetricCard("قدرت شواهد", String.format(java.util.Locale.US, "%.0f%%", signal.optDouble("evidence_strength_pct")), Modifier.weight(1f))
                MetricCard("پوشش شواهد", String.format(java.util.Locale.US, "%.0f%%", signal.optDouble("evidence_coverage") * 100.0), Modifier.weight(1f))
            }
            if (showDetails) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MetricCard("نمودار", scoreText("chart_score"), Modifier.weight(1f))
                    MetricCard("خبر", scoreText("news_score"), Modifier.weight(1f))
                    MetricCard("وب", scoreText("web_score"), Modifier.weight(1f))
                }
                Text("قدرت شواهد است، نه احتمال موفقیت یا تضمین سود.",
                    style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                if (limitations.length() > 0) {
                    val notes = (0 until limitations.length()).joinToString(" · ") { limitations.optString(it) }
                    Text("محدودیت‌ها: $notes", style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
    }
}


@Composable
private fun AssetResearchCard(asset: JSONObject) {
    val symbol = asset.optString("symbol", "دارایی")
    val factors = asset.optJSONArray("factors") ?: JSONArray()
    val history = asset.optJSONArray("history") ?: JSONArray()
    val decision = asset.optJSONObject("final_decision") ?: JSONObject()
    val gate = asset.optJSONObject("decision_gate") ?: JSONObject()
    val model = asset.optJSONObject("probability_model") ?: JSONObject()
    val risk = asset.optJSONObject("risk_context") ?: JSONObject()
    val event = asset.optJSONObject("event_risk") ?: JSONObject()
    val ai = asset.optJSONObject("ai_second_opinion") ?: JSONObject()
    val research = asset.optJSONObject("internal_research_signal") ?: JSONObject()
    val priceQuote = asset.optJSONObject("price_quote") ?: JSONObject()
    val quotes = asset.optJSONObject("quotes") ?: JSONObject()
    val currencyContext = asset.optJSONObject("currency_context") ?: JSONObject()
    val usdtHistoryPrice = quotes.optDouble("USDT", Double.NaN)
    val usdtHistoryPriceText = if (usdtHistoryPrice.isFinite()) {
        String.format(java.util.Locale.US, "%,.2f USDT", usdtHistoryPrice)
    } else {
        "در دسترس نیست"
    }
    val hasCryptoQuote = symbol.contains("BTC", ignoreCase = true) || symbol.contains("ETH", ignoreCase = true)
    val displayedPrice = asset.optDouble("price", Double.NaN)
    val displayedUnit = asset.optString("price_unit", "")
    val priceText = if (displayedUnit == "ریال" && displayedPrice.isFinite()) {
        String.format(java.util.Locale.US, "%,.0f ریال · %,.0f تومان", displayedPrice, displayedPrice / 10.0)
    } else {
        asset.optString("price", "—") + " " + displayedUnit
    }
    val calibratedProbability = if (model.optBoolean("probability_eligible")) {
        percentText(asset.opt("probability_up"))
    } else {
        "احتمال معتبر برای تصمیم‌گیری در دسترس نیست"
    }
    var detailsExpanded by remember(symbol, asset.optString("as_of")) { mutableStateOf(false) }

    Card(
        Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(20.dp),
        colors = CardDefaults.cardColors(containerColor = Color(0xFF15181D)),
        border = BorderStroke(1.dp, Brush.linearGradient(listOf(
            Color.White.copy(alpha = 0.26f),
            Color(0xFF425448),
            Color.White.copy(alpha = 0.06f)
        )))
    ) {
        Column(Modifier.padding(13.dp), verticalArrangement = Arrangement.spacedBy(9.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween) {
                Column(Modifier.weight(1f)) {
                    Text(symbol, style = MaterialTheme.typography.titleLarge)
                    Text(
                        "آخرین کندل: " + asset.optString("as_of", "نامشخص"),
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
                val decisionCode = decision.optString("decision_code", "WAIT").uppercase()
                val approved = gate.optString("status") == "READY" &&
                    decision.optString("risk_gate").equals("passed", ignoreCase = true) &&
                    decisionCode in setOf("BUY", "SELL")
                val decisionText = when {
                    !approved -> "تصمیم نهایی: صبر"
                    decisionCode == "BUY" -> "تصمیم نهایی: خرید"
                    else -> "تصمیم نهایی: فروش"
                }
                Surface(
                    shape = RoundedCornerShape(50),
                    color = when {
                        approved && decisionCode == "BUY" -> Color(0xFF70D6AC).copy(alpha = 0.16f)
                        approved && decisionCode == "SELL" -> Color(0xFFFF858D).copy(alpha = 0.16f)
                        else -> Color(0xFFE6C36A).copy(alpha = 0.14f)
                    }
                ) {
                    Text(
                        decisionText,
                        Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                        style = MaterialTheme.typography.labelSmall,
                        color = when {
                            approved && decisionCode == "BUY" -> Color(0xFF70D6AC)
                            approved && decisionCode == "SELL" -> Color(0xFFFF858D)
                            else -> Color(0xFFE6C36A)
                        }
                    )
                }
            }

            if (hasCryptoQuote) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MetricCard("قیمت محلی · تومان", priceText, Modifier.weight(1f))
                    MetricCard("آخرین کندل · USDT", usdtHistoryPriceText, Modifier.weight(1f))
                }
                MetricCard("امتیاز جهت بازار", asset.optString("score", "—"), Modifier.fillMaxWidth())
                Text("این عدد جهت و شدت ترکیبی عوامل را نشان می‌دهد؛ احتمال موفقیت یا درصد سود نیست. مثبت یعنی گرایش صعودی، منفی یعنی گرایش نزولی و نزدیک صفر یعنی خنثی.", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            } else {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MetricCard("آخرین قیمت", priceText, Modifier.weight(1f))
                    MetricCard("امتیاز جهت بازار", asset.optString("score", "—"), Modifier.weight(1f))
                }
            }
            Text(
                "منبع قیمت: " + asset.optString("price_provider", "تاریخچهٔ کندل") +
                    " · " + if (asset.optBoolean("price_is_live")) "آخرین معامله با زمان تأییدشده" else "زمان معامله زنده/تأییدشده نیست",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )

            // Keep the risk-gated decision as the primary card; show research and AI independently.
            DecisionReportCard(decision, gate)
            if (ai.length() > 0) {
                AISecondOpinionCard(ai)
            }
            if (research.length() > 0) {
                ResearchStanceCard(research, showDetails = detailsExpanded)
                Text(
                    if (hasCryptoQuote)
                        "گرایش از کندل USDT و شواهد این دارایی محاسبه شده؛ قیمت محلی تومان فقط مظنه است. این گرایش پژوهشی به‌تنهایی مجوز اقدام نیست."
                    else
                        "این گرایش، جمع‌بندی پژوهشی شواهد است؛ مجوز اقدام را کنترل مستقل مدل و ریسک تعیین می‌کند.",
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
            } else {
                InfoCard("جهت پژوهشی در این نوبت ساخته نشد؛ وضعیت کیفیت داده و منابع را بررسی کن.")
            }

            TextButton(
                onClick = { detailsExpanded = !detailsExpanded },
                modifier = Modifier.fillMaxWidth()
            ) {
                Text(if (detailsExpanded) "بستن جزئیات تخصصی  ↑" else "جزئیات داده، مدل و ریسک  ↓")
            }

            if (detailsExpanded) {
                Divider(color = MaterialTheme.colorScheme.outline.copy(alpha = 0.45f))
                Text(
                    "واحد قیمت: " + displayedUnit +
                        if (displayedUnit == "ریال") " · تبدیل نمایشی: تقسیم بر ۱۰ برای تومان" else "",
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                Text(
                    "زمان آخرین معامله: " + priceQuote.optString("last_trade_at", "ثبت/تأیید نشده"),
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                Text(
                    "زمان دریافت پاسخ: " + priceQuote.optString("fetched_at", "نامشخص") +
                        " · وضعیت زمان صرافی: " + priceQuote.optString("timestamp_status", "نامشخص"),
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                if (priceQuote.optString("fallback_reason").isNotBlank()) {
                    Text(
                        "علت استفاده از منبع جایگزین/عدم تأیید زمان: " + priceQuote.optString("fallback_reason"),
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.error
                    )
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MetricCard("کیفیت داده", percentText(asset.opt("data_quality")), Modifier.weight(1f))
                    MetricCard("P(up) کالیبره", calibratedProbability, Modifier.weight(1f))
                }
                Text(
                    "جمع‌بندی عوامل: " + asset.optString("factor_recommendation", "نامشخص"),
                    style = MaterialTheme.typography.bodyMedium
                )
                if (currencyContext.length() > 0) {
                    JsonPanel("نرخ ارز مرجع · فقط برای ارزش‌گذاری، نه رأی جهت‌دار", currencyContext.toString())
                }
                if (risk.length() > 0) {
                    val riskStatus = risk.optString("risk_status", "unknown")
                    InfoCard(
                        "زمینهٔ نوسان: " + riskStatus +
                            " · نسبت نوسان " + risk.optString("volatility_ratio", "نامشخص") + "x" +
                            " · افت از سقف اخیر " + risk.optString("drawdown_60_pct", "نامشخص") + "%"
                    )
                }
                if (history.length() >= 2) {
                    Text("تاریخچهٔ قیمت · " + history.length() + " نقطه", style = MaterialTheme.typography.titleSmall)
                    HistoryChart(history)
                }

                HorizonModelsPanel(model)
                if (factors.length() > 0) {
                    Divider(color = MaterialTheme.colorScheme.outline.copy(alpha = 0.4f))
                    Text("تجزیهٔ عوامل و سهم هرکدام", style = MaterialTheme.typography.titleMedium)
                    val unavailableCount = (0 until factors.length()).count { index ->
                        val factor = factors.optJSONObject(index) ?: JSONObject()
                        isUnavailableFactor(factor)
                    }
                    if (unavailableCount > 0) {
                        InfoCard(
                            "$unavailableCount عامل فرعی از " + factors.length() + " عامل به‌دلیل کمبود تاریخچه یا نبود ورودی قابل محاسبه نبود. این عوامل با وزن صفر از امتیاز حذف شده‌اند؛ این وضعیت به‌تنهایی به معنی نبود داده برای کل دارایی نیست."
                        )
                    }
                    for (i in 0 until factors.length()) {
                        val factor = factors.optJSONObject(i) ?: continue
                        FactorDetailCard(factor)
                    }
                }
                if (event.length() > 0) {
                    Divider(color = MaterialTheme.colorScheme.outline.copy(alpha = 0.4f))
                    JsonPanel("ریسک رویداد و خبر", event.toString())
                }
                SourceQualitySummary(asset)
                val evidenceComponents = research.optJSONArray("evidence_components") ?: JSONArray()
                if (evidenceComponents.length() > 0) {
                    Divider(color = MaterialTheme.colorScheme.outline.copy(alpha = 0.4f))
                    Text("مبنای دقیق پیشنهاد موتور داخلی", style = MaterialTheme.typography.titleSmall)
                    Text(
                        "روش: " + research.optString("method", "نامشخص") +
                            " · پوشش لازم برای BUY/SELL: " +
                            String.format(java.util.Locale.US, "%.0f%%", research.optDouble("minimum_directional_coverage") * 100.0),
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    for (i in 0 until evidenceComponents.length()) {
                        val component = evidenceComponents.optJSONObject(i) ?: continue
                        Text(
                            component.optString("name", "عامل") + " · امتیاز " +
                                String.format(java.util.Locale.US, "%+.0f%%", component.optDouble("score") * 100.0) +
                                " · وزن مؤثر " + String.format(java.util.Locale.US, "%.2f", component.optDouble("effective_weight")) +
                                if (component.optBoolean("included_in_score", true)) " · لحاظ‌شده" else " · حذف از امتیاز به‌علت کیفیت پایین",
                            style = MaterialTheme.typography.bodySmall
                        )
                        Text(
                            "منبع: " + component.optString("provider", "نامشخص") +
                                if (component.optString("source").isNotBlank()) " · " + component.optString("source") else "",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                        if (component.optString("detail").isNotBlank()) {
                            Text(component.optString("detail"), style = MaterialTheme.typography.labelSmall)
                        }
                    }
                }
                val webEvidence = research.optJSONArray("web_evidence") ?: JSONArray()
                if (webEvidence.length() > 0) {
                    Text("منابع وب اختصاصی این دارایی", style = MaterialTheme.typography.titleSmall)
                    for (i in 0 until webEvidence.length()) {
                        val item = webEvidence.optJSONObject(i) ?: continue
                        Text(item.optString("title", "نتیجه وب"), style = MaterialTheme.typography.bodySmall)
                        Text(
                            item.optString("source", "وب") + " · " + item.optString("published_at", "") +
                                " · احساس متن " + String.format(java.util.Locale.US, "%+.0f%%", item.optDouble("sentiment") * 100.0),
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                        if (item.optString("url").isNotBlank()) {
                            Text(item.optString("url"), style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.primary)
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun AISecondOpinionCard(ai: JSONObject) {
    val status = ai.optString("status", "")
    val provider = ai.optString("provider_label").ifBlank { ai.optString("provider") }
    val model = ai.optString("model", "")
    val error = ai.optString("error").ifBlank {
        val errors = ai.optJSONArray("errors")
        if (errors != null && errors.length() > 0) errors.optJSONObject(0)?.optString("error").orEmpty() else ""
    }
    val attempts = ai.optJSONArray("attempts") ?: JSONArray()
    var attemptsExpanded by remember(ai.toString()) { mutableStateOf(false) }
    val stateColor = when (status) {
        "success" -> Color(0xFF70D6AC)
        "unavailable", "failed" -> Color(0xFFE6C36A)
        else -> MaterialTheme.colorScheme.onSurfaceVariant
    }
    Card(
        Modifier.fillMaxWidth(), shape = RoundedCornerShape(14.dp),
        colors = CardDefaults.cardColors(containerColor = Color(0xFF111512)),
        border = BorderStroke(1.dp, stateColor.copy(alpha = 0.35f))
    ) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(7.dp)) {
            Text("نظر دوم مستقل هوش مصنوعی", style = MaterialTheme.typography.titleSmall)
            Text(
                when (status) {
                    "success" -> "پاسخ مستقل دریافت شد"
                    "unavailable" -> "سرویس‌های بیرونی فعلاً پاسخ معتبر نمی‌دهند"
                    "failed" -> "دریافت نظر دوم در این نوبت ناموفق بود"
                    else -> "نظر دوم برای این نوبت اجرا نشده است"
                },
                style = MaterialTheme.typography.bodyMedium, color = stateColor
            )
            if (status == "success") {
                if (provider.isNotBlank()) Text("ارائه‌دهنده: " + safeAiProvider(provider), style = MaterialTheme.typography.labelSmall)
                if (model.isNotBlank()) Text("مدل: $model", style = MaterialTheme.typography.labelSmall)
                Text(
                    "نظر: " + ai.optString("recommendation", "HOLD") +
                        " · افق: " + ai.optString("horizon", "نامشخص") +
                        " · اطمینان تحلیلگر: " + ai.optInt("confidence_pct", 0) + "%",
                    style = MaterialTheme.typography.bodySmall
                )
                if (ai.optString("summary").isNotBlank()) Text(ai.optString("summary"), style = MaterialTheme.typography.bodySmall)
                Text("اطمینان تحلیلگر احتمال سود یا نرخ موفقیت کالیبره‌شده نیست.",
                    style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            } else if (status in setOf("failed", "unavailable")) {
                Text(
                    "این بخش کمکی و اختیاری است؛ تحلیل و کنترل ریسک NOVA مستقل از پاسخ این سرویس‌ها ادامه دارد.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                val summaries = (0 until attempts.length()).mapNotNull { index ->
                    val attempt = attempts.optJSONObject(index) ?: return@mapNotNull null
                    val raw = attempt.optString("error").ifBlank { attempt.optString("reason") }
                    if (raw.isBlank()) null else safeAiDiagnostic(raw)
                }.distinct().take(3)
                val visibleSummary = summaries.joinToString(" ")
                    .ifBlank { safeAiDiagnostic(error) }
                if (visibleSummary.isNotBlank()) {
                    Text("وضعیت اتصال: $visibleSummary",
                        style = MaterialTheme.typography.bodySmall, color = stateColor)
                }
            }
            if (attempts.length() > 0 && status != "success") {
                Row(
                    Modifier.fillMaxWidth().clickable { attemptsExpanded = !attemptsExpanded },
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        "وضعیت سرویس‌ها · ${attempts.length()} مورد",
                        style = MaterialTheme.typography.labelMedium,
                        color = MaterialTheme.colorScheme.primary
                    )
                    Text(if (attemptsExpanded) "بستن" else "جزئیات",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.primary)
                }
                if (attemptsExpanded) {
                    for (index in 0 until minOf(attempts.length(), 5)) {
                        val attempt = attempts.optJSONObject(index) ?: continue
                        val name = safeAiProvider(attempt.optString("provider", "AI"))
                        val attemptStatus = when (attempt.optString("status")) {
                            "success" -> "پاسخ داد"
                            "failed" -> "ناموفق"
                            "skipped" -> "بررسی نشد"
                            else -> "در دسترس نیست"
                        }
                        val raw = attempt.optString("error").ifBlank { attempt.optString("reason") }
                        Text(
                            name + " · " + attemptStatus +
                                if (raw.isNotBlank()) " · " + safeAiDiagnostic(raw) else "",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                }
            }
            if (status == "success") {
                val evidence = ai.optJSONArray("key_evidence")
                if (evidence != null) for (index in 0 until minOf(evidence.length(), 4)) {
                    Text("شاهد موافق: " + evidence.optString(index), style = MaterialTheme.typography.bodySmall)
                }
                val contradictions = ai.optJSONArray("contradicting_evidence")
                if (contradictions != null) for (index in 0 until minOf(contradictions.length(), 4)) {
                    Text("شاهد مخالف: " + contradictions.optString(index), style = MaterialTheme.typography.bodySmall)
                }
            }
        }
    }
}

private fun safeAiProvider(raw: String): String {
    return when (raw.lowercase().replace("-", "").replace("_", "").trim()) {
        "xai", "grok" -> "xAI"
        "cloudflare", "cloudflareworkersai" -> "Cloudflare"
        "openrouter" -> "OpenRouter"
        "gemini", "google", "googleai" -> "Gemini"
        else -> "سرویس هوش مصنوعی"
    }
}

private fun safeAiDiagnostic(raw: String): String {
    val value = raw.lowercase()
    return when {
        "monthly spending limit" in value || "spending limit" in value ||
            "quota exceeded" in value || "credits" in value || "insufficient_quota" in value ->
            "اعتبار یا سقف مصرف API این سرویس به پایان رسیده است."
        "not_configured" in value || "no_provider_configured" in value ||
            "api key" in value || "کلید" in value ->
            "کلید دسترسی این سرویس تنظیم نشده است."
        "http 410" in value || "status code 410" in value || "gone" in value ||
            ("provider request failed" in value && "cloudflare" in value) ->
            "نشانی یا نسخهٔ این سرویس دیگر فعال نیست و باید به‌روزرسانی شود."
        "http 429" in value || "too many requests" in value || "rate limit" in value ->
            "محدودیت تعداد درخواست‌های سرویس فعال شده است."
        "http 401" in value || "unauthorized" in value || "invalid api key" in value ->
            "اعتبار کلید دسترسی سرویس تأیید نشد."
        "http 403" in value || "forbidden" in value || "security policy" in value ||
            "access denied" in value ->
            "دسترسی درخواست از سوی سیاست امنیتی سرویس‌دهنده رد شد."
        "timeout" in value || "timed out" in value ->
            "سرویس در مهلت تعیین‌شده پاسخ نداد."
        "not json compliant" in value || "out of range float" in value ||
            Regex("\\bnan\\b").containsMatchIn(value) || "infinity" in value ->
            "یکی از مقادیر ورودی معتبر نبود؛ تحلیل بازار مستقل ادامه دارد."
        "all_configured_providers_failed" in value ->
            "هیچ‌کدام از سرویس‌های تنظیم‌شده پاسخ معتبر ندادند."
        else -> "پاسخ معتبر از این سرویس دریافت نشد؛ تحلیل اصلی NOVA ادامه دارد."
    }
}

@Composable
private fun DecisionReportCard(decision: JSONObject, gate: JSONObject) {
    val riskGate = decision.optString("risk_gate", "unknown")
    val globalGateReady = gate.optString("status", "").equals("READY", ignoreCase = true)
    val riskGatePassed = riskGate.equals("passed", ignoreCase = true)
    val rawLabel = decision.optString("label", "").uppercase()
    val explicitCode = decision.optString("decision_code", "").uppercase()
    val candidateCode = when {
        explicitCode in setOf("BUY", "SELL", "WAIT") -> explicitCode
        rawLabel.contains("BUY") || rawLabel == "خرید" -> "BUY"
        rawLabel.contains("SELL") || rawLabel == "فروش" -> "SELL"
        else -> "WAIT"
    }
    // BUY/SELL is displayed only after both per-asset risk checks and the
    // four-asset report contract pass. Every other path yields an explicit WAIT.
    val decisionCode = if (globalGateReady && riskGatePassed) candidateCode else "WAIT"
    val decisionLabel = when (decisionCode) {
        "BUY" -> "خرید"
        "SELL" -> "فروش"
        else -> "صبر / عدم اقدام"
    }
    val modelHealth = decision.optString("model_health", "unavailable")
    val modelHealthLabel = if (modelHealth.equals("ok", true))
        "ارزیابی‌شده" else humanModelHealth(modelHealth)
    val decisionTint = when (decisionCode) {
        "BUY" -> Color(0xFF70D6AC)
        "SELL" -> Color(0xFFFF858D)
        else -> Color(0xFFE6C36A)
    }
    val cardColor = decisionTint.copy(alpha = 0.12f)
    val decisionBasis = decision.optString("decision_basis")
    val gateReasons = gate.optJSONArray("reasons")
    val waitReason = when {
        !globalGateReady && gateReasons != null && gateReasons.length() > 0 ->
            "کنترل مجموعهٔ چهار دارایی کامل نیست: " + (0 until gateReasons.length()).joinToString("، ") {
                readableDiagnosticError(gateReasons.optString(it))
            }
        !globalGateReady -> "گزارش کامل هر چهار دارایی یا کنترل مشترک داده هنوز آماده نیست."
        riskGate.startsWith("blocked", ignoreCase = true) || riskGate.equals("NO_TRADE", true) ->
            humanRiskGate(riskGate)
        decision.optString("reasoning").isNotBlank() -> decision.optString("reasoning")
        else -> "شواهد کافی برای خرید یا فروش وجود ندارد."
    }
    Card(
        Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = cardColor)
    ) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("پیشنهاد نهایی پژوهشی NOVA", style = MaterialTheme.typography.titleSmall)
            Text(decisionLabel, style = MaterialTheme.typography.headlineSmall, color = decisionTint)
            if (decisionBasis == "multi_factor_directional_evidence") {
                Text(
                    "این پیشنهاد بر پایهٔ اجماع عوامل معتبر است. مسیر یادگیری مدل احتمالاتی ادامه دارد؛ بنابراین احتمال سود و بازده کالیبره‌شده نمایش داده نمی‌شود.",
                    style = MaterialTheme.typography.labelSmall,
                    color = decisionTint
                )
            }
            Text(
                "این نتیجه پیشنهاد تحلیلی است؛ برنامه سفارش خرید یا فروش اجرا نمی‌کند.",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                MetricCard("اطمینان شواهد", percentText(decision.opt("confidence_pct")), Modifier.weight(1f))
                MetricCard("قدرت جهت بازار", percentText(decision.opt("signal_strength_pct")), Modifier.weight(1f))
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                MetricCard("سلامت مدل احتمال", modelHealthLabel, Modifier.weight(1f))
                MetricCard("کیفیت تحلیل", percentText(decision.opt("trade_quality_score")), Modifier.weight(1f))
            }
            Text(
                if (decisionCode == "WAIT") "دلیل صبر: $waitReason"
                else "دلیل پیشنهاد: " + decision.optString("reasoning", "کنترل‌های مدل و ریسک عبور کرده‌اند."),
                style = MaterialTheme.typography.bodySmall
            )
            val levels = decision.optJSONObject("price_levels") ?: JSONObject()
            val entryPrice = decision.optDouble(
                "entry_price", levels.optDouble("entry_price", Double.NaN)
            )
            val targetPrice = decision.optDouble(
                "take_profit_price",
                decision.optDouble("target_price", levels.optDouble("take_profit", Double.NaN))
            )
            val stopPrice = decision.optDouble(
                "stop_loss_price", levels.optDouble("stop_loss", Double.NaN)
            )
            if (decisionCode != "WAIT" && entryPrice.isFinite() && targetPrice.isFinite()) {
                Text("قیمت ورود پژوهشی: " + String.format(java.util.Locale.US, "%,.2f", entryPrice),
                    style = MaterialTheme.typography.bodySmall)
                Text("هدف خروج: " + String.format(java.util.Locale.US, "%,.2f", targetPrice) +
                    if (stopPrice.isFinite()) " · حد ابطال: " + String.format(java.util.Locale.US, "%,.2f", stopPrice) else "",
                    style = MaterialTheme.typography.bodySmall)
            } else {
                Text("برای این نوبت قیمت ورود و هدف معتبر صادر نشده؛ عددی حدس زده نمی‌شود.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            val aiAvailable = decision.optBoolean("ai_available", false)
            val aiText = if (aiAvailable)
                "نظر دوم AI پاسخ داده؛ تا اعتبارسنجی سابقهٔ مستقل، رأی آن در تصمیم نهایی وزن ندارد."
            else
                "نظر دوم AI در این نوبت پاسخ معتبر نداد؛ نبود آن به‌عنوان سیگنال خرید یا فروش شمرده نشده است."
            Text(
                "اجماع منابع: " + humanAgreement(decision.optString("agreement", "unavailable")),
                style = MaterialTheme.typography.labelSmall
            )
            Text("نظر دوم هوش مصنوعی: $aiText", style = MaterialTheme.typography.labelSmall)
            Text(
                "زمینهٔ نوسان: " + humanVolatility(decision.optString("volatility_context", "unknown")),
                style = MaterialTheme.typography.labelSmall
            )
            Text(
                "درصدهای اطمینان، قدرت و کیفیت، شاخص‌های تشخیصی‌اند؛ احتمال سود یا تضمین بازده نیستند.",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        }
    }
}
@Composable
private fun HorizonModelsPanel(model: JSONObject) {
    val horizons = model.optJSONObject("horizon_models") ?: JSONObject()
    val errors = model.optJSONObject("horizon_errors") ?: JSONObject()
    Text("مقایسهٔ افق‌های زمانی", style = MaterialTheme.typography.titleMedium)
    val codes = listOf("SHORT", "MEDIUM", "LONG").filter { horizons.has(it) }
    if (codes.isEmpty()) {
        InfoCard("مدل احتمالاتی منتخب برای این دارایی آماده نیست؛ این موضوع فقط برآورد احتمالی را محدود می‌کند و به معنی نبود داده برای تحلیل قیمت و عوامل پژوهشی نیست.")
    } else {
        codes.forEach { code ->
            val horizon = horizons.optJSONObject(code) ?: return@forEach
            val calibrated = horizon.optBoolean("probability_eligible", false)
            val fitted = horizon.optBoolean("fitted", false)
            val modelCalibrated = horizon.optBoolean("calibrated", false)
            val modelStateLabel = when {
                calibrated -> "کالیبره و ارزیابی‌شده"
                !fitted -> "در مسیر یادگیری تدریجی؛ احتمال کالیبره هنوز موجود نیست"
                !modelCalibrated -> "غیرکالیبره"
                else -> "از کنترل سلامت خارج‌ازنمونه عبور نکرد"
            }
            Card(
                Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(14.dp),
                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant)
            ) {
                Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Row(horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                        Text(
                            when (code) {
                                "SHORT" -> "کوتاه‌مدت"
                                "MEDIUM" -> "میان‌مدت"
                                else -> "بلندمدت"
                            },
                            style = MaterialTheme.typography.titleSmall
                        )
                        Text(
                            modelStateLabel,
                            color = if (calibrated) Color(0xFF70D6AC)
                                else if (!fitted || !modelCalibrated) Color(0xFFE6C36A)
                                else MaterialTheme.colorScheme.error,
                            style = MaterialTheme.typography.labelSmall
                        )
                    }
                    val probability = if (calibrated && horizon.has("probability_up") && horizon.opt("probability_up") != JSONObject.NULL)
                        percentText(horizon.opt("probability_up")) else "برای تصمیم‌گیری معتبر نیست"
                    Text((if (calibrated) "احتمال صعودِ ارزیابی‌شده: " else "احتمال قابل استفاده: ") + probability,
                        style = MaterialTheme.typography.bodyMedium)
                    Text(
                        "نمونه‌های OOS: " + horizon.optInt("oos_samples", 0) +
                            " · AUC انتخاب: " + horizon.optString("selection_auc", "—") +
                            " · Brier: " + horizon.optString("selection_brier", "—"),
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    val longProfit = if (horizon.optBoolean("profit_long_eligible"))
                        percentText(horizon.opt("probability_long_profitable")) else "در دسترس نیست"
                    val exitProfit = if (horizon.optBoolean("profit_exit_eligible"))
                        percentText(horizon.opt("probability_exit_profitable")) else "در دسترس نیست"
                    Text(
                        "مدل سودآوری خرید: " + longProfit +
                            " · سودآوری خروج: " + exitProfit,
                        style = MaterialTheme.typography.bodySmall
                    )
                    if (horizon.optString("champion_version").isNotBlank()) {
                        Text("Champion: " + horizon.optString("champion_version"), style = MaterialTheme.typography.labelSmall)
                    }
                }
            }
        }
    }
    val training = model.optJSONObject("horizon_training") ?: JSONObject()
    val trainingStatus = model.optString("horizon_training_status", "")
    if (training.length() > 0) {
        Text(
            when (trainingStatus) {
                "complete" -> "آموزش پژوهشی: ارزیابی سه افق کامل شد"
                "partial" -> "آموزش پژوهشی: فقط بخشی از افق‌ها نامزد ساختند"
                "failed" -> "آموزش پژوهشی: هیچ افقی نامزد قابل ثبت نساخت"
                else -> "نتیجهٔ آموزش پژوهشی"
            },
            style = MaterialTheme.typography.titleSmall
        )
        val iterator = training.keys()
        while (iterator.hasNext()) {
            val code = iterator.next()
            val item = training.optJSONObject(code) ?: continue
            val title = when (code.uppercase()) {
                "SHORT" -> "کوتاه‌مدت"
                "MEDIUM" -> "میان‌مدت"
                "LONG" -> "بلندمدت"
                else -> code
            }
            val reasons = item.optJSONArray("reasons") ?: JSONArray()
            val reasonText = (0 until reasons.length()).joinToString("، ") {
                humanizeModelError(reasons.optString(it))
            }
            Text(
                "$title: " + if (item.optBoolean("promoted")) "نامزد پس از کنترل‌ها به Champion تبدیل شد."
                    else "نامزد Champion نشد؛ " + reasonText,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        }
        Text(
            "آموزش و ارتقای مدل فقط در اجرای صریح حالت Research انجام می‌شود؛ تازه‌سازی عادی بازار فقط مدل‌های ثبت‌شده را می‌خواند.",
            style = MaterialTheme.typography.labelSmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )
    }
    if (errors.length() > 0) ModelAvailabilityPanel(errors)
}

private fun humanizeModelError(raw: String): String {
    val value = raw.lowercase()
    return when {
        "not_fitted" in value || "not fitted" in value ->
            "مدل احتمالاتی هنوز آموزش و ارزیابی لازم را تکمیل نکرده است؛ تحلیل عوامل مستقل ادامه دارد."
        "uncalibrated" in value ->
            "مدل هنوز با دادهٔ مستقل کالیبره نشده و خروجی آن احتمال قابل اتکا محسوب نمی‌شود."
        "no champion model" in value || "no champion" in value ->
            "برای این افق مدل منتخبِ آموزش‌دیده و آمادهٔ اجرا ثبت نشده است؛ بنابراین احتمال مدل ارائه نمی‌شود."
        "insufficient_oos_samples" in value ->
            "تعداد نمونه‌های مستقل این نامزد به حداقل لازم برای ثبت مدل منتخب نرسیده است."
        "uncalibrated" in value ->
            "مدل نامزد آموزش دیده، اما کالیبراسیون مستقل لازم را نگذرانده است."
        "weak_selection_auc" in value ->
            "قدرت تفکیک نامزد در ارزیابی توسعه‌ای کافی نبوده است."
        "no_selection_brier_skill" in value ->
            "نامزد در معیار خطای احتمالاتی از خط مبنا بهتر نبوده است."
        "missing_artifacts" in value || "artifact_missing" in value ->
            "فایل‌های واقعی مدل برای ثبت امن در Registry موجود نیستند."
        "insufficient_oos" in value || "insufficient" in value || "oos" in value ->
            "تعداد نمونه‌های خارج از آموزش برای ارزیابی معتبر مدل کافی نیست."
        "champion scoring failed" in value || "scoring failed" in value ->
            "مدل موجود است، اما نتوانست با دادهٔ فعلی امتیاز تولید کند."
        "no deployable" in value || "not deployable" in value ->
            "مدل قابل استقرار و آمادهٔ اجرا برای این افق وجود ندارد."
        "file not found" in value || "no such file" in value ->
            "فایل مدل موردنیاز پیدا نشد؛ بستهٔ مدل باید بررسی یا دوباره منتشر شود."
        else -> "مدل احتمالاتی برای این افق در دسترس نیست؛ تحلیل قیمت و عوامل مستقل از این محدودیت ادامه دارد."
    }
}

@Composable
private fun ModelAvailabilityPanel(errors: JSONObject) {
    val keys = remember(errors.toString()) {
        val found = mutableListOf<String>()
        val iterator = errors.keys()
        while (iterator.hasNext()) found.add(iterator.next())
        found
    }
    var expanded by remember(errors.toString()) { mutableStateOf(false) }
    Card(
        Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(14.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant)
    ) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(7.dp)) {
            Row(
                Modifier.fillMaxWidth().clickable { expanded = !expanded },
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    Text("وضعیت مدل احتمالاتی", style = MaterialTheme.typography.titleSmall)
                    Text("این محدودیت به معنی توقف تحلیل پایه نیست.", style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                Text(if (expanded) "بستن" else "جزئیات", color = MaterialTheme.colorScheme.primary,
                    style = MaterialTheme.typography.labelLarge)
            }
            if (expanded) {
                keys.take(6).forEach { code ->
                    val title = when (code.uppercase()) {
                        "SHORT" -> "کوتاه‌مدت"
                        "MEDIUM" -> "میان‌مدت"
                        "LONG" -> "بلندمدت"
                        else -> code
                    }
                    Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
                        Text(title, style = MaterialTheme.typography.labelLarge)
                        Text(humanizeModelError(errors.optString(code)), style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
                if (keys.size > 6) Text((keys.size - 6).toString() + " افق دیگر", style = MaterialTheme.typography.labelSmall)
            }
        }
    }
}

private fun isUnavailableFactor(factor: JSONObject): Boolean {
    val metadata = factor.optJSONObject("metadata") ?: JSONObject()
    val quality = metadata.optDouble("quality", 1.0)
    val status = metadata.optString("status", "").lowercase()
    val alignment = metadata.optString("alignment", "").lowercase()
    return quality < 0.35 ||
        status in setOf("insufficient_data", "unavailable", "optional_provider_unavailable", "calculation_error", "zero_volume") ||
        alignment.startsWith("insufficient") || alignment == "failed"
}

private fun factorAvailabilityLabel(factor: JSONObject): String? {
    if (!isUnavailableFactor(factor)) return null
    val metadata = factor.optJSONObject("metadata") ?: JSONObject()
    val status = metadata.optString("status", "").lowercase()
    val alignment = metadata.optString("alignment", "").lowercase()
    return when {
        status == "calculation_error" || alignment == "failed" -> "محاسبهٔ این عامل ناموفق بود"
        status == "unavailable" || status == "optional_provider_unavailable" -> "ورودی یا منبع این عامل در دسترس نیست"
        status == "zero_volume" -> "حجم معتبر برای این عامل موجود نیست"
        status == "insufficient_data" || alignment.startsWith("insufficient") -> "تاریخچهٔ کافی برای این عامل وجود ندارد"
        else -> "از امتیاز نهایی کنار گذاشته شد"
    }
}

@Composable
private fun FactorDetailCard(factor: JSONObject) {
    val name = factor.optString("name", "عامل")
    val metadata = factor.optJSONObject("metadata") ?: JSONObject()
    var expanded by remember(name) { mutableStateOf(false) }
    val score = factor.optDouble("score", 0.0)
    val unavailableLabel = factorAvailabilityLabel(factor)
    Card(
        Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(14.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant)
    ) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Text(name, modifier = Modifier.weight(1f), style = MaterialTheme.typography.titleSmall)
                Text(
                    unavailableLabel ?: when {
                        score > 0.12 -> "مثبت"
                        score < -0.12 -> "منفی"
                        else -> "خنثی"
                    },
                    color = if (unavailableLabel != null) MaterialTheme.colorScheme.onSurfaceVariant
                            else if (score > 0.12) MaterialTheme.colorScheme.primary
                            else if (score < -0.12) MaterialTheme.colorScheme.error
                            else MaterialTheme.colorScheme.onSurfaceVariant,
                    style = MaterialTheme.typography.labelSmall
                )
            }
            Text(factor.optString("detail", "توضیحی ثبت نشده است."), style = MaterialTheme.typography.bodySmall)
            Text(
                "امتیاز: " + (if (unavailableLabel != null) "محاسبه نشده" else String.format(java.util.Locale.US, "%.3f", score)) +
                    " · وزن: " + factor.optString("weight", "0") +
                    " · سهم از امتیاز نهایی: " + factor.optString("weighted_contribution_pct", "0") + "%",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            if (metadata.length() > 0) {
                TextButton(onClick = { expanded = !expanded }) {
                    Text(if (expanded) "بستن جزئیات فنی" else "مشاهدهٔ جزئیات فنی")
                }
                if (expanded) JsonPanel("فرادادهٔ عامل", metadata.toString())
            }
        }
    }
}

@Composable
private fun SourceQualitySummary(asset: JSONObject) {
    val sourceQuality = asset.optJSONObject("source_quality") ?: JSONObject()
    val sourceQualitySummary = asset.optJSONObject("source_quality_summary") ?: JSONObject()
    val dataQualityGate = asset.optJSONObject("data_quality_gate") ?: JSONObject()
    val quotes = asset.optJSONObject("quotes") ?: JSONObject()
    val web = asset.optJSONObject("web_research") ?: JSONObject()
    val cross = asset.optJSONObject("cross_market_latest") ?: JSONObject()
    val dataSource = asset.optJSONObject("data_source") ?: JSONObject()
    val dataSources = asset.optJSONObject("data_sources") ?: JSONObject()
    val asOf = asset.optString("as_of", "")
    val asOfSource = asset.optString("as_of_source", "")
    val keys = mutableListOf<String>()
    val iterator = sourceQuality.keys()
    while (iterator.hasNext()) keys.add(iterator.next())
    val orderedKeys = keys.sortedBy {
        sourceQuality.optJSONObject(it)?.optDouble("quality", 1.0) ?: 1.0
    }
    if (keys.isEmpty() && sourceQualitySummary.length() == 0 && dataQualityGate.length() == 0 &&
        asOf.isBlank() && quotes.length() == 0 && web.length() == 0 && cross.length() == 0 &&
        dataSource.length() == 0 && dataSources.length() == 0) return

    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant)
    ) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(7.dp)) {
            Text("کیفیت داده و شواهد", style = MaterialTheme.typography.titleSmall, color = MaterialTheme.colorScheme.primary)

            if (asOf.isNotBlank()) {
                val cutoffLabel = when (asOfSource) {
                    "verified_tsetmc_trade_quote" -> "زمان تحلیل بر پایهٔ معاملهٔ تأییدشدهٔ TSETMC"
                    "historical_tsetmc_trade_history" -> "زمان تحلیل بر پایهٔ تاریخچهٔ معاملات TSETMC"
                    "historical_candle_fallback" -> "زمان تحلیل بر پایهٔ آخرین کندل معتبر"
                    else -> "زمان مرجع تحلیل"
                }
                Text(cutoffLabel, style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.secondary)
                Text(asOf, style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
            }

            if (dataQualityGate.length() > 0) {
                val gatePassed = dataQualityGate.optBoolean("passed", false)
                val gateColor = if (gatePassed) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.error
                val gateValue = percentText(dataQualityGate.opt("value"))
                val requiredValue = percentText(dataQualityGate.opt("minimum_required"))
                Column(
                    Modifier.fillMaxWidth()
                        .background(MaterialTheme.colorScheme.surface.copy(alpha = 0.55f), RoundedCornerShape(10.dp))
                        .padding(10.dp),
                    verticalArrangement = Arrangement.spacedBy(3.dp)
                ) {
                    Text(
                        "دروازهٔ کیفیت داده: $gateValue · حداقل لازم: $requiredValue",
                        style = MaterialTheme.typography.labelLarge,
                        color = gateColor
                    )
                    Text(
                        if (gatePassed) "کنترل کیفیت داده عبور کرده است؛ این وضعیت به‌تنهایی سیگنال خرید یا فروش نیست."
                        else "تحلیل به‌دلیل کیفیت ناکافی داده از کنترل ایمنی عبور نکرده است.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    val blockers = gateNames(dataQualityGate.optJSONArray("blocking_sources"))
                    if (blockers.isNotBlank()) {
                        Text("منابع مسدودکننده: $blockers", style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.error)
                    }
                }
            }

            if (sourceQualitySummary.length() > 0) {
                val meanQuality = percentText(sourceQualitySummary.opt("mean_source_quality"))
                val lowest = sourceQualitySummary.optString("lowest_quality_source", "")
                Text(
                    "میانگین کیفیت منابع: $meanQuality · تعداد منابع: " +
                        sourceQualitySummary.optInt("source_count", keys.size),
                    style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                if (lowest.isNotBlank() && lowest != "null") {
                    Text("ضعیف‌ترین منبع: " + sourceQualityLabel(lowest),
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                val lowQuality = gateNames(sourceQualitySummary.optJSONArray("low_quality_sources"))
                val futureDated = gateNames(sourceQualitySummary.optJSONArray("future_dated_sources"))
                val emptySources = gateNames(sourceQualitySummary.optJSONArray("empty_sources"))
                if (lowQuality.isNotBlank()) Text("کیفیت زیر حد: $lowQuality",
                    style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.error)
                if (futureDated.isNotBlank()) Text("زمان نامعتبر یا آینده‌دار: $futureDated",
                    style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.error)
                if (emptySources.isNotBlank()) Text("منابع بدون داده: $emptySources",
                    style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.error)
            }

            if (dataSources.length() > 0 || dataSource.length() > 0) {
                Text("منشأ تاریخچه و داده‌های پژوهش", style = MaterialTheme.typography.labelLarge,
                    color = MaterialTheme.colorScheme.secondary)
                val sourceIterator = dataSources.keys()
                while (sourceIterator.hasNext()) {
                    val key = sourceIterator.next()
                    val value = dataSources.optString(key, "")
                    if (value.isNotBlank() && value != "null") {
                        Text(sourceQualityLabel(key) + ": " + value,
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
                val primaryProvider = dataSource.optString("primary_provider", "")
                if (primaryProvider.isNotBlank() && primaryProvider != "null") {
                    val fallbackUsed = dataSource.optBoolean("fallback_used", false)
                    Text("منبع اصلی تاریخچه: " + primaryProvider +
                        if (fallbackUsed) " · منبع جایگزین فعال شد" else " · منبع اصلی",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                    val fallbackReason = dataSource.optString("fallback_reason", "")
                    if (fallbackUsed && fallbackReason.isNotBlank() && fallbackReason != "null") {
                        Text("علت جایگزینی: " + fallbackReason.take(220),
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
            }
            if (quotes.length() > 0) {
                val usdt = quotes.optString("USDT", "")
                val toman = quotes.optString("IRT_toman", "")
                val quoteText = listOf(
                    if (usdt.isNotBlank()) "USDT: " + usdt else "",
                    if (toman.isNotBlank()) "تومان: " + toman else ""
                ).filter { it.isNotBlank() }.joinToString("  ·  ")
                if (quoteText.isNotBlank()) Text(quoteText, style = MaterialTheme.typography.bodySmall)
            }

            orderedKeys.take(6).forEach { key ->
                val item = sourceQuality.optJSONObject(key) ?: JSONObject()
                val quality = percentText(item.opt("quality"))
                val ageSeconds = item.optDouble("age_seconds", -1.0)
                val ageText = when {
                    ageSeconds < 0 -> "زمان نامشخص"
                    ageSeconds < 3600 -> "تازگی: " + (ageSeconds / 60.0).toInt() + " دقیقه"
                    ageSeconds < 86400 -> "تازگی: " + (ageSeconds / 3600.0).toInt() + " ساعت"
                    else -> "تازگی: " + (ageSeconds / 86400.0).toInt() + " روز"
                }
                Column(
                    Modifier.fillMaxWidth()
                        .background(MaterialTheme.colorScheme.surface.copy(alpha = 0.35f), RoundedCornerShape(10.dp))
                        .padding(9.dp),
                    verticalArrangement = Arrangement.spacedBy(3.dp)
                ) {
                    Text(sourceQualityLabel(key) + " · کیفیت " + quality + " · " + ageText,
                        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurface)
                    val lastTimestamp = item.optString("last_timestamp", "")
                    if (lastTimestamp.isNotBlank() && lastTimestamp != "null") {
                        Text("آخرین داده: $lastTimestamp", style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    val status = item.optString("timestamp_status", "")
                    if (status.isNotBlank()) {
                        Text("وضعیت زمان: " + qualityTimestampLabel(status),
                            style = MaterialTheme.typography.labelSmall,
                            color = if (status == "future_dated" || status == "empty")
                                MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    val components = item.optJSONObject("ohlcv_quality")
                    if (components != null && components.length() > 0) {
                        val componentLabels = listOf(
                            "freshness" to "تازگی",
                            "completeness" to "کامل‌بودن",
                            "timestamp_quality" to "سلامت زمان",
                            "cross_market_consistency" to "سازگاری بین‌بازاری",
                            "source_health" to "سلامت منبع"
                        )
                        val details = componentLabels.mapNotNull { (component, label) ->
                            if (components.has(component) && !components.isNull(component))
                                "$label ${percentText(components.opt(component))}" else null
                        }
                        if (details.isNotEmpty()) {
                            Text(details.joinToString("  ·  "), style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        Text("تعداد کندل‌های بررسی‌شده: " + components.optInt("sample_size", 0),
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    val errorText = item.optString("error", "")
                    if (errorText.isNotBlank() && errorText != "null") {
                        Text("وضعیت منبع: " + readableDiagnosticError(errorText),
                            style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.error)
                    }
                }
            }
            if (web.length() > 0) {
                Text("پژوهش وب: " + web.optInt("count", 0) + " نتیجه",
                    style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.secondary)
                if (web.optString("error").isNotBlank()) {
                    Text("جست‌وجوی وب در دسترس نبود؛ خبرخوان RSS همچنان جداگانه بررسی شده است.",
                        style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
            if (cross.length() > 0) JsonPanel("همبستگی و زمینهٔ بین‌بازاری", cross.toString())
            Text("نسخهٔ موتور عوامل: " + asset.optString("factor_engine_version", "نسخهٔ قبلی"),
                style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

private fun sourceQualityLabel(key: String): String = when (key) {
    "fund" -> "تاریخچهٔ صندوق"
    "global_metal" -> "فلز جهانی"
    "usd_index", "usd" -> "شاخص دلار"
    "fx_usdt_irt", "usdt_irt", "usdt_irt_intraday" -> "نرخ تتر به ریال"
    "usd_free_market_irt" -> "نرخ دلار آزاد"
    "usdt" -> "تاریخچهٔ قیمت تتری"
    "irt" -> "تاریخچهٔ قیمت ریالی"
    else -> key.replace("_", " ")
}

private fun gateNames(items: JSONArray?): String {
    if (items == null || items.length() == 0) return ""
    return (0 until minOf(items.length(), 6))
        .map { sourceQualityLabel(items.optString(it, "")) }
        .filter { it.isNotBlank() }
        .joinToString("، ")
}

private fun qualityTimestampLabel(status: String): String = when (status) {
    "valid" -> "معتبر"
    "within_clock_skew_tolerance" -> "اختلاف ساعت در محدودهٔ مجاز"
    "future_dated" -> "آینده‌دار؛ از امتیاز حذف شد"
    "empty" -> "بدون داده"
    else -> status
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
    val journalRoot = remember(journal) {
        try { JSONObject(journal) } catch (_: Exception) { JSONObject() }
    }
    val entries = journalRoot.optJSONArray("entries") ?: JSONArray()
    val summary = journalRoot.optJSONObject("summary") ?: JSONObject()
    val learningRoot = remember(learning) {
        try { JSONObject(learning) } catch (_: Exception) { JSONObject() }
    }
    val learningResult = learningRoot.optJSONObject("result") ?: JSONObject()
    val stats = learningResult.optJSONObject("journal_stats") ?: JSONObject()
    val backfill = learningResult.optJSONObject("archive_backfill") ?: JSONObject()
    val learner = learningResult.optJSONObject("learning") ?: JSONObject()
    val total = stats.optInt("total_observations", entries.length())
    val resolved = stats.optInt("resolved_observations", summary.optInt("resolved", 0))
    val unresolvedCount = stats.optInt("unresolved_observations", (total - resolved).coerceAtLeast(0))
    val needed = stats.optInt("minimum_resolved_per_context", minSamples.toIntOrNull() ?: 40)
    val pooledReady = stats.optInt("pooled_contexts_ready_for_training", 0)
    val pooledCounts = stats.optJSONObject("eligible_symbol_horizon_counts")
        ?: (stats.optJSONObject("resolved_symbol_horizon_counts") ?: JSONObject())
    val contextCounts = stats.optJSONObject("eligible_context_counts")
        ?: (stats.optJSONObject("resolved_context_counts") ?: JSONObject())
    val learnerStatus = learner.optString("status", "")
    val targetSamples = (minSamples.toIntOrNull() ?: 40).coerceAtLeast(40)
    val readinessRows = pooledCounts.keys().asSequence().map { key ->
        key to pooledCounts.optInt(key, 0)
    }.sortedWith(compareByDescending<Pair<String, Int>> { it.second }.thenBy { it.first }).toList()

    val unresolved = remember(journal) {
        (0 until entries.length()).mapNotNull { index ->
            val row = entries.optJSONObject(index) ?: return@mapNotNull null
            if (row.isNull("outcome_return_pct")) row else null
        }
    }
    val statusText = when (learnerStatus) {
        "insufficient_data" -> "مرحلهٔ جمع‌آوری نتیجه‌های واقعی: ${learner.optInt("have", resolved)} نتیجهٔ معتبر resolve شده؛ حداقل $needed نتیجه برای ورود به ارزیابی اولیه لازم است."
        "insufficient_context_data" -> "نمونه‌ها بین چند دارایی/افق تقسیم شده‌اند. مدل تجمیعیِ همان نماد و افق هم بررسی شد، اما هنوز به حدنصاب یا آزمون زمانی لازم نرسیده است."
        "insufficient_validation" -> "داده به حدنصاب رسیده، اما تفکیک زمانی مستقل یا برتری نسبت به baseline کافی نبود؛ Champion قبلی حفظ شد."
        "updated" -> "حداقل یک مدل پس از عبور از اعتبارسنجی زمانی و هزینهٔ معامله ارتقا یافت."
        "rejected_challenger" -> "مدل جدید از Champion یا baseline بهتر نبود؛ نسخهٔ تأییدشده قبلی حفظ شد."
        else -> learner.optString("note").ifBlank { "برای مشاهدهٔ وضعیت واقعی، دفتر و چرخهٔ یادگیری را تازه‌سازی کن." }
    }

    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Row(
            Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
                Text("دفتر تصمیم‌ها", style = MaterialTheme.typography.headlineSmall)
                Text("حافظهٔ شواهد، نتیجه‌های واقعی و یادگیری", style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Text("NOVA", color = MaterialTheme.colorScheme.primary,
                style = MaterialTheme.typography.labelLarge)
        }
        OutlinedButton(
            onClick = onLoad, enabled = !busy, modifier = Modifier.fillMaxWidth()
        ) { Text("تازه‌سازی دفتر") }

        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            MetricCard("کل مشاهده‌ها", total.toString(), Modifier.weight(1f))
            MetricCard("نتیجه‌های واقعی", resolved.toString(), Modifier.weight(1f))
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            MetricCard("در انتظار سررسید", unresolvedCount.toString(), Modifier.weight(1f))
            MetricCard("بازیابی امن آرشیو", backfill.optInt("imported", 0).toString(), Modifier.weight(1f))
        }

        Card(
            Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(18.dp),
            colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
            border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline)
        ) {
            Column(Modifier.fillMaxWidth().padding(14.dp), verticalArrangement = Arrangement.spacedBy(9.dp)) {
                Text("وضعیت یادگیری", style = MaterialTheme.typography.titleMedium)
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                    Text("نتیجه‌های واقعی resolve‌شده", style = MaterialTheme.typography.labelMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Text(resolved.toString(), style = MaterialTheme.typography.labelMedium,
                        color = MaterialTheme.colorScheme.primary)
                }
                Text(
                    "حد نصاب $targetSamples نتیجهٔ دارای حداقل سه عامل خام برای هر نماد و افق جداگانه سنجیده می‌شود؛ جمع کل دارایی‌ها جای کمبود یک گروه را پر نمی‌کند.",
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MetricCard("گروه‌های دقیق آماده", stats.optInt("contexts_ready_for_training", 0).toString(),
                        Modifier.weight(1f))
                    MetricCard("مدل‌های تجمیعی آماده", pooledReady.toString(), Modifier.weight(1f))
                }
                Text(statusText, style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                if (journalRoot.optString("error").isNotBlank()) {
                    Text("خطای دفتر: ${journalRoot.optString("error")}",
                        color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
                }
                Text("آمادگی مستقل هر نماد و افق", style = MaterialTheme.typography.labelLarge,
                    color = MaterialTheme.colorScheme.primary)
                if (readinessRows.isEmpty()) {
                    Text("هنوز دادهٔ resolve‌شده با حداقل سه عامل خام برای هیچ گروهی ثبت نشده است.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                } else {
                    readinessRows.take(8).forEach { (key, count) ->
                        val symbolPart = key.substringBefore("|h")
                        val horizonPart = key.substringAfter("|h", "").substringBefore("|")
                        val displaySymbol = when {
                            symbolPart.contains("BTC", ignoreCase = true) -> "بیت‌کوین"
                            symbolPart.contains("ETH", ignoreCase = true) -> "اتریوم"
                            symbolPart.contains("سیلور") || symbolPart.contains("نقره") -> "سیلور"
                            symbolPart.contains("عیار") || symbolPart.contains("طلا") -> "عیار"
                            else -> symbolPart
                        }
                        val bar = (count.toFloat() / needed.toFloat()).coerceIn(0f, 1f)
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                            Text("$displaySymbol · افق $horizonPart روز",
                                style = MaterialTheme.typography.labelMedium)
                            Text("$count / $needed",
                                style = MaterialTheme.typography.labelMedium,
                                color = if (count >= needed) MaterialTheme.colorScheme.primary
                                    else MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        LinearProgressIndicator(progress = bar, modifier = Modifier.fillMaxWidth())
                    }
                }
                val regimesReady = stats.optInt("contexts_ready_for_training", 0)
                Text("گروه‌های رژیمی آماده: $regimesReady",
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                Text("گروه‌های نماد/افق آمادهٔ ورود به اعتبارسنجی: $pooledReady",
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                val archiveScanned = backfill.optInt("archive_runs_scanned", 0)
                val skipped = backfill.optJSONObject("skipped") ?: JSONObject()
                if (archiveScanned > 0) {
                    Text(
                        "آرشیو بررسی‌شده: $archiveScanned · بدون عوامل خام: ${skipped.optInt("missing_raw_features", 0)} · کیفیت/زمان نامعتبر: ${skipped.optInt("weak_or_stale_observation", 0)}",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
            }
        }

        Card(
            Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(18.dp),
            colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
            border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline)
        ) {
            Column(Modifier.fillMaxWidth().padding(14.dp), verticalArrangement = Arrangement.spacedBy(9.dp)) {
                Text("ثبت نتیجهٔ واقعی", style = MaterialTheme.typography.titleMedium)
                Text("برای رکوردهای سررسیدشده می‌توانی قیمت یا بازده بازار را ثبت کنی.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                if (unresolved.isEmpty()) {
                    Text("رکورد حل‌نشده‌ای برای ثبت دستی وجود ندارد.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                } else {
                    Text("رکوردهای منتظر نتیجه · ${unresolved.size}",
                        style = MaterialTheme.typography.labelLarge,
                        color = MaterialTheme.colorScheme.primary)
                    unresolved.take(8).forEach { row ->
                        val id = row.optString("id", "")
                        Row(
                            Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween
                        ) {
                            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                Text(row.optString("symbol", "نماد نامشخص"),
                                    style = MaterialTheme.typography.bodyMedium)
                                Text(row.optString("date", ""),
                                    style = MaterialTheme.typography.labelSmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                            TextButton(onClick = { setEntryId(id) }) {
                                Text(if (entryId == id) "انتخاب شد" else "انتخاب")
                            }
                        }
                    }
                    if (unresolved.size > 8) {
                        Text("${unresolved.size - 8} رکورد دیگر در دفتر باقی است.",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
                OutlinedTextField(
                    entryId, setEntryId, label = { Text("شناسهٔ رکورد") },
                    singleLine = true, modifier = Modifier.fillMaxWidth()
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    FilterChip(selected = outcomeType == "price",
                        onClick = { setOutcomeType("price") }, label = { Text("قیمت نهایی") })
                    FilterChip(selected = outcomeType == "return",
                        onClick = { setOutcomeType("return") }, label = { Text("بازده درصدی") })
                }
                OutlinedTextField(
                    value, setValue,
                    label = { Text(if (outcomeType == "price") "قیمت واقعی در پایان افق" else "بازده واقعی بازار (%)") },
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                    singleLine = true, modifier = Modifier.fillMaxWidth()
                )
                OutlinedTextField(
                    feedback, setFeedback, label = { Text("یادداشت اختیاری") },
                    modifier = Modifier.fillMaxWidth(), minLines = 2
                )
                Button(
                    onClick = onSave,
                    enabled = !busy && entryId.isNotBlank() && (value.toDoubleOrNull() != null),
                    modifier = Modifier.fillMaxWidth()
                ) { Text("ثبت نتیجه در دفتر") }
            }
        }

        Card(
            Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(18.dp),
            colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
            border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline)
        ) {
            Column(Modifier.fillMaxWidth().padding(14.dp), verticalArrangement = Arrangement.spacedBy(9.dp)) {
                Text("ارزیابی و آموزش مدل", style = MaterialTheme.typography.titleMedium)
                ToggleRow(
                    "ارزیابی خودکار نتیجه‌های سررسیدشده با تاریخچهٔ واقعی",
                    updateOutcomes, setUpdateOutcomes
                )
                OutlinedTextField(
                    minSamples, setMinSamples,
                    label = { Text("حداقل نتیجهٔ واقعی برای هر نماد و افق (پیشنهاد: ۴۰)") },
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                    singleLine = true, modifier = Modifier.fillMaxWidth()
                )
                Button(
                    onClick = onLearn,
                    enabled = !busy && (minSamples.toIntOrNull() ?: 0) >= 40,
                    modifier = Modifier.fillMaxWidth()
                ) { Text("ارزیابی نتایج و اجرای یادگیری") }
                Text(
                    "یادگیری از اولین تحلیل واقعی، با ثبت مشاهده‌های خام شروع می‌شود؛ فقط نتیجه‌هایی که افقشان گذشته و با قیمت واقعی resolve شده‌اند وارد ارزیابی می‌شوند. حدنصاب اولیه ۴۰ نتیجه برای هر نماد/افق است. مدل تجمیعی همچنان باید در بخش‌های زمانی مستقل، پس از کسر هزینه و در برابر baseline اعتبارسنجی شود. تا آن زمان جهت‌گیری پژوهشیِ عامل‌های پیش‌نگر جدا از احتمال کالیبره نمایش داده می‌شود؛ احتمال کالیبره‌شده فقط پس از اعتبارسنجی مستقل نمایش داده خواهد شد. دادهٔ مصنوعی یا نتیجهٔ حدس‌زده‌شده وارد آموزش نمی‌شود.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                val learnerNote = learner.optString("note")
                if (learnerNote.isNotBlank()) {
                    Text(learnerNote, style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
    }
}




@Composable
private fun ProgramReportPage(raw: String, busy: Boolean, onRefresh: () -> Unit) {
    val root = remember(raw) { try { JSONObject(raw) } catch (_: Exception) { JSONObject() } }
    val result = root.optJSONObject("result") ?: JSONObject()
    val events = result.optJSONArray("events") ?: JSONArray()
    val analysisRuns = result.optJSONArray("analysis_runs") ?: JSONArray()
    val previousObservations = result.optJSONArray("previous_observations") ?: JSONArray()
    val worker = result.optJSONObject("background_state") ?: JSONObject()
    val sessions = result.optJSONObject("market_sessions") ?: JSONObject()
    Text("گزارش فعالیت NOVA", style = MaterialTheme.typography.titleLarge)
    Text("جست‌وجوها، خبرهای دریافت‌شده، قیمت‌ها، تحلیل‌ها و خطاهای برنامه در این بخش ثبت می‌شوند.",
        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    Button(onClick = onRefresh, enabled = !busy, modifier = Modifier.fillMaxWidth().height(42.dp)) {
        Text("تازه‌سازی گزارش")
    }
    if (worker.length() > 0) FriendlyJsonPanel("وضعیت آخرین اجرای پس‌زمینه", worker.toString())
    if (sessions.length() > 0) FriendlyJsonPanel("وضعیت ساعت بازارها", sessions.toString())
    if (analysisRuns.length() > 0) {
        Text("تاریخچهٔ تحلیل‌های قبلی · ${analysisRuns.length()} نوبت",
            style = MaterialTheme.typography.titleMedium, color = MaterialTheme.colorScheme.primary)
        for (index in analysisRuns.length() - 1 downTo 0) {
            val run = analysisRuns.optJSONObject(index) ?: continue
            val assets = run.optJSONArray("assets") ?: JSONArray()
            val complete = run.optBoolean("complete_watchlist", false)
            Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(14.dp),
                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline)) {
                Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                    Text(run.optString("generated_at", "زمان نامشخص"), style = MaterialTheme.typography.titleSmall)
                    Text("دریافت‌شده: ${run.optInt("asset_count", assets.length())} از ۴ · " +
                        if (run.optBoolean("is_synthetic", false)) "آزمایشی"
                        else if (complete) "چهار دارایی کامل" else "تحلیل ناقص",
                        style = MaterialTheme.typography.labelSmall,
                        color = if (complete) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.error)
                    for (assetIndex in 0 until assets.length()) {
                        val asset = assets.optJSONObject(assetIndex) ?: continue
                        val signal = asset.optJSONObject("internal_research_signal") ?: JSONObject()
                        val gate = asset.optJSONObject("decision_gate") ?: JSONObject()
                        val ai = asset.optJSONObject("ai_second_opinion") ?: JSONObject()
                        val direction = when (signal.optString("recommendation").uppercase()) {
                            "BUY" -> "گرایش صعودی"
                            "SELL" -> "گرایش نزولی"
                            "WAIT" -> "خنثی / صبر"
                            else -> "جهت پژوهشی ثبت نشده"
                        }
                        val gateLabel = if (gate.optString("status") == "READY") "گیت اقدام آماده" else "گیت اقدام متوقف"
                        val aiLabel = when (ai.optString("status")) {
                            "success" -> "AI موفق"
                            "failed", "unavailable" -> "AI ناموفق"
                            else -> "AI اجرا نشده"
                        }
                        Text(asset.optString("symbol", "دارایی") + " · " + direction + " · " + gateLabel + " · " + aiLabel,
                            style = MaterialTheme.typography.bodySmall)
                        if (ai.optString("error").isNotBlank()) Text("خطای AI: " + safeAiDiagnostic(ai.optString("error")),
                            style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.error)
                    }
                    val diagnostics = run.optJSONObject("diagnostics") ?: JSONObject()
                    Text("خطاهای بازار: ${diagnostics.optJSONArray("market_errors")?.length() ?: 0}" +
                        " · خطاهای AI: ${diagnostics.optJSONArray("ai_errors")?.length() ?: 0}",
                        style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
    } else {
        InfoCard("آرشیو مستقل از این نسخه شروع می‌شود؛ مشاهدات قبلی دفتر یادگیری در صورت وجود در پایین دیده می‌شوند.")
    }
    if (previousObservations.length() > 0) {
        Text("مشاهدات قبلی دفتر یادگیری · ${previousObservations.length()} مورد",
            style = MaterialTheme.typography.titleMedium, color = MaterialTheme.colorScheme.primary)
        for (index in previousObservations.length() - 1 downTo 0) {
            val item = previousObservations.optJSONObject(index) ?: continue
            val signal = item.optJSONObject("research_signal") ?: JSONObject()
            val direction = when (signal.optString("recommendation").uppercase()) {
                "BUY" -> "گرایش صعودی"
                "SELL" -> "گرایش نزولی"
                "WAIT" -> "خنثی / صبر"
                else -> item.optString("recommendation", "نامشخص")
            }
            val decision = item.optJSONObject("decision") ?: JSONObject()
            val outcome = item.opt("outcome_return_pct")
            Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp),
                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant)) {
                Column(Modifier.padding(10.dp), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    Text(item.optString("symbol", "دارایی") + " · " + direction, style = MaterialTheme.typography.titleSmall)
                    Text(item.optString("date", "زمان نامشخص") + " · قیمت مبنا: " + item.optString("price_at_analysis", "نامشخص"),
                        style = MaterialTheme.typography.labelSmall)
                    Text("کنترل اقدام: " + decision.optString("risk_gate", "ثبت نشده") + " · نتیجه: " +
                        if (outcome == null || outcome == JSONObject.NULL) "هنوز ثبت/تعیین نشده" else item.optString("outcome_return_pct") + "%",
                        style = MaterialTheme.typography.bodySmall)
                }
            }
        }
    }

    Text("رویدادهای ثبت‌شده · ${events.length()}", style = MaterialTheme.typography.titleMedium,
        color = MaterialTheme.colorScheme.primary)
    if (events.length() == 0) {
        InfoCard("هنوز رویدادی ثبت نشده است. با دریافت خبر، جست‌وجوی وب یا اجرای تحلیل، گزارش اینجا تکمیل می‌شود.")
    } else {
        for (index in events.length() - 1 downTo 0) {
            val item = events.optJSONObject(index) ?: continue
            Card(
                Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(13.dp),
                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline)
            ) {
                Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text(item.optString("event", "فعالیت برنامه"), style = MaterialTheme.typography.titleSmall)
                        Text(
                            when (item.optString("status")) {
                                "success" -> "موفق"
                                "failed" -> "ناموفق"
                                else -> "اطلاعات"
                            },
                            style = MaterialTheme.typography.labelSmall,
                            color = if (item.optString("status") == "failed") MaterialTheme.colorScheme.error
                                    else MaterialTheme.colorScheme.primary
                        )
                    }
                    Text(item.optString("at", ""), style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                    val query = item.optString("query")
                    if (query.isNotBlank()) Text("عبارت جست‌وجو: $query", style = MaterialTheme.typography.bodySmall)
                    val detail = item.optString("detail", item.optString("summary", ""))
                    if (detail.isNotBlank()) Text(detail, style = MaterialTheme.typography.bodySmall)
                    val assetName = item.optString("asset")
                    if (assetName.isNotBlank()) {
                        Text("بازار بررسی‌شده: " + when (assetName) {
                            "gold" -> "طلا"
                            "silver" -> "نقره"
                            "crypto" -> "رمزارزها"
                            else -> assetName
                        } + " · خبرهای دریافت‌شده: " + item.optInt("count", 0) +
                            " · نتیجه Firecrawl: " + item.optInt("firecrawl_count", 0),
                            style = MaterialTheme.typography.bodySmall)
                    }
                    if (item.has("asset_count")) {
                        Text("دارایی‌های بررسی‌شده: " + item.optInt("asset_count", 0) +
                            " · فهرست کامل: " + if (item.optBoolean("complete_watchlist", false)) "بله" else "خیر",
                            style = MaterialTheme.typography.bodySmall)
                    }
                    val providers = item.optJSONArray("providers")
                    if (providers != null && providers.length() > 0) {
                        Text("منابع قیمت: " + (0 until providers.length()).joinToString("، ") {
                            providers.optString(it)
                        }, style = MaterialTheme.typography.bodySmall)
                    }
                    val sourceStatus = item.optJSONArray("source_status")
                    if (sourceStatus != null && sourceStatus.length() > 0) {
                        val sourceSummary = (0 until sourceStatus.length()).mapNotNull { index ->
                            val source = sourceStatus.optJSONObject(index) ?: return@mapNotNull null
                            source.optString("publisher") + ": " + when (source.optString("status")) {
                                "connected" -> "دریافت شد"
                                "empty" -> "خبر مرتبط نبود"
                                "deferred" -> "در نوبت بعدی"
                                "not_configured" -> "تنظیم نشده"
                                else -> "خطا"
                            } + " (" + source.optInt("count", 0) + ")"
                        }
                        if (sourceSummary.isNotEmpty()) Text("منابع خبری بررسی‌شده: " + sourceSummary.joinToString(" · "),
                            style = MaterialTheme.typography.labelSmall)
                    }
                    val errorText = item.optString("error")
                    if (errorText.isNotBlank()) Text(errorText, style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.error)
                }
            }
        }
    }
}

@Composable
private fun HealthPage(
    gemini: String, setGemini: (String) -> Unit,
    xai: String, setXai: (String) -> Unit,
    cloudflareToken: String, setCloudflareToken: (String) -> Unit,
    cloudflareAccount: String, setCloudflareAccount: (String) -> Unit,
    openrouter: String, setOpenrouter: (String) -> Unit,
    firecrawl: String, setFirecrawl: (String) -> Unit,
    showGemini: Boolean, setShowGemini: (Boolean) -> Unit,
    showXai: Boolean, setShowXai: (Boolean) -> Unit,
    showCloudflare: Boolean, setShowCloudflare: (Boolean) -> Unit,
    showOpenrouter: Boolean, setShowOpenrouter: (Boolean) -> Unit,
    showFirecrawl: Boolean, setShowFirecrawl: (Boolean) -> Unit,
    includeGemini: Boolean, setIncludeGemini: (Boolean) -> Unit,
    timeout: String, setTimeout: (String) -> Unit,
    health: String, providerStatus: String, marketSources: String, busy: Boolean,
    onSave: () -> Unit, onRun: () -> Unit, onMarketCheck: () -> Unit,
    onOpenUrl: (String) -> Unit
) {
    Text("اتصال‌ها و تنظیمات", style = MaterialTheme.typography.headlineSmall)
    InfoCard("کلیدها به‌صورت رمزگذاری‌شده با Android Keystore در حافظهٔ خصوصی همین گوشی نگه‌داری می‌شوند. کلیدها وارد مخزن عمومی نمی‌شوند.")
    InfoCard("تنظیمات، گزارش‌های اخیر، خبرهای دریافت‌شده و وضعیت صفحه در حافظهٔ خصوصی گوشی ذخیره می‌شوند و با بستن و بازکردن برنامه باقی می‌مانند. پاک‌کردن داده‌های برنامه یا حذف آن، این نسخهٔ محلی را حذف می‌کند؛ برای نگه‌داری بلندمدت از داده‌ها نسخهٔ پشتیبان جداگانه داشته باش.")
    Text("دادهٔ بازار بدون API Key", style = MaterialTheme.typography.titleMedium)
    InfoCard("قیمت و تاریخچهٔ بازار از endpointهای عمومی نوبیتکس و TSETMC دریافت می‌شود. برای نوبیتکس و بورس ایران هیچ API Key لازم نیست؛ این بخش فقط داده می‌خواند و سفارش ثبت نمی‌کند.")
    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        TextButton(onClick = { onOpenUrl("https://apidocs.nobitex.ir/") }, modifier = Modifier.weight(1f)) { Text("راهنمای API نوبیتکس") }
        TextButton(onClick = { onOpenUrl("https://www.tsetmc.com/") }, modifier = Modifier.weight(1f)) { Text("سایت TSETMC") }
    }
    OutlinedButton(onClick = onMarketCheck, enabled = !busy, modifier = Modifier.fillMaxWidth()) {
        Text("بررسی زندهٔ نوبیتکس و بورس ایران")
    }
    if (marketSources.isNotBlank()) MarketSourcesPanel(marketSources)
    Text("خبرها هم بدون کلید فعال‌اند", style = MaterialTheme.typography.titleMedium)
    InfoCard("هدف خبرخوان پوشش شش ناشر است: IRNA، ISNA و Tasnim در ایران؛ CoinDesk، Mining.com و Kitco News در منابع بین‌المللی. هر بار تعداد خبر و وضعیت هر ناشر نمایش داده می‌شود.")
    Divider()
    Text("هوش مصنوعی اختیاری است", style = MaterialTheme.typography.titleMedium)
    InfoCard("موتور تحلیل تکنیکال و بررسی داده‌ها روی خود گوشی اجرا می‌شود. کلیدهای هوش مصنوعی فقط برای نظر دوم مستقل استفاده می‌شوند؛ Firecrawl فقط جست‌وجو و پژوهش وب را اضافه می‌کند. خالی بودن این کلیدها نباید تحلیل محلی را متوقف کند.")
    Text("زنجیرهٔ هوش مصنوعی دوم", style = MaterialTheme.typography.titleMedium)
    InfoCard("ترتیب جایگزینی: Gemini ← Grok / xAI ← Cloudflare Workers AI ← OpenRouter. هر سرویسی که کلیدش تنظیم شده باشد در زنجیره امتحان می‌شود.")
    SecretField("Google Gemini API Key", gemini, setGemini, showGemini, setShowGemini)
    TextButton(onClick = { onOpenUrl("https://aistudio.google.com/app/apikey") }) { Text("دریافت کلید Gemini از Google AI Studio ↗") }
    SecretField("xAI / Grok API Key", xai, setXai, showXai, setShowXai)
    TextButton(onClick = { onOpenUrl("https://console.x.ai/") }) { Text("دریافت کلید xAI / Grok ↗") }
    SecretField("Cloudflare API Token", cloudflareToken, setCloudflareToken, showCloudflare, setShowCloudflare)
    OutlinedTextField(value = cloudflareAccount, onValueChange = setCloudflareAccount,
        label = { Text("Cloudflare Account ID") }, singleLine = true, modifier = Modifier.fillMaxWidth())
    TextButton(onClick = { onOpenUrl("https://developers.cloudflare.com/workers-ai/get-started/rest-api/") }) { Text("راهنمای دریافت Token و Account ID کلادفلر ↗") }
    SecretField("OpenRouter API Key", openrouter, setOpenrouter, showOpenrouter, setShowOpenrouter)
    TextButton(onClick = { onOpenUrl("https://openrouter.ai/settings/keys") }) { Text("دریافت کلید OpenRouter ↗") }
    Divider()
    Text("جست‌وجوی عمومی وب با Firecrawl", style = MaterialTheme.typography.titleMedium)
    InfoCard("Firecrawl در صورت ذخیره‌شدن کلید و فعال‌بودن گزینهٔ خبر، برای هر دارایی جست‌وجوی وب انجام می‌دهد؛ نتایج اقتصادیِ مرتبط پس از فیلتر به امتیاز وب موتور (۱۵٪ از سیگنال پژوهشی) می‌رسند. خبرهای RSS جداگانه امتیاز خبر (۲۵٪) را می‌سازند. بدون کلید Firecrawl، بخش نمودار و RSS همچنان کار می‌کند. مصرف اعتبار Firecrawl تابع پلن حساب است.")
    SecretField("Firecrawl API Key", firecrawl, setFirecrawl, showFirecrawl, setShowFirecrawl)
    TextButton(onClick = { onOpenUrl("https://www.firecrawl.dev/app/api-keys") }) { Text("دریافت کلید Firecrawl ↗") }
    Button(onClick = onSave, enabled = !busy, modifier = Modifier.fillMaxWidth()) { Text("ذخیرهٔ امن تنظیمات") }
    Divider()
    Text("وضعیت پیکربندی", style = MaterialTheme.typography.titleMedium)
    if (providerStatus.isNotBlank()) JsonPanel("سرویس‌های پیکربندی‌شده و منابع خبری", providerStatus)
    InfoCard("وجود API Key فقط یعنی کلید ذخیره شده؛ اتصال واقعی هنوز ثابت نشده است. آزمون زنجیره، همان مسیر استفاده‌شده در تحلیل را اجرا می‌کند: Gemini سپس xAI/Grok و در صورت نیاز Cloudflare و OpenRouter. این تست یک درخواست واقعی API می‌فرستد و ممکن است از سهمیهٔ سرویس استفاده کند.")
    InfoCard("کلیدهای Debug و Release در فضای رمز‌شدهٔ جداگانهٔ هر نصب ذخیره می‌شوند. اگر از نسخهٔ Debug به Release جابه‌جا شده‌ای و providerها تنظیم‌شده نیستند، کلید را در همین نصب دوباره وارد و ذخیره کن.")
    val hasAnyAiProvider = gemini.isNotBlank() || xai.isNotBlank() ||
        (cloudflareToken.isNotBlank() && cloudflareAccount.isNotBlank()) || openrouter.isNotBlank()
    ToggleRow("آزمون واقعی زنجیرهٔ هوش مصنوعی دوم", includeGemini, setIncludeGemini, enabled = hasAnyAiProvider)
    OutlinedTextField(value = timeout, onValueChange = setTimeout,
        label = { Text("Timeout تست اتصال (۳ تا ۱۵ ثانیه)") },
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number), modifier = Modifier.fillMaxWidth())
    Button(onClick = onRun, enabled = !busy && (timeout.toDoubleOrNull() ?: 0.0) in 3.0..15.0,
        modifier = Modifier.fillMaxWidth()) { Text("بررسی اتصال‌ها") }
    if (health.isNotBlank()) JsonPanel("نتیجهٔ تست اتصال", health)
    Divider(color = MaterialTheme.colorScheme.outline.copy(alpha = 0.45f))
    Text("Developed by mozafari", modifier = Modifier.fillMaxWidth(), textAlign = TextAlign.Center,
        style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
}

@Composable
private fun MarketSourcesPanel(raw: String) {
    val root = remember(raw) { try { JSONObject(raw) } catch (_: Exception) { JSONObject() } }
    val result = root.optJSONObject("result")
    if (result == null) {
        FriendlyJsonPanel("گزارش اتصال بازار", raw)
        return
    }
    val providers = result.optJSONArray("providers") ?: JSONArray()
    val quotes = result.optJSONArray("quotes") ?: JSONArray()
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline)
    ) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(9.dp)) {
            Text("وضعیت اتصال منابع بازار", style = MaterialTheme.typography.titleMedium,
                color = MaterialTheme.colorScheme.onSurface)
            for (index in 0 until providers.length()) {
                val provider = providers.optJSONObject(index) ?: continue
                val status = provider.optString("status")
                val statusLabel = when (status) {
                    "connected" -> "متصل"
                    "partial" -> "اتصال ناقص"
                    else -> "ناموفق"
                }
                Text(
                    provider.optString("name") + " · " + statusLabel + " · " +
                        provider.optInt("markets_ok") + "/" + provider.optInt("markets_total") + " بازار",
                    style = MaterialTheme.typography.bodyMedium,
                    color = if (status == "connected") MaterialTheme.colorScheme.primary
                            else MaterialTheme.colorScheme.error
                )
                val errors = provider.optJSONArray("errors") ?: JSONArray()
                for (errorIndex in 0 until minOf(errors.length(), 3)) {
                    Text(errors.optString(errorIndex), style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.error)
                }
            }
            Divider(color = MaterialTheme.colorScheme.outline)
            Text("آخرین قیمت‌های دریافت‌شده", style = MaterialTheme.typography.titleSmall,
                color = MaterialTheme.colorScheme.onSurface)
            if (quotes.length() == 0) {
                Text("قیمتی دریافت نشد؛ خطای منبع بالا را بررسی کن.", style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.error)
            }
            for (index in 0 until quotes.length()) {
                val quote = quotes.optJSONObject(index) ?: continue
                val price = quote.optDouble("price", Double.NaN)
                val priceText = if (price.isFinite()) String.format(java.util.Locale.US, "%,.2f", price) else "—"
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                    Column(Modifier.weight(1f)) {
                        Text(quote.optString("label"), style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurface)
                        Text(quote.optString("provider") + " · " + quote.optString("as_of"),
                            style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    Text(priceText + " " + quote.optString("unit"),
                        style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.primary)
                }
            }
            Text(result.optString("note"), style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

private fun JSONObject.safeText(key: String, fallback: String = ""): String {
    val value = opt(key)
    if (value == null || value == JSONObject.NULL) return fallback
    val text = value.toString().trim()
    return if (text.isEmpty() || text.equals("null", ignoreCase = true)) fallback else text
}

private fun newsAssetLabel(key: String): String = when (key) {
    "GOLD" -> "طلا"
    "SILVER" -> "نقره"
    "BTC" -> "بیت‌کوین"
    "ETH" -> "اتریوم"
    else -> key
}

private fun newsEventTypeLabel(key: String): String = when (key) {
    "rates" -> "نرخ بهره"
    "inflation" -> "تورم"
    "employment" -> "اشتغال"
    "geopolitics" -> "ریسک ژئوپلیتیک"
    "crypto_regulation" -> "مقررات رمزارز"
    "energy" -> "انرژی"
    "iran_fx" -> "ارز ایران"
    "precious_metals" -> "فلزات گران‌بها"
    else -> key
}

@Composable
private fun NewsIntelligenceCard(intelligence: JSONObject, asset: String) {
    val status = intelligence.safeText("status", "unavailable")
    val eventCount = intelligence.optInt("event_count")
    val articleCount = intelligence.optInt("article_count")
    val events = intelligence.optJSONArray("top_events") ?: JSONArray()
    val impacts = intelligence.optJSONObject("asset_impact") ?: JSONObject()
    val selectedAssets = when (asset) {
        "gold" -> listOf("GOLD")
        "silver" -> listOf("SILVER")
        "btc" -> listOf("BTC")
        "eth" -> listOf("ETH")
        "crypto" -> listOf("BTC", "ETH")
        else -> listOf("GOLD", "SILVER", "BTC", "ETH")
    }
    Card(
        Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(22.dp),
        colors = CardDefaults.cardColors(containerColor = Color(0xFF10231D)),
        border = BorderStroke(1.dp, Color(0xFF83C8AD).copy(alpha = 0.42f))
    ) {
        Column(Modifier.fillMaxWidth().padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(
                Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    Text(
                        "هوش رویدادهای خبری",
                        style = MaterialTheme.typography.titleMedium,
                        color = Color(0xFFE4F3E9)
                    )
                    Text(
                        "تجمیع تیترهای تکراری و بررسی نوع رویداد",
                        style = MaterialTheme.typography.labelSmall,
                        color = Color(0xFFB9D5C7)
                    )
                }
                Text(
                    if (status == "ok") eventCount.toString() + " رویداد"
                    else "تحلیل در دسترس نیست",
                    style = MaterialTheme.typography.labelMedium,
                    color = Color(0xFFA9E3C7)
                )
            }
            if (status != "ok" || events.length() == 0) {
                Text(
                    intelligence.safeText("error").ifBlank {
                        "برای این فیلتر رویداد قابل‌تجمیعی شناسایی نشد."
                    },
                    style = MaterialTheme.typography.bodySmall,
                    color = Color(0xFFD5E0D9)
                )
            } else {
                Text(
                    articleCount.toString() + " تیتر به " + eventCount.toString() +
                        " رویداد گروه‌بندی شد؛ تکرار یک خبر از چند ناشر به‌عنوان چند رویداد مستقل شمرده نمی‌شود.",
                    style = MaterialTheme.typography.bodySmall,
                    color = Color(0xFFD5E0D9)
                )
                Text(
                    "اثر موضوعی تخمینی روی دارایی‌ها",
                    style = MaterialTheme.typography.titleSmall,
                    color = Color(0xFFE4F3E9)
                )
                if (asset == "usd") {
                    Text(
                        "برای فیلتر دلار، این نما اثر رویدادهای کلان بر طلا، نقره، بیت‌کوین و اتریوم را نشان می‌دهد؛ امتیاز مستقیم و کالیبره‌شدهٔ DXY نیست.",
                        style = MaterialTheme.typography.labelSmall,
                        color = Color(0xFFB9D5C7)
                    )
                }
                for (key in selectedAssets) {
                    val value = impacts.optDouble(key, Double.NaN)
                    if (!value.isFinite()) continue
                    val magnitude = kotlin.math.abs(value).toFloat().coerceIn(0f, 1f)
                    val direction = when {
                        value >= 0.12 -> "هم‌جهت مثبت"
                        value <= -0.12 -> "هم‌جهت منفی"
                        else -> "خنثی / ضعیف"
                    }
                    Row(
                        Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        Column(
                            Modifier.weight(1f),
                            verticalArrangement = Arrangement.spacedBy(4.dp)
                        ) {
                            Text(
                                newsAssetLabel(key),
                                style = MaterialTheme.typography.bodyMedium,
                                color = Color(0xFFF0F5F1)
                            )
                            LinearProgressIndicator(
                                progress = magnitude,
                                modifier = Modifier.fillMaxWidth().height(5.dp),
                                color = if (value >= 0) Color(0xFF83D5AD) else Color(0xFFE7A09A),
                                trackColor = Color(0xFF345046)
                            )
                        }
                        Column(horizontalAlignment = Alignment.End) {
                            Text(
                                String.format(java.util.Locale.US, "%+.2f", value),
                                style = MaterialTheme.typography.labelLarge,
                                color = if (value >= 0) Color(0xFF9DE0BA) else Color(0xFFF2A6A0)
                            )
                            Text(
                                direction,
                                style = MaterialTheme.typography.labelSmall,
                                color = Color(0xFFC5D9CE)
                            )
                        }
                    }
                }
                Divider(color = Color(0xFF426353))
                Text(
                    "رویدادهای اثرگذار",
                    style = MaterialTheme.typography.titleSmall,
                    color = Color(0xFFE4F3E9)
                )
                for (index in 0 until minOf(events.length(), 3)) {
                    val event = events.optJSONObject(index) ?: continue
                    val headlines = event.optJSONArray("headlines") ?: JSONArray()
                    val headline = headlines.optJSONObject(0)?.safeText("title").orEmpty()
                    val types = event.optJSONArray("event_types") ?: JSONArray()
                    val labels = mutableListOf<String>()
                    for (typeIndex in 0 until types.length()) {
                        labels.add(newsEventTypeLabel(types.optString(typeIndex)))
                    }
                    val eventTypeLabel = labels.joinToString(" · ")
                    val eventArticleCount = event.optInt("article_count")
                    val uniquePublisherCount = event.optInt("unique_sources")
                    Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
                        Text(
                            headline.ifBlank { eventTypeLabel },
                            style = MaterialTheme.typography.bodySmall,
                            color = Color(0xFFF0F5F1)
                        )
                        Text(
                            eventTypeLabel + "  |  " + eventArticleCount.toString() +
                                " تیتر · " + uniquePublisherCount.toString() + " ناشر",
                            style = MaterialTheme.typography.labelSmall,
                            color = Color(0xFFB9D5C7)
                        )
                    }
                    if (index < minOf(events.length(), 3) - 1) {
                        Divider(color = Color(0xFF345046))
                    }
                }
            }
            Text(
                intelligence.safeText("warning").ifBlank {
                    "این برآورد قاعده‌محور و آزمایشی است؛ احتمال سود، پیش‌بینی قیمت یا مجوز معامله نیست."
                },
                style = MaterialTheme.typography.labelSmall,
                color = Color(0xFFE6D3A9)
            )
        }
    }
}

@Composable
private fun NewsPage(
    asset: String, setAsset: (String) -> Unit, raw: String, busy: Boolean,
    onLoad: () -> Unit, onOpenUrl: (String) -> Unit
) {
    var showDiagnostics by remember(raw) { mutableStateOf(false) }
    var showAllNews by remember(raw) { mutableStateOf(false) }
    Text("اخبار اقتصادی بازار", style = MaterialTheme.typography.headlineSmall)
    InfoCard("خبرهای ایران و منابع بین‌المللی جمع‌آوری و از نظر ارتباط با دارایی و زمان انتشار بررسی می‌شوند. وضعیت اتصال هر ناشر در انتهای همین صفحه قابل مشاهده است.")
    Row(
        Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
        horizontalArrangement = Arrangement.spacedBy(6.dp)
    ) {
        FilterChip(selected = asset == "all", onClick = { setAsset("all") }, label = { Text("همه") })
        FilterChip(selected = asset == "gold", onClick = { setAsset("gold") }, label = { Text("طلا") })
        FilterChip(selected = asset == "silver", onClick = { setAsset("silver") }, label = { Text("نقره") })
        FilterChip(selected = asset == "btc", onClick = { setAsset("btc") }, label = { Text("بیت‌کوین") })
        FilterChip(selected = asset == "eth", onClick = { setAsset("eth") }, label = { Text("اتریوم") })
        FilterChip(selected = asset == "crypto", onClick = { setAsset("crypto") }, label = { Text("کریپتو") })
        FilterChip(selected = asset == "usd", onClick = { setAsset("usd") }, label = { Text("دلار") })
    }
    Button(onClick = onLoad, enabled = !busy, modifier = Modifier.fillMaxWidth()) { Text("دریافت خبرهای تازه") }
    if (raw.isBlank()) {
        InfoCard("هنوز خبری بارگیری نشده است.")
    } else {
        val payload = remember(raw) {
            try { JSONObject(raw).optJSONObject("result") ?: JSONObject() }
            catch (_: Exception) { JSONObject() }
        }
        val articles = payload.optJSONArray("articles") ?: JSONArray()
        val configuredIran = payload.optJSONArray("configured_iran_sources")?.length() ?: 3
        val configuredGlobal = payload.optJSONArray("configured_global_sources")?.length() ?: 3
        val message = payload.safeText("message")

        Text("${payload.optInt("count", articles.length())} خبر", style = MaterialTheme.typography.titleMedium)
        Text(
            "پوشش ناشران · ایران: ${payload.optInt("iranian_sources_present", 0)}/$configuredIran  |  بین‌المللی: ${payload.optInt("international_sources_present", 0)}/$configuredGlobal",
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.primary
        )
        if (message.isNotBlank()) {
            Text(message, style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        val intelligence = payload.optJSONObject("intelligence") ?: JSONObject()
        NewsIntelligenceCard(intelligence, asset)

        // Headlines are deliberately shown before provider diagnostics. A long
        // Firecrawl timeout must never push successfully received RSS articles
        // below a wall of technical status text.
        val visibleArticleCount = if (showAllNews) articles.length() else minOf(8, articles.length())
        for (i in 0 until visibleArticleCount) {
            val item = articles.optJSONObject(i) ?: continue
            val imageUrl = item.safeText("image_url")
            val title = item.safeText("title", "عنوان خبر در دسترس نیست")
            val source = item.safeText("source", "منبع خبری")
            val publishedAt = item.safeText("published_at", "زمان انتشار نامشخص")
            val description = item.safeText("description")
            val url = item.safeText("url")
            Card(
                Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(20.dp),
                colors = CardDefaults.cardColors(containerColor = Color(0xFF1A2921)),
                border = BorderStroke(1.dp, Brush.linearGradient(listOf(
                    Color.White.copy(alpha = 0.22f),
                    Color(0x555FD4C5),
                    Color.White.copy(alpha = 0.05f)
                )))
            ) {
                Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    if (imageUrl.startsWith("https://") || imageUrl.startsWith("http://")) {
                        AsyncImage(
                            model = imageUrl,
                            contentDescription = title,
                            modifier = Modifier.fillMaxWidth().height(176.dp).clip(RoundedCornerShape(12.dp)),
                            contentScale = ContentScale.Crop
                        )
                    }
                    Text(title, style = MaterialTheme.typography.titleSmall)
                    Text("$source · $publishedAt",
                        style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.primary)
                    if (description.isNotBlank()) Text(description, style = MaterialTheme.typography.bodySmall)
                    TextButton(onClick = { onOpenUrl(url) }, enabled = url.startsWith("http")) {
                        Text("بازکردن منبع اصلی")
                    }
                }
            }
        }

        if (articles.length() > 8) {
            TextButton(onClick = { showAllNews = !showAllNews }, modifier = Modifier.fillMaxWidth()) {
                Text(if (showAllNews) "نمایش کمتر" else "نمایش " + (articles.length() - 8) + " خبر دیگر")
            }
        }

        if (articles.length() == 0) {
            InfoCard(message.ifBlank { "برای این فیلتر خبر مرتبطی دریافت نشد. جزئیات اتصال منابع را بررسی کن." })
        } else if (articles.length() < 2) {
            InfoCard("تعداد خبرهای مرتبط کمتر از حداقل لازم برای تحلیل جهت‌دار است. خبر موجود نمایش داده می‌شود، اما موتور تحلیل عامل خبر را با وزن صفر کنار می‌گذارد.")
        }

        val sourceStatus = payload.optJSONArray("source_status") ?: JSONArray()
        if (sourceStatus.length() > 0) {
            TextButton(
                onClick = { showDiagnostics = !showDiagnostics },
                modifier = Modifier.fillMaxWidth()
            ) {
                Text(if (showDiagnostics) "بستن جزئیات اتصال منابع" else "نمایش جزئیات اتصال ${sourceStatus.length()} منبع")
            }
            if (showDiagnostics) {
                val sourceCounts = payload.optJSONObject("source_counts") ?: JSONObject()
                val sourceLabels = mutableListOf<String>()
                val countKeys = sourceCounts.keys()
                while (countKeys.hasNext()) sourceLabels.add(countKeys.next())
                if (sourceLabels.isNotEmpty()) {
                    Text(
                        sourceLabels.joinToString("  ·  ") { "$it: ${sourceCounts.optInt(it, 0)}" } +
                            "  ·  Firecrawl: ${payload.optInt("firecrawl_count", 0)}",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
                val missingPublishers = payload.optJSONArray("missing_publishers") ?: JSONArray()
                if (missingPublishers.length() > 0) {
                    InfoCard("ناشرانی که در این نوبت خبر مرتبطی برنگرداندند: " +
                        (0 until missingPublishers.length()).joinToString("، ") { missingPublishers.optString(it) })
                }
                Card(
                    Modifier.fillMaxWidth(),
                    colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant)
                ) {
                    Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        for (index in 0 until sourceStatus.length()) {
                            val status = sourceStatus.optJSONObject(index) ?: continue
                            val statusCode = status.safeText("status", "failed")
                            val statusLabel = when (statusCode) {
                                "connected" -> "دریافت شد"
                                "empty" -> "اتصال برقرار بود؛ خبر مرتبطی پیدا نشد"
                                "partial" -> "دریافت ناقص"
                                "not_configured" -> "کلید اختیاری تنظیم نشده"
                                "deferred" -> "در نوبت بعدی جست‌وجو"
                                else -> "خطا در دریافت"
                            }
                            val statusColor = when (statusCode) {
                                "connected" -> MaterialTheme.colorScheme.primary
                                "failed" -> MaterialTheme.colorScheme.error
                                "partial" -> MaterialTheme.colorScheme.tertiary
                                else -> MaterialTheme.colorScheme.onSurfaceVariant
                            }
                            Text(
                                status.safeText("publisher", "منبع خبری") + " · $statusLabel" +
                                    " · " + status.optInt("count") + " خبر",
                                style = MaterialTheme.typography.labelSmall,
                                color = statusColor
                            )
                            val query = status.safeText("query")
                            if (query.isNotBlank()) {
                                Text("جست‌وجو: $query", style = MaterialTheme.typography.labelSmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                            val statusError = status.safeText("error")
                            if (statusError.isNotBlank()) {
                                Text(statusError, style = MaterialTheme.typography.labelSmall,
                                    color = if (statusCode == "failed") MaterialTheme.colorScheme.error
                                            else MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun WebPage(
    query: String, setQuery: (String) -> Unit, raw: String, busy: Boolean,
    onSearch: () -> Unit, onOpenUrl: (String) -> Unit
) {
    Text("جست‌وجوی وب", style = MaterialTheme.typography.headlineSmall)
    InfoCard("Firecrawl برای جست‌وجو و خواندن محتوای صفحه‌ها استفاده می‌شود. کلید Firecrawl را در تنظیمات وارد کن؛ هر درخواست ممکن است از اعتبار حساب استفاده کند.")
    OutlinedTextField(value = query, onValueChange = setQuery, label = { Text("موضوع پژوهش") }, modifier = Modifier.fillMaxWidth(), minLines = 2)
    Button(onClick = onSearch, enabled = !busy && query.trim().length >= 2, modifier = Modifier.fillMaxWidth()) { Text("جست‌وجو در وب") }
    if (raw.isBlank()) InfoCard("موضوع موردنظر را بنویس و جست‌وجو را اجرا کن.") else {
        val payload = remember(raw) { try { JSONObject(raw).optJSONObject("result") ?: JSONObject() } catch (_: Exception) { JSONObject() } }
        val results = payload.optJSONArray("results") ?: JSONArray()
        Text("${payload.optInt("count", results.length())} نتیجه", style = MaterialTheme.typography.titleMedium)
        for (i in 0 until results.length()) {
            val item = results.optJSONObject(i) ?: continue
            Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(14.dp)) {
                Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text(item.optString("title", "بدون عنوان"), style = MaterialTheme.typography.titleSmall)
                    Text(item.optString("source", "وب"), style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.primary)
                    if (item.optString("description").isNotBlank()) Text(item.optString("description"), style = MaterialTheme.typography.bodySmall)
                    if (item.optString("content_preview").isNotBlank()) Text(item.optString("content_preview").take(600), style = MaterialTheme.typography.bodySmall)
                    TextButton(onClick = { onOpenUrl(item.optString("url")) }, enabled = item.optString("url").startsWith("http")) { Text("بازکردن صفحه") }
                }
            }
        }
        if (results.length() == 0) FriendlyJsonPanel("پیام جست‌وجوی وب", raw)
    }
}

@Composable
private fun UpdatesPage(
    raw: String, busy: Boolean, isDebugInstall: Boolean, installedVersion: String,
    onCheck: () -> Unit, onOpenUrl: (String) -> Unit
) {
    Text("به‌روزرسانی برنامه", style = MaterialTheme.typography.headlineSmall)
    InfoCard(
        "نسخهٔ نصب‌شده: $installedVersion · نوع ساخت: " +
            if (isDebugInstall) "آزمایشی (Debug)" else "پایدار (Release امضاشده)"
    )
    Button(onClick = onCheck, enabled = !busy, modifier = Modifier.fillMaxWidth()) {
        Text(if (busy) "در حال بررسی…" else "بررسی نسخهٔ جدید")
    }
    if (raw.isBlank()) {
        InfoCard("برای دریافت وضعیت نسخه، دکمهٔ بررسی را بزن.")
    } else {
        val root = remember(raw) { try { JSONObject(raw) } catch (_: Exception) { JSONObject() } }
        val result = remember(raw) { root.optJSONObject("result") ?: JSONObject() }
        val current = result.optString("current_version", installedVersion)
        val latest = result.optString("latest_version", result.optString("tag", ""))
        val updateAvailable = result.optBoolean("update_available", false)
        val available = result.optBoolean("available", false)
        val checkStatus = result.optString("check_status", "ok")
        if (checkStatus == "failed") {
            Text(
                "خطا در بررسی نسخه: " + result.optString("error_message", "اتصال به مخزن نسخه‌ها برقرار نشد."),
                color = MaterialTheme.colorScheme.error,
                style = MaterialTheme.typography.bodySmall
            )
        } else if (checkStatus == "fallback") {
            Text(
                "وضعیت نسخه از صفحهٔ انتشار GitHub بازیابی شد.",
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                style = MaterialTheme.typography.labelSmall
            )
        }
        Text(
            if (latest.isNotBlank()) "آخرین نسخهٔ پایدار: $latest" else "وضعیت انتشار",
            style = MaterialTheme.typography.titleMedium
        )
        Text(result.optString("message", root.optString("error", "وضعیت به‌روزرسانی مشخص نیست.")),
            style = MaterialTheme.typography.bodyMedium)
        if (current.isNotBlank()) Text("نسخهٔ روی دستگاه: $current", style = MaterialTheme.typography.labelSmall)
        if (result.optString("published_at").isNotBlank()) {
            Text("تاریخ انتشار: ${result.optString("published_at")}", style = MaterialTheme.typography.labelSmall)
        }
        val apk = result.optString("apk_url")
        if (available && updateAvailable && apk.startsWith("https://")) {
            Button(onClick = { onOpenUrl(apk) }, modifier = Modifier.fillMaxWidth()) {
                Text("دریافت و نصب نسخهٔ جدید")
            }
        } else if (available && !updateAvailable && latest == current) {
            InfoCard("همین آخرین نسخهٔ پایدار منتشرشده روی دستگاه نصب است.")
        } else if (available && !updateAvailable && latest.isNotBlank()) {
            InfoCard("نسخهٔ نصب‌شده از آخرین Release موجود جدیدتر است؛ نسخهٔ قدیمی‌تر برای نصب پیشنهاد نمی‌شود.")
        } else if (latest.isBlank()) {
            InfoCard("فقط Releaseهای پایدار و دارای APK در این بخش نمایش داده می‌شوند؛ بیلدهای آزمایشی Actions به‌روزرسانی رسمی محسوب نمی‌شوند.")
        }
        val release = result.optString("release_url")
        if (release.startsWith("https://")) {
            TextButton(onClick = { onOpenUrl(release) }) { Text("مشاهده توضیحات نسخه") }
        }
    }
    InfoCard(
        if (isDebugInstall)
            "این نصب آزمایشی فضای دادهٔ جداگانه دارد. برای حفظ تنظیمات، نسخهٔ پایدار Release را با امضای رسمی NOVA نصب کن."
        else
            "به‌روزرسانی Release با شناسهٔ برنامه و گواهی امضای ثابت NOVA انجام می‌شود؛ پیش از نصب نسخهٔ جدید، برنامهٔ فعلی را حذف نکن."
    )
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
    Text("راهنمای کامل استفاده و خواندن گزارش", style = MaterialTheme.typography.titleLarge)
    Text("شروع سریع", style = MaterialTheme.typography.titleMedium, color = MaterialTheme.colorScheme.primary)
    InfoCard("از نوار پایین وارد «امکانات» شو تا همهٔ بخش‌ها را ببینی. ابتدا تنظیمات و سلامت اتصال‌ها را بررسی کن؛ سپس از خانه یا صفحهٔ تحلیل، تحلیل یکپارچهٔ چهار دارایی را اجرا کن. تحلیل پیش‌فرض با providerهای واقعی است و دمو فقط برای آزمون رابط و موتور استفاده می‌شود.")
    Text("معنی اعداد و تصمیم‌ها", style = MaterialTheme.typography.titleMedium, color = MaterialTheme.colorScheme.primary)
    InfoCard("امتیاز عوامل یک امتیاز جهت‌دارِ ترکیبی است و احتمال موفقیت نیست. فقط وقتی مدل احتمال جداگانه وضعیت «کالیبره‌شده» دارد، P(up) را به‌عنوان احتمال کالیبره ببین. اطمینان شواهد، قدرت سیگنال و کیفیت مدل سه شاخص متفاوت‌اند و نباید با هم یکی گرفته شوند.")
    InfoCard("در بخش افق‌ها، کوتاه‌مدت، میان‌مدت و بلندمدت جداگانه نمایش داده می‌شوند. تعداد نمونه‌های OOS یعنی داده‌های خارج از نمونهٔ آموزش؛ AUC و Brier معیارهای ارزیابی‌اند، نه درصد سود آینده. اگر مدل یا نمونهٔ کافی نباشد، NOVA باید آن را «در دسترس نیست» اعلام کند، نه اینکه عدد فرضی بسازد.")
    InfoCard("در «تجزیهٔ عوامل»، امتیاز هر عامل جهت اثر آن، وزن اهمیتش و سهم وزنی آن در امتیاز نهایی را نشان می‌دهد. جزئیات فنی مانند EMA، شیب روند، نسبت حجم، نوسان و اطلاعات خبر از دکمهٔ جزئیات همان عامل باز می‌شود.")
    Text("کیفیت داده و گیت‌های توقف", style = MaterialTheme.typography.titleMedium, color = MaterialTheme.colorScheme.primary)
    InfoCard("کیفیت داده، تازگی منبع و زمان آخرین کندل را کنار نام منبع ببین. برای BTC و ETH، دو مظنهٔ تتر و تومان و زمینهٔ بین‌بازاری در گزارش می‌آید. نبود دارایی، خبر اجباری، دفتر سفارش یا شواهد لازم، نتیجه را به NO_TRADE تبدیل می‌کند. نوسان بسیار غیرعادی نیز گیت مستقل توقف دارد.")
    InfoCard("NO_TRADE یا «فعلاً تصمیمی صادر نشد» به معنی خرید یا فروش نیست؛ برنامه دلیل‌های توقف را نمایش می‌دهد. ابتدا منبع و علت را بررسی کن، نه اینکه از روی امتیاز خام نتیجهٔ قطعی بگیری.")
    Text("ابزارهای دیگر", style = MaterialTheme.typography.titleMedium, color = MaterialTheme.colorScheme.primary)
    InfoCard("مرکز امکانات شامل خبرخوان، جست‌وجوی وب، بک‌تست، دفتر و چرخهٔ یادگیری، مدل‌ها، پیپر، تنظیمات، به‌روزرسانی و راهنماست. نتایج بک‌تست تاریخی‌اند و تضمین عملکرد آینده نیستند. ثبت نتیجه و اجرای یادگیری فقط با اقدام صریح انجام می‌شود.")
    InfoCard("NOVA یک ابزار پژوهشی محلی و فقط‌خواندنی است؛ هیچ سفارش واقعی به صرافی یا کارگزاری ارسال نمی‌کند. اجرای تحلیل زنده به اینترنت و دسترس‌پذیری providerها نیاز دارد. کلیدهای API در فضای خصوصی و رمزگذاری‌شدهٔ گوشی نگهداری می‌شوند؛ آن‌ها را در مخزن عمومی منتشر نکن.")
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
    Card(
        modifier = modifier,
        shape = RoundedCornerShape(15.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline)
    ) {
        Column(
            Modifier.fillMaxWidth().padding(12.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp)
        ) {
            Text(label, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Text(value, style = MaterialTheme.typography.titleMedium, color = MaterialTheme.colorScheme.primary,
                fontWeight = androidx.compose.ui.text.font.FontWeight.SemiBold)
        }
    }
}

@Composable
private fun InfoCard(text: String) {
    Card(
        Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(15.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline)
    ) {
        Text(
            text,
            Modifier.fillMaxWidth().padding(13.dp),
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurface
        )
    }
}

private val FRIENDLY_FIELDS = mapOf(
    "symbol" to "دارایی", "price" to "آخرین قیمت", "score" to "امتیاز جهت بازار",
    "recommendation" to "جهت پژوهشی", "factor_recommendation" to "جمع‌بندی عوامل",
    "probability_up" to "احتمال برآوردی صعود", "volatility_context" to "وضعیت نوسان", "volatility_ratio" to "نسبت نوسان", "risk_status" to "سطح ریسک نوسان", "weighted_contribution_pct" to "سهم از امتیاز نهایی", "selection_auc" to "AUC انتخاب", "selection_brier" to "امتیاز Brier", "oos_samples" to "نمونه‌های خارج‌از‌نمونه", "calibrated" to "کالیبره‌شده", "expected_net_return_pct" to "بازده خالص مورد انتظار", "probability_status" to "وضعیت مدل احتمال",
    "confidence_pct" to "میزان اطمینان تحلیل‌گر", "horizon" to "افق زمانی",
    "data_quality" to "کیفیت داده", "regime" to "وضعیت بازار", "as_of" to "زمان تحلیل",
    "generated_at" to "زمان تولید گزارش", "source" to "منبع", "summary" to "خلاصه",
    "note" to "توضیح", "message" to "پیام", "error" to "خطا", "status" to "وضعیت",
    "state" to "وضعیت", "provider" to "سرویس", "provider_label" to "نام سرویس",
    "configured" to "کلید تنظیم شده", "ready_count" to "تعداد سرویس آماده",
    "firecrawl_configured" to "Firecrawl آماده", "news_sources" to "منابع خبری",
    "risk_gate" to "کنترل ریسک", "decision_gate" to "دروازه تصمیم", "final_decision" to "جمع‌بندی نهایی",
    "label" to "نتیجه", "reasoning" to "دلیل", "reasons" to "دلایل", "attempts" to "تلاش‌های سرویس جایگزین",
    "assets" to "دارایی‌ها", "asset_count" to "تعداد دارایی‌ها", "complete_watchlist" to "کامل بودن فهرست",
    "articles" to "خبرها", "count" to "تعداد", "title" to "عنوان", "description" to "خلاصه خبر",
    "events" to "رویدادها", "event" to "نوع فعالیت", "query" to "عبارت جست‌وجو",
    "background_state" to "وضعیت پس‌زمینه", "market_sessions" to "وضعیت بازارها",
    "stage" to "مرحله", "completed_at" to "زمان پایان", "started_at" to "زمان شروع",
    "notifications_sent" to "اعلان‌های ارسال‌شده", "firecrawl_count" to "خبرهای Firecrawl",
    "crypto_btc_eth" to "بازار بیت‌کوین و اتریوم",
    "iran_gold_fund" to "بازار صندوق عیار",
    "iran_silver_fund" to "بازار صندوق سیلور",
    "is_open" to "بازار اکنون باز است", "is_trading_day" to "روز معاملاتی",
    "session" to "وضعیت نشست", "local_time" to "ساعت محلی بازار",
    "local_weekday" to "روز هفته", "timezone" to "منطقه زمانی",
    "hours_are_approximate" to "ساعت‌ها تقریبی هستند",
    "intraday_hours_local" to "ساعت معامله در منطقه زمانی بازار",
    "pre_open" to "پیش‌گشایش", "open" to "شروع", "close" to "پایان",
    "published_at" to "زمان انتشار", "url" to "پیوند منبع", "content_preview" to "بخشی از متن صفحه",
    "data_mode" to "نوع داده", "is_synthetic" to "داده آزمایشی", "recorded" to "در دفتر ثبت شده",
    "trades" to "معاملات شبیه‌سازی‌شده", "results" to "نتایج", "total_entries" to "تعداد رکوردها",
    "resolved" to "نتایج ثبت‌شده", "journal_entries" to "تعداد ثبت‌ها", "resolved_entries" to "نتایج ارزیابی‌شده",
    "champion_manifests" to "مدل‌های منتخب", "mode" to "حالت اجرا", "paper_only" to "فقط شبیه‌سازی",
    "read_only" to "فقط خواندنی", "key_evidence" to "شواهد موافق", "contradicting_evidence" to "شواهد مخالف",
    "factors" to "عوامل تحلیل", "detail" to "شرح عامل", "weight" to "وزن عامل", "available" to "در دسترس",
    "tag" to "نسخه", "name" to "نام", "release_url" to "صفحه انتشار", "apk_url" to "پیوند APK"
)

private fun humanLabel(key: String): String =
    FRIENDLY_FIELDS[key.substringAfterLast(".")] ?: key.substringAfterLast(".").replace("_", " ")

private fun humanValue(value: Any?): String {
    if (value == null || value == JSONObject.NULL) return "در دسترس نیست"
    return when (value.toString().uppercase()) {
        "BUY" -> "تمایل پژوهشی به صعود"
        "SELL" -> "تمایل پژوهشی به نزول"
        "HOLD" -> "خنثی / نیاز به بررسی بیشتر"
        "NO_TRADE" -> "فعلاً تصمیمی صادر نشد"
        "TRUE" -> "بله"
        "FALSE" -> "خیر"
        "LIVE_PROVIDER_DATA" -> "داده از منابع زنده"
        "SYNTHETIC_DEMO" -> "دموی مصنوعی"
        "CALIBRATED" -> "کالیبره‌شده"
        "UNCALIBRATED" -> "کالیبره‌نشده"
        "PAPER" -> "فقط شبیه‌سازی"
        "SUCCESS" -> "موفق"
        "FAILED" -> "ناموفق"
        "SKIPPED" -> "رد شده"
        "UNKNOWN" -> "نامشخص"
        "AVAILABLE" -> "در دسترس"
        "UNAVAILABLE" -> "در دسترس نیست"
        else -> value.toString()
    }
}

private fun flattenFriendly(value: Any?, prefix: String, depth: Int, rows: MutableList<Pair<String, String>>) {
    if (rows.size >= 100) return
    when (value) {
        is JSONObject -> {
            val keys = value.keys()
            while (keys.hasNext() && rows.size < 100) {
                val key = keys.next()
                if (key.startsWith("_") || key in setOf("state_dir", "traceback", "raw", "debug")) continue
                val child = value.opt(key)
                val path = if (prefix.isBlank()) key else "$prefix.$key"
                if (child is JSONObject || child is JSONArray) {
                    if (depth < 3) flattenFriendly(child, path, depth + 1, rows)
                    else rows.add(humanLabel(path) to if (child is JSONArray) "تعداد: ${child.length()}" else "جزئیات بیشتر")
                } else rows.add(humanLabel(path) to humanValue(child))
            }
        }
        is JSONArray -> {
            for (index in 0 until minOf(value.length(), 10)) {
                val child = value.opt(index)
                val label = "${humanLabel(prefix)} · ${index + 1}"
                if (child is JSONObject || child is JSONArray) flattenFriendly(child, label, depth + 1, rows)
                else rows.add(label to humanValue(child))
            }
            if (value.length() > 10 && rows.size < 36) rows.add(humanLabel(prefix) to "${value.length() - 10} مورد دیگر")
        }
        else -> rows.add(humanLabel(prefix) to humanValue(value))
    }
}

@Composable
private fun FriendlyJsonPanel(title: String, raw: String) {
    val rows = remember(raw) {
        val output = mutableListOf<Pair<String, String>>()
        try {
            val trimmed = raw.trim()
            when {
                trimmed.startsWith("{") -> flattenFriendly(JSONObject(trimmed), "", 0, output)
                trimmed.startsWith("[") -> flattenFriendly(JSONArray(trimmed), "جزئیات", 0, output)
                else -> output.add("نتیجه" to raw.take(800))
            }
        } catch (_: Exception) {
            output.add("پیام" to "پاسخ در قالب قابل نمایش نبود.")
        }
        output
    }
    Card(
        Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline)
    ) {
        Column(
            Modifier.fillMaxWidth()
                .padding(13.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            Text(title, style = MaterialTheme.typography.titleMedium)
            if (rows.isEmpty()) Text("اطلاعاتی برای نمایش ثبت نشده است.", style = MaterialTheme.typography.bodySmall)
            rows.forEach { (label, value) ->
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.Top) {
                    Text(label, Modifier.weight(0.42f), style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.primary)
                    Text(value, Modifier.weight(0.58f), style = MaterialTheme.typography.bodySmall)
                }
            }
        }
    }
}

@Composable
private fun JsonPanel(title: String, raw: String) = FriendlyJsonPanel(title, raw)

internal object SecretVault {
    private const val PREFS = "nova_secure_settings"
    private const val ALIAS = "nova.android.settings.aesgcm.v1"

    private fun secretKey(): javax.crypto.SecretKey {
        val keyStore = java.security.KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        val old = keyStore.getKey(ALIAS, null) as? javax.crypto.SecretKey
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
