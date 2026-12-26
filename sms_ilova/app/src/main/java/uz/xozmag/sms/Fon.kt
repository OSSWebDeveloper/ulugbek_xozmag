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
private const val YANGILASH_RAQAMI = 5

class XozmagSms : Application() {
    override fun onCreate() {
        super.onCreate()
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(KANAL, "SMS jo'natish", NotificationManager.IMPORTANCE_DEFAULT))
        Reja.qoy(this)
        Reja.qoldiqTikla(this)
        if (Sozlama(this).yangiIlova == null) {     // yangilangan: yuklangan fayl va eslatma endi kerak emas
            yangilashPapkasi(this).deleteRecursively()
            getSystemService(NotificationManager::class.java).cancel(YANGILASH_RAQAMI)
        }
    }
}

/** Fondagi va ekrandagi hamma so'rovlar shu orqali: sayt aytgan yangi versiya eslab qolinadi. */
fun saytApi(c: Context, s: Sozlama, bolim: String = "") =
    SaytApi(BuildConfig.SAYT, s.kalit, bolim, { s.yangiIlova = it }) { simlar(c) }

/** Ilova eskirgan bo'lsa eslatadi. SMS jo'natishga ta'sir qilmaydi. */
private fun yangilashniEslat(c: Context, s: Sozlama) {
    val y = s.yangiIlova ?: return
    if (!eslatishKerak(y, Vaqt.hozir(), s.oxirgiEslatma, s.korilganSorov)) return
    s.korilganSorov = y.soralgan
    s.oxirgiEslatma = System.currentTimeMillis()
    xabarBer(c, "Ilovani yangilash kerak", "Yangi versiya chiqdi: ${y.versiya}. Ilovani oching va «Yangilash» ni bosing",
        YANGILASH_RAQAMI)
}

/**
 * Qachon uyg'onish. Asosiysi — budilnik (3-sana 10:00, keyin har qism uchun). Ba'zi telefonlar
 * budilnikni o'chirib yuboradi, shuning uchun WorkManager har soatda qarab turadi; jo'natish
 * vaqti bo'lmasa u saytga kuniga bir martadan ortiq murojaat qilmaydi.
 *
 * Kam qolgan tovarlar uchun alohida budilnik: kunduzi har 15 daqiqada bitta kichik so'rov.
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

    /** Keyingi qoldiq tekshiruvi. Vaqti saqlanadi: jarayon qayta ochilganda kechikib ketmasin. */
    fun qoldiqQoy(c: Context, daqiqa: Long = QOLDIQ_ORALIQ) =
        qoldiqBudilnigi(c, Vaqt.keyingiQoldiq(Vaqt.hozir(), daqiqa).toInstant().toEpochMilli())

    /** Telefon yonganda, ilova ochilganda yoki yangilanganda budilnikni tiklaydi. */
    fun qoldiqTikla(c: Context) {
        val vaqt = Sozlama(c).keyingiQoldiq
        val qoldi = vaqt - System.currentTimeMillis()
        // O'tib ketgan yoki telefon soati o'zgargan — darrov
        if (qoldi in 0..12 * 3_600_000L) qoldiqBudilnigi(c, vaqt) else qoldiqQoy(c, 1)
    }

    private fun qoldiqBudilnigi(c: Context, vaqt: Long) {
        Sozlama(c).keyingiQoldiq = vaqt
        c.getSystemService(AlarmManager::class.java).setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, vaqt,
            PendingIntent.getBroadcast(c, 2, Intent(c, QoldiqVaqti::class.java),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT))
    }

    fun qoldiqniBoshla(c: Context) {
        WorkManager.getInstance(c).enqueueUniqueWork("qoldiq", ExistingWorkPolicy.KEEP,
            OneTimeWorkRequestBuilder<QoldiqIshi>().setConstraints(tarmoq)
                .setExpedited(OutOfQuotaPolicy.RUN_AS_NON_EXPEDITED_WORK_REQUEST).build())
    }

    private const val QOLDIQ_ORALIQ = 15L

    private fun budilnik(c: Context) = PendingIntent.getBroadcast(c, 1, Intent(c, VaqtKeldi::class.java),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
}

class VaqtKeldi : BroadcastReceiver() {
    override fun onReceive(c: Context, i: Intent) = Reja.ishniBoshla(c)
}

class QoldiqVaqti : BroadcastReceiver() {
    override fun onReceive(c: Context, i: Intent) {
        Reja.qoldiqQoy(c)       // ish bajarilmay qolsa ham zanjir uzilmasin
        Reja.qoldiqniBoshla(c)
    }
}

class QaytaQoy : BroadcastReceiver() {
    override fun onReceive(c: Context, i: Intent) {
        Reja.qoy(c)
        Reja.qoldiqTikla(c)
    }
}

/** Kam qolgan tovarlar haqida do'kon egasiga SMS: saytda tayyor xabar bo'lsa jo'natadi. */
class QoldiqIshi(c: Context, p: WorkerParameters) : CoroutineWorker(c, p) {

    override suspend fun doWork(): Result {
        val c = applicationContext
        val s = Sozlama(c)
        if (!Vaqt.qoldiqOchiq(Vaqt.hozir()) && s.qoldiqDaftari.aytilmagan().isEmpty()) return Result.success()
        try {
            val sms = SmsYuboruvchi(c, s.sim)
            val x = withContext(Dispatchers.IO) {
                Motor(saytApi(c, s, SaytApi.QOLDIQ), s.qoldiqDaftari,
                    { sms.yubor(it.telefon, it.matn, it.sim) }).ishla()
            }
            s.oxirgiQoldiq = System.currentTimeMillis()
            if (x.jonatildi > 0) s.oxirgiXabar = "Kam qolgan tovarlar haqida egasiga SMS ketdi"
            if (x.xato > 0) {
                s.oxirgiXabar = "Kam qolgan tovarlar haqida SMS ketmadi: ${x.sabab}"
                xabarBer(c, "Kam qolgan tovarlar", s.oxirgiXabar, 3)
            }
        } catch (e: SaytXatosi) {
            // Telefon tanlanmagan yoki sayt hali eski: tez-tez so'rashdan foyda yo'q
            if (e.kod == 403 || e.kod == 404) Reja.qoldiqQoy(c, 60)
        }
        yangilashniEslat(c, s)
        return Result.success()
    }

    override suspend fun getForegroundInfo() =
        ForegroundInfo(4, bildirishnoma(applicationContext, "Kam qolgan tovarlar", "Tekshirilmoqda"))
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
            val x = Motor(saytApi(applicationContext, s), s.daftar,
                { sms.yubor(it.telefon, it.matn, it.sim) },
                { s.oxirgiQism = System.currentTimeMillis() }).ishla(yangi = !yaqinda)
            if (x.jonatildi + x.xato > 0) {
                val matn = buildString {
                    append("${x.jonatildi} ta SMS ketdi")
                    if (x.xato > 0) append(", ${x.xato} tasi ketmadi: ${x.sabab}")
                    if (x.qolgan > 0) append(". Yana ${x.qolgan} ta qoldi")
                }
                s.oxirgiXabar = matn
                xabarBer(applicationContext, QARZDORLAR, matn, 1)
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
            yangilashniEslat(applicationContext, s)
        }
        return Result.success()
    }

    /** Kuniga bir marta saytga ko'rinadi: «SMS xabarnoma» sahifasida telefon ishlab turgani bilinadi. */
    private suspend fun kunlikAloqa(s: Sozlama) {
        val hozir = System.currentTimeMillis()
        if (hozir - s.oxirgiAloqa in 0 until 20 * 3_600_000L) return
        try {
            withContext(Dispatchers.IO) { saytApi(applicationContext, s).ulash() }
        } catch (e: SaytXatosi) {
            if (e.kod != 403) return  // 403 — tanlanmagan, lekin sayt telefonni ko'rdi
        }
        s.oxirgiAloqa = hozir
    }

    // Android 11 va undan eskisida tezkor ish bildirishnoma bilan yuradi
    override suspend fun getForegroundInfo() = ForegroundInfo(2, bildirishnoma(applicationContext, QARZDORLAR, "SMS jo'natilmoqda"))

    companion object {
        private val qulf = Mutex()
        private const val QARZDORLAR = "Qarzdorlarga SMS"
    }
}

private fun bildirishnoma(c: Context, sarlavha: String, matn: String): Notification =
    NotificationCompat.Builder(c, KANAL)
        .setSmallIcon(R.drawable.ic_notification)
        .setContentTitle(sarlavha)
        .setContentText(matn)
        .setStyle(NotificationCompat.BigTextStyle().bigText(matn))
        .setAutoCancel(true)
        .setContentIntent(PendingIntent.getActivity(c, 0,
            Intent(c, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE))
        .build()

private fun xabarBer(c: Context, sarlavha: String, matn: String, raqam: Int) {
    if (android.os.Build.VERSION.SDK_INT >= 33 && !ruxsatBor(c, Manifest.permission.POST_NOTIFICATIONS)) return
    c.getSystemService(NotificationManager::class.java).notify(raqam, bildirishnoma(c, sarlavha, matn))
}
