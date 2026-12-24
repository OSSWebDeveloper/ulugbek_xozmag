package uz.xozmag.sms

import android.Manifest
import android.app.AlarmManager
import android.app.Application
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import androidx.core.app.NotificationCompat
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.ForegroundInfo
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.OutOfQuotaPolicy
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.withContext
import java.util.concurrent.TimeUnit

const val KANAL = "sms"

class XozmagSms : Application() {
    override fun onCreate() {
        super.onCreate()
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(KANAL, "SMS jo'natish", NotificationManager.IMPORTANCE_DEFAULT))
        Reja.qoy(this)
    }
}

/**
 * Qachon uyg'onish. Asosiysi — budilnik (3-sana 10:00, keyin har qism uchun). Ba'zi telefonlar
 * budilnikni o'chirib yuboradi, shuning uchun WorkManager har soatda qarab turadi; jo'natish
 * vaqti bo'lmasa u saytga kuniga bir martadan ortiq murojaat qilmaydi.
 */
object Reja {
    private val tarmoq = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()

    fun qoy(c: Context, keyinDaqiqa: Long? = null) {
        val hozir = Vaqt.hozir()
        val vaqt = when {
            keyinDaqiqa != null && Vaqt.ochiq(hozir.plusMinutes(keyinDaqiqa)) -> hozir.plusMinutes(keyinDaqiqa)
            keyinDaqiqa == null && Vaqt.ochiq(hozir) -> hozir.plusMinutes(1)
            else -> Vaqt.keyingiOchilish(hozir)
        }
        c.getSystemService(AlarmManager::class.java).setAndAllowWhileIdle(
            AlarmManager.RTC_WAKEUP, vaqt.toInstant().toEpochMilli(), budilnik(c))
        WorkManager.getInstance(c).enqueueUniquePeriodicWork("soatlik", ExistingPeriodicWorkPolicy.KEEP,
            PeriodicWorkRequestBuilder<Ish>(1, TimeUnit.HOURS).setConstraints(tarmoq).build())
    }

    fun ishniBoshla(c: Context) {
        WorkManager.getInstance(c).enqueueUniqueWork("jonatish", ExistingWorkPolicy.KEEP,
            OneTimeWorkRequestBuilder<Ish>().setConstraints(tarmoq)
                .setExpedited(OutOfQuotaPolicy.RUN_AS_NON_EXPEDITED_WORK_REQUEST).build())
    }

    private fun budilnik(c: Context) = PendingIntent.getBroadcast(c, 1, Intent(c, VaqtKeldi::class.java),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
}

class VaqtKeldi : BroadcastReceiver() {
    override fun onReceive(c: Context, i: Intent) = Reja.ishniBoshla(c)
}

class QaytaQoy : BroadcastReceiver() {
    override fun onReceive(c: Context, i: Intent) = Reja.qoy(c)
}

class Ish(c: Context, p: WorkerParameters) : CoroutineWorker(c, p) {

    override suspend fun doWork(): Result {
        val s = Sozlama(applicationContext)
        // Soatlik ish bilan budilnik ustma-ust tushsa bittasi yetadi
        if (!qulf.tryLock()) return Result.success()
        try {
            val aytilmagan = s.daftar.aytilmagan().isNotEmpty()
            if (!Vaqt.ochiq(Vaqt.hozir()) && !aytilmagan) {
                kunlikAloqa(s)
                Reja.qoy(applicationContext)
                return Result.success()
            }
            val otgan = (System.currentTimeMillis() - s.oxirgiQism) / 60_000
            val yaqinda = otgan in 0 until Motor.ORALIQ
            if (yaqinda && !aytilmagan) {
                Reja.qoy(applicationContext, Motor.ORALIQ - otgan)
                return Result.success()
            }
            val sms = SmsYuboruvchi(applicationContext, s.sim)
            val x = Motor(SaytApi(BuildConfig.SAYT, s.kalit), s.daftar, { sms.yubor(it.telefon, it.matn) },
                { s.oxirgiQism = System.currentTimeMillis() }).ishla(yangi = !yaqinda)
            if (x.jonatildi + x.xato > 0) {
                val matn = buildString {
                    append("${x.jonatildi} ta SMS ketdi")
                    if (x.xato > 0) append(", ${x.xato} tasi ketmadi: ${x.sabab}")
                    if (x.qolgan > 0) append(". Yana ${x.qolgan} ta qoldi")
                }
                s.oxirgiXabar = matn
                xabarBer(matn)
            }
            Reja.qoy(applicationContext, if (yaqinda) Motor.ORALIQ - otgan else x.keyinDaqiqa)
        } catch (e: SaytXatosi) {
            s.oxirgiXabar = e.message ?: ""
            // Boshqa telefon tanlangan bo'lsa bu telefonda ish yo'q; tanlansa bir soat ichida o'zi boshlaydi
            Reja.qoy(applicationContext, if (e.kod == 403) 60 else Motor.ORALIQ)
        } catch (e: CancellationException) {
            // Android ishni to'xtatdi: qolgani soatlik ishda davom etadi
            Reja.qoy(applicationContext, Motor.ORALIQ)
            throw e
        } finally {
            qulf.unlock()
        }
        return Result.success()
    }

    /** Kuniga bir marta saytga ko'rinadi: «SMS xabarnoma» sahifasida telefon ishlab turgani bilinadi. */
    private suspend fun kunlikAloqa(s: Sozlama) {
        val hozir = System.currentTimeMillis()
        if (hozir - s.oxirgiAloqa in 0 until 20 * 3_600_000L) return
        try {
            withContext(Dispatchers.IO) { SaytApi(BuildConfig.SAYT, s.kalit).ulash() }
        } catch (e: SaytXatosi) {
            if (e.kod != 403) return  // 403 — tanlanmagan, lekin sayt telefonni ko'rdi
        }
        s.oxirgiAloqa = hozir
    }

    // Android 11 va undan eskisida tezkor ish bildirishnoma bilan yuradi
    override suspend fun getForegroundInfo() = ForegroundInfo(2, bildirishnoma("SMS jo'natilmoqda"))

    private fun bildirishnoma(matn: String): Notification =
        NotificationCompat.Builder(applicationContext, KANAL)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle("Qarzdorlarga SMS")
            .setContentText(matn)
            .setStyle(NotificationCompat.BigTextStyle().bigText(matn))
            .setAutoCancel(true)
            .setContentIntent(PendingIntent.getActivity(applicationContext, 0,
                Intent(applicationContext, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE))
            .build()

    private fun xabarBer(matn: String) {
        if (android.os.Build.VERSION.SDK_INT >= 33 &&
            !ruxsatBor(applicationContext, Manifest.permission.POST_NOTIFICATIONS)) return
        applicationContext.getSystemService(NotificationManager::class.java).notify(1, bildirishnoma(matn))
    }

    companion object {
        private val qulf = Mutex()
    }
}
