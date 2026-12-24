package uz.xozmag.sms

import java.time.Instant
import java.time.ZoneId
import java.time.ZonedDateTime

/** Qachon jo'natiladi. Saytdagi `qarz/sms.py` va `qarz/sms_qoldiq.py` bilan bir xil bo'lishi shart. */
object Vaqt {
    const val KUN = 3
    const val OXIRGI_KUN = 5
    const val SOAT_BOSH = 10
    const val SOAT_OXIR = 20

    // Kam qolgan tovarlar haqida egasiga: har kuni, kechasidan tashqari
    const val QOLDIQ_BOSH = 7
    const val QOLDIQ_OXIR = 22

    val ZONA: ZoneId = ZoneId.of("Asia/Tashkent")

    fun hozir(): ZonedDateTime = Instant.now().atZone(ZONA)

    /** Sinov nusxasida ([BuildConfig.SINOV]) sana kutilmaydi. */
    fun ochiq(v: ZonedDateTime) = BuildConfig.SINOV ||
        v.dayOfMonth in KUN..OXIRGI_KUN && v.hour in SOAT_BOSH until SOAT_OXIR

    fun qoldiqOchiq(v: ZonedDateTime) = BuildConfig.SINOV || v.hour in QOLDIQ_BOSH until QOLDIQ_OXIR

    /** [daqiqa] dan keyingi qoldiq tekshiruvi; kechaga to'g'ri kelsa — ertalab. */
    fun keyingiQoldiq(v: ZonedDateTime, daqiqa: Long): ZonedDateTime {
        val t = v.plusMinutes(daqiqa)
        return when {
            qoldiqOchiq(t) -> t
            t.hour < QOLDIQ_BOSH -> t.toLocalDate().atTime(QOLDIQ_BOSH, 0).atZone(ZONA)
            else -> t.toLocalDate().plusDays(1).atTime(QOLDIQ_BOSH, 0).atZone(ZONA)
        }
    }

    /** Oyna yopiq paytda: keyingi ochilish vaqti (3, 4 yoki 5-sana, soat 10:00). */
    fun keyingiOchilish(v: ZonedDateTime): ZonedDateTime {
        var kun = v.toLocalDate()
        while (true) {
            val ochilish = kun.atTime(SOAT_BOSH, 0).atZone(ZONA)
            if (kun.dayOfMonth in KUN..OXIRGI_KUN && ochilish.isAfter(v)) return ochilish
            kun = kun.plusDays(1)
        }
    }
}
