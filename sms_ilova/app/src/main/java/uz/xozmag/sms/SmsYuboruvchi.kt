package uz.xozmag.sms

import android.Manifest
import android.app.Activity
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.os.Build
import android.telephony.SmsManager
import android.telephony.SubscriptionManager
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.withTimeoutOrNull
import java.util.concurrent.atomic.AtomicInteger

fun ruxsatBor(c: Context, ruxsat: String) =
    ContextCompat.checkSelfPermission(c, ruxsat) == PackageManager.PERMISSION_GRANTED

/** Faol SIM kartalar; null — ko'rishga ruxsat yo'q. */
fun simlar(c: Context): List<Sim>? {
    if (!ruxsatBor(c, Manifest.permission.READ_PHONE_STATE)) return null
    return try {
        c.getSystemService(SubscriptionManager::class.java)?.activeSubscriptionInfoList.orEmpty()
            .map { Sim(it.simSlotIndex, "SIM ${it.simSlotIndex + 1}: ${it.displayName ?: ""}", it.subscriptionId,
                it.carrierName?.toString().orEmpty()) }
            .sortedBy { it.orin }
    } catch (e: Exception) {
        null
    }
}

/** Saytda tanlangan SIM hozir shu telefondami. Tanlanmagan bo'lsa ("null") hech narsa kutilmaydi. */
fun simMuammosi(sim: Int?, simlar: List<Sim>?): String? = when {
    sim == null || simlar.orEmpty().any { it.id == sim } -> null
    simlar == null -> "SIM kartalarni ko'rishga ruxsat berilmagan"
    else -> "Saytda tanlangan SIM karta telefonda yo'q"
}

/** SMS ni SIM kartadan jo'natadi va tarmoq qabul qilganini kutadi. [simOrni] — telefondagi sozlama,
 *  faqat saytda SIM tanlanmagan bo'lsa ishlaydi. */
class SmsYuboruvchi(context: Context, private val simOrni: Int) {
    private val context = context.applicationContext

    suspend fun yubor(telefon: String, matn: String, sim: Int?): Natija {
        if (!ruxsatBor(context, Manifest.permission.SEND_SMS)) return xato("SMS ruxsati berilmagan")
        // Tanlangan SIM topilmasa boshqasidan jo'natilmaydi
        simMuammosi(sim, simlar(context))?.let { return xato(it) }
        val manager = manager(sim) ?: return xato("Tanlangan SIM karta topilmadi")
        val bolaklar = manager.divideMessage(matn)
        val amal = "${context.packageName}.NATIJA.${System.nanoTime()}"
        val tayyor = CompletableDeferred<Unit>()
        val qolgan = AtomicInteger(bolaklar.size)
        val xatolar = AtomicInteger(0)
        var xatoKodi = 0
        val qabul = object : BroadcastReceiver() {
            override fun onReceive(c: Context?, i: Intent?) {
                if (resultCode != Activity.RESULT_OK) { xatolar.incrementAndGet(); xatoKodi = resultCode }
                if (qolgan.decrementAndGet() == 0) tayyor.complete(Unit)
            }
        }
        ContextCompat.registerReceiver(context, qabul, IntentFilter(amal), ContextCompat.RECEIVER_NOT_EXPORTED)
        try {
            val niyatlar = ArrayList(bolaklar.indices.map {
                PendingIntent.getBroadcast(context, it, Intent(amal).setPackage(context.packageName),
                    PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_ONE_SHOT)
            })
            try {
                manager.sendMultipartTextMessage(telefon, null, bolaklar, niyatlar, null)
            } catch (e: Exception) {
                return xato(e.message ?: "Jo'natib bo'lmadi")
            }
            withTimeoutOrNull(90_000) { tayyor.await() }
                ?: return Natija(Natija.NOMALUM, "Tarmoqdan javob kelmadi")
            return when (xatolar.get()) {
                0 -> Natija.OK
                bolaklar.size -> xato(kodMatni(xatoKodi))
                else -> Natija(Natija.NOMALUM, "SMS ning bir qismi ketmadi")
            }
        } finally {
            context.unregisterReceiver(qabul)
        }
    }

    private fun xato(matn: String) = Natija(Natija.XATO, matn)

    @Suppress("DEPRECATION")
    private fun manager(sim: Int?): SmsManager? {
        val yangi = Build.VERSION.SDK_INT >= Build.VERSION_CODES.S
        val asosiy = if (yangi) context.getSystemService(SmsManager::class.java) else SmsManager.getDefault()
        if (sim == null && simOrni < 0) return asosiy
        val id = sim ?: simlar(context)?.firstOrNull { it.orin == simOrni }?.id ?: return null
        return if (yangi) asosiy.createForSubscriptionId(id) else SmsManager.getSmsManagerForSubscriptionId(id)
    }

    private fun kodMatni(kod: Int) = when (kod) {
        SmsManager.RESULT_ERROR_GENERIC_FAILURE -> "Operator qabul qilmadi (SIM da pul bormi?)"
        SmsManager.RESULT_ERROR_RADIO_OFF -> "Telefon aloqasi o'chiq (parvoz rejimi)"
        SmsManager.RESULT_ERROR_NO_SERVICE -> "SIM da aloqa yo'q"
        SmsManager.RESULT_ERROR_LIMIT_EXCEEDED -> "Android SMS chegarasi"
        else -> "SMS xatosi: $kod"
    }
}
