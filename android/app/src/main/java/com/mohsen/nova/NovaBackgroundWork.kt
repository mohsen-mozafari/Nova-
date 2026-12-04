package com.mohsen.nova

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.util.Calendar
import java.util.concurrent.TimeUnit

internal object NovaSignalQuietHours {
    fun isQuietHour(hourOfDay: Int): Boolean {
        require(hourOfDay in 0..23)
        return hourOfDay >= 23 || hourOfDay < 8
    }

    fun isQuietNow(): Boolean =
        isQuietHour(Calendar.getInstance().get(Calendar.HOUR_OF_DAY))
}

internal object NovaBackgroundScheduler {
    const val PREFS = "nova_local_ui_state"
    const val ENABLED_KEY = "background_enabled"
    private const val PERIODIC_NAME = "nova_background_market_research_v1"
    private const val INTERVAL_MINUTES = 15L

    fun enable(context: Context) {
        val constraints = Constraints.Builder()
            .setRequiredNetworkType(NetworkType.CONNECTED)
            .setRequiresBatteryNotLow(true)
            .build()
        val request = PeriodicWorkRequestBuilder<NovaBackgroundWorker>(
            INTERVAL_MINUTES, TimeUnit.MINUTES
        )
            .setConstraints(constraints)
            .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS)
            .addTag(PERIODIC_NAME)
            .build()
        WorkManager.getInstance(context.applicationContext).enqueueUniquePeriodicWork(
            PERIODIC_NAME,
            ExistingPeriodicWorkPolicy.KEEP,
            request
        )
    }

    fun disable(context: Context) {
        WorkManager.getInstance(context.applicationContext).cancelUniqueWork(PERIODIC_NAME)
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .edit().putBoolean(ENABLED_KEY, false).apply()
    }

    fun ensureEnabled(context: Context) {
        val enabled = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getBoolean(ENABLED_KEY, false)
        if (enabled) enable(context)
    }
}

internal class NovaBackgroundWorker(
    appContext: Context,
    params: WorkerParameters
) : CoroutineWorker(appContext, params) {

    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val context = applicationContext
        val prefs = context.getSharedPreferences(NovaBackgroundScheduler.PREFS, Context.MODE_PRIVATE)
        if (!prefs.getBoolean(NovaBackgroundScheduler.ENABLED_KEY, false)) {
            return@withContext Result.success()
        }

        val stateFile = File(context.filesDir, "nova_state/background_state.json")
        val oldState = readJson(stateFile)
        val wasInterrupted = oldState.optString("status") == "running"
        val cycleStartedAt = System.currentTimeMillis()
        writeState(stateFile, JSONObject()
            .put("status", "running")
            .put("stage", "refreshing_current_market_data")
            .put("started_at", cycleStartedAt)
            .put("recovered_interrupted_cycle", wasInterrupted)
            .put("attempt", runAttemptCount + 1)
            .put("note", "هر اجرا با مظنه‌های تازه شروع می‌شود؛ گزارش‌های تکمیل‌شدهٔ قبلی بازپخش نمی‌شوند."))

        try {
            val gemini = SecretVault.get(context, "gemini").orEmpty()
            val xai = SecretVault.get(context, "xai").orEmpty()
            val cloudflareToken = SecretVault.get(context, "cloudflare_token").orEmpty()
            val cloudflareAccount = SecretVault.get(context, "cloudflare_account").orEmpty()
            val openRouter = SecretVault.get(context, "openrouter").orEmpty()
            val firecrawl = SecretVault.get(context, "firecrawl").orEmpty()
            val aiConfigured = gemini.isNotBlank() || xai.isNotBlank() ||
                (cloudflareToken.isNotBlank() && cloudflareAccount.isNotBlank()) ||
                openRouter.isNotBlank()

            val stateDir = File(context.filesDir, "nova_state").absolutePath
            val init = JSONObject(PythonBridge.initialize(
                stateDir, gemini, xai, cloudflareToken, cloudflareAccount, openRouter, firecrawl
            ))
            if (!init.optBoolean("ok", false)) {
                throw IOException(init.optString("error", "NOVA initialization failed"))
            }

            // Historical forecast evaluation runs independently of the new market
            // analysis. It only resolves entries whose forecast horizon has elapsed.
            val learningPrefs = context.getSharedPreferences("nova_background_learning", Context.MODE_PRIVATE)
            val now = System.currentTimeMillis()
            val lastLearningAttempt = learningPrefs.getLong("last_attempt_at", 0L)
            var learningStatus = "not_due"
            if (now - lastLearningAttempt >= TimeUnit.HOURS.toMillis(6)) {
                writeState(stateFile, JSONObject()
                    .put("status", "running")
                    .put("stage", "evaluating_matured_forecasts")
                    .put("started_at", cycleStartedAt)
                    .put("recovered_interrupted_cycle", wasInterrupted)
                    .put("attempt", runAttemptCount + 1))
                learningStatus = "attempted"
                var stampLearningAttempt = false
                try {
                    val learningRaw = PythonBridge.call("learning_json", true, 40)
                    val learningRoot = JSONObject(learningRaw)
                    if (learningRoot.optBoolean("ok", false)) {
                        writeSnapshot(context, "learning.json", learningRaw)
                        val learningResult = learningRoot.optJSONObject("result") ?: JSONObject()
                        val modelResult = learningResult.optJSONObject("learning") ?: JSONObject()
                        val performance = learningResult.optJSONObject("performance") ?: JSONObject()
                        learningStatus = modelResult.optString("status", "completed") +
                            " · resolved_outcomes=" + learningResult.optInt("outcomes_updated", 0) +
                            " · evaluated=" + performance.optInt("resolved", 0) +
                            " · direction_accuracy=" + performance.optString("direction_accuracy_pct", "—") + "%"
                        stampLearningAttempt = true
                    } else {
                        learningStatus = "failed"
                    }
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (_: Exception) {
                    learningStatus = "failed"
                } finally {
                    // Stamp only a completed bridge response. If Android force-stops
                    // or cancels the worker mid-check, the next launch retries this
                    // unfinished evaluation instead of silently skipping a day.
                    if (stampLearningAttempt) {
                        learningPrefs.edit().putLong("last_attempt_at", System.currentTimeMillis()).apply()
                    }
                }
            }

            val researchPrefs = context.getSharedPreferences("nova_background_research", Context.MODE_PRIVATE)
            val lastFirecrawlAt = researchPrefs.getLong("last_firecrawl_at", 0L)
            val firecrawlDue = firecrawl.isNotBlank() &&
                now - lastFirecrawlAt >= TimeUnit.MINUTES.toMillis(15)
            val newsRotation = listOf("gold", "silver", "crypto")
            val rotationIndex = researchPrefs.getInt("firecrawl_rotation", 0).coerceAtLeast(0) % newsRotation.size
            val firecrawlAsset = newsRotation[rotationIndex]
            val newsRefresh = JSONArray()
            writeState(stateFile, JSONObject()
                .put("status", "running")
                .put("stage", "refreshing_asset_news")
                .put("started_at", cycleStartedAt)
                .put("recovered_interrupted_cycle", wasInterrupted)
                .put("attempt", runAttemptCount + 1)
                .put("firecrawl_due", firecrawlDue)
                .put("firecrawl_asset", if (firecrawlDue) firecrawlAsset else "")
                .put("note", "RSS هر سه گروه دارایی تازه می‌شود؛ جست‌وجوی وب به‌صورت نوبتی انجام می‌شود."))

            var firecrawlSucceeded = false
            for (asset in newsRotation) {
                val includeFirecrawl = firecrawlDue && asset == firecrawlAsset
                try {
                    val newsRaw = PythonBridge.call("news_json", asset, 40, includeFirecrawl)
                    val newsRoot = JSONObject(newsRaw)
                    if (!newsRoot.optBoolean("ok", false)) {
                        throw IOException(newsRoot.optString("error", "News refresh failed"))
                    }
                    val newsResult = newsRoot.optJSONObject("result") ?: JSONObject()
                    writeSnapshot(context, "news_$asset.json", newsRaw)
                    if (includeFirecrawl && newsResult.optString("firecrawl_status") != "failed") {
                        firecrawlSucceeded = true
                    }
                    newsRefresh.put(JSONObject()
                        .put("asset", asset)
                        .put("status", "success")
                        .put("count", newsResult.optInt("count", 0))
                        .put("firecrawl_count", newsResult.optInt("firecrawl_count", 0))
                        .put("firecrawl_status", newsResult.optString("firecrawl_status", "deferred"))
                        .put("generated_at", newsResult.optString("generated_at")))
                } catch (newsError: Exception) {
                    newsRefresh.put(JSONObject()
                        .put("asset", asset)
                        .put("status", "failed")
                        .put("error", "${newsError.javaClass.simpleName}: ${newsError.message.orEmpty()}".take(300)))
                }
            }
            if (firecrawlDue && firecrawlSucceeded) {
                researchPrefs.edit()
                    .putLong("last_firecrawl_at", System.currentTimeMillis())
                    .putInt("firecrawl_rotation", (rotationIndex + 1) % newsRotation.size)
                    .apply()
            }

            writeState(stateFile, JSONObject()
                .put("status", "running")
                .put("stage", "analyzing_fresh_market_snapshot")
                .put("started_at", cycleStartedAt)
                .put("recovered_interrupted_cycle", wasInterrupted)
                .put("attempt", runAttemptCount + 1)
                .put("news_refresh", newsRefresh))

            // The existing watchlist analysis fetches current provider quotes itself.
            // Do not make a duplicate market_sources call before it.
            // Do not backfill historical runs: every worker execution runs one fresh,
            // paper-only analysis cycle against current provider data.
            val userPrefs = context.getSharedPreferences(NovaBackgroundScheduler.PREFS, Context.MODE_PRIVATE)
            val newsEnabled = userPrefs.getBoolean("use_news", true)
            val aiEnabled = userPrefs.getBoolean("use_ai", false) && aiConfigured
            val orderbookEnabled = userPrefs.getBoolean("use_orderbook", true)
            val analysisRaw = PythonBridge.call(
                "analysis_json", false, newsEnabled, aiEnabled, orderbookEnabled, true
            )
            val analysisRoot = JSONObject(analysisRaw)
            if (!analysisRoot.optBoolean("ok", false)) {
                throw IOException(analysisRoot.optString("error", "NOVA analysis failed"))
            }
            val payload = analysisRoot.optJSONObject("result")
                ?: throw IOException("NOVA analysis returned no result payload")
            if (payload.optBoolean("is_synthetic", false)) {
                throw IOException("Synthetic data cannot trigger background signal notifications")
            }

            writeSnapshot(context, "analysis.json", analysisRaw)

            writeState(stateFile, JSONObject()
                .put("status", "running")
                .put("stage", "checking_important_directional_signals")
                .put("started_at", cycleStartedAt)
                .put("market_refresh_and_analysis_at", System.currentTimeMillis())
                .put("analysis_generated_at", payload.optString("generated_at"))
                .put("asset_count", payload.optInt("asset_count", 0))
                .put("learning_status", learningStatus)
                .put("recovered_interrupted_cycle", wasInterrupted)
                .put("attempt", runAttemptCount + 1))

            val notificationCount = notifyImportantSignals(context, payload)
            writeState(stateFile, JSONObject()
                .put("status", "completed")
                .put("stage", "idle_until_next_scheduled_cycle")
                .put("completed_at", System.currentTimeMillis())
                .put("analysis_generated_at", payload.optString("generated_at"))
                .put("asset_count", payload.optInt("asset_count", 0))
                .put("notifications_sent", notificationCount)
                .put("news_refresh", newsRefresh)
                .put("recovered_interrupted_cycle", wasInterrupted)
                .put("note", "خبرهای سه بازار و تحلیل تازه ذخیره شدند؛ اجرای بعدی طبق زمان‌بندی اندروید انجام می‌شود."))
            Result.success()
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (error: Exception) {
            writeState(stateFile, JSONObject()
                .put("status", "retry_scheduled")
                .put("stage", "waiting_for_network_or_provider")
                .put("updated_at", System.currentTimeMillis())
                .put("attempt", runAttemptCount + 1)
                .put("error", "${error.javaClass.simpleName}: ${error.message.orEmpty()}".take(500))
                .put("note", "خروجی‌های ذخیره‌شده حفظ شدند؛ تلاش بعدی دوباره با مظنه‌های جدید شروع می‌شود."))
            // Preserve the periodic schedule after a bounded retry burst.
            // Result.success lets WorkManager schedule the next regular period.
            if (runAttemptCount < 4) Result.retry() else Result.success()
        }
    }

    private fun notifyImportantSignals(context: Context, payload: JSONObject): Int {
        if (NovaSignalQuietHours.isQuietNow()) return 0
        if (Build.VERSION.SDK_INT >= 33 &&
            context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) return 0
        if (!payload.optBoolean("complete_watchlist", false) || payload.optInt("asset_count", 0) < 4) {
            return 0
        }
        val assets = payload.optJSONArray("assets") ?: JSONArray()
        val prefs = context.getSharedPreferences("nova_signal_notifications", Context.MODE_PRIVATE)
        val previouslyNotified = prefs.getStringSet("keys", emptySet()).orEmpty().toMutableSet()
        val additions = mutableSetOf<String>()
        var sent = 0

        for (index in 0 until assets.length()) {
            val asset = assets.optJSONObject(index) ?: continue
            val signal = asset.optJSONObject("internal_research_signal") ?: continue
            val direction = signal.optString("recommendation")
            if (direction != "BUY" && direction != "SELL") continue

            val gate = asset.optJSONObject("decision_gate") ?: continue
            if (gate.optString("status") != "READY") continue
            val finalDecision = asset.optJSONObject("final_decision") ?: JSONObject()
            if (finalDecision.optString("risk_gate").startsWith("blocked", ignoreCase = true)) continue

            val coverage = signal.optDouble("evidence_coverage", 0.0)
            val dataQuality = signal.optDouble("data_quality", asset.optDouble("data_quality", 0.0))
            val strength = signal.optDouble("evidence_strength_pct", 0.0)
            if (coverage < 0.75 || dataQuality < 0.55 || strength < 15.0) continue

            val quote = asset.optJSONObject("price_quote") ?: continue
            if (quote.optString("timestamp_status") != "verified") continue
            if (!quote.optBoolean("is_live_quote", false)) continue
            val quoteAge = quote.optDouble("age_seconds", Double.NaN)
            if (!quoteAge.isFinite() || quoteAge < 0.0 || quoteAge > 24.0 * 60.0 * 60.0) continue

            val symbol = asset.optString("symbol", "دارایی")
            val asOf = asset.optString("as_of", payload.optString("generated_at"))
            val timeBucket = asOf.take(13).ifBlank { payload.optString("generated_at").take(13) }
            val dedupeKey = "$symbol|$direction|$timeBucket"
            if (dedupeKey in previouslyNotified) continue

            NovaSignalNotifications.post(
                context = context,
                symbol = symbol,
                direction = direction,
                evidenceStrength = strength,
                evidenceCoverage = coverage,
                asOf = asOf
            )
            additions.add(dedupeKey)
            sent++
        }

        if (additions.isNotEmpty()) {
            val updated = (previouslyNotified + additions).toList().takeLast(120).toSet()
            prefs.edit().putStringSet("keys", updated).apply()
        }
        return sent
    }

    private fun writeSnapshot(context: Context, name: String, value: String) {
        if (value.isBlank() || value.length > 8 * 1024 * 1024) return
        val directory = File(context.filesDir, "nova_state/ui_cache")
        if (!directory.exists()) directory.mkdirs()
        val target = File(directory, name)
        val temporary = File(directory, "$name.tmp")
        temporary.writeText(value, Charsets.UTF_8)
        if (!temporary.renameTo(target)) {
            target.writeText(value, Charsets.UTF_8)
            temporary.delete()
        }
    }

    private fun writeState(file: File, value: JSONObject) {
        try {
            file.parentFile?.mkdirs()
            val temp = File(file.parentFile, file.name + ".tmp")
            temp.writeText(value.toString(), Charsets.UTF_8)
            if (!temp.renameTo(file)) {
                file.writeText(value.toString(), Charsets.UTF_8)
                temp.delete()
            }
        } catch (_: Exception) { }
    }

    private fun readJson(file: File): JSONObject = try {
        if (file.isFile && file.length() < 64 * 1024) JSONObject(file.readText(Charsets.UTF_8))
        else JSONObject()
    } catch (_: Exception) { JSONObject() }
}

internal object NovaSignalNotifications {
    const val EXTRA_SIGNAL_SYMBOL = "com.mohsen.nova.extra.SIGNAL_SYMBOL"
    private const val CHANNEL_ID = "nova_important_market_signals"

    fun ensureChannel(context: Context) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val manager = context.getSystemService(NotificationManager::class.java)
            val channel = NotificationChannel(
                CHANNEL_ID,
                "هشدارهای مهم پژوهشی NOVA",
                NotificationManager.IMPORTANCE_HIGH
            ).apply {
                description = "اعلان‌های پژوهشی بازار NOVA؛ برنامه هیچ سفارش خرید یا فروشی ثبت نمی‌کند."
                enableVibration(true)
            }
            manager.createNotificationChannel(channel)
        }
    }

    fun post(
        context: Context,
        symbol: String,
        direction: String,
        evidenceStrength: Double,
        evidenceCoverage: Double,
        asOf: String
    ) {
        if (NovaSignalQuietHours.isQuietNow()) return
        ensureChannel(context)
        if (Build.VERSION.SDK_INT >= 33 &&
            context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) return

        val isBuy = direction == "BUY"
        val actionText = if (isBuy) "گرایش پژوهشی صعودی" else "گرایش پژوهشی نزولی"
        val title = "NOVA · هشدار پژوهشی مهم"
        val body = "$symbol: $actionText"
        val details = "قدرت شواهد: ${evidenceStrength.toInt()}٪ · پوشش شواهد: ${(evidenceCoverage * 100).toInt()}٪. برای دیدن دلایل، محدودیت‌ها و منابع، گزارش را داخل برنامه باز کن. این اعلان سفارش یا توصیهٔ معاملهٔ واقعی نیست."
        val intent = Intent(context, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK
            putExtra(EXTRA_SIGNAL_SYMBOL, symbol)
        }
        val requestCode = (symbol + direction + asOf.take(13)).hashCode()
        val pendingIntent = PendingIntent.getActivity(
            context,
            requestCode,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(context, CHANNEL_ID)
        } else {
            Notification.Builder(context).setPriority(Notification.PRIORITY_HIGH)
        }
        val notification = builder
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle(title)
            .setContentText(body)
            .setStyle(Notification.BigTextStyle().bigText("$body\n$details"))
            .setContentIntent(pendingIntent)
            .setAutoCancel(true)
            .setCategory(Notification.CATEGORY_STATUS)
            .setOnlyAlertOnce(true)
            .build()
        context.getSystemService(NotificationManager::class.java)
            .notify(requestCode, notification)
    }
}
