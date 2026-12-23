package uz.xozmag.sms

import kotlinx.coroutines.delay

/** [keyinDaqiqa] — shuncha daqiqadan keyin yana tekshirilsin; `null` — keyingi oyna ochilganda. */
data class Xulosa(val jonatildi: Int, val xato: Int, val qolgan: Int, val keyinDaqiqa: Long?, val sabab: String = "")

/**
 * Bitta qism: natijalarni saytga aytadi, navbatni oladi, SMS larni jo'natadi, natijani qaytaradi.
 * Android'ga bog'liq emas — sinovda haqiqiy sayt va soxta SMS bilan yuritiladi.
 */
class Motor(
    private val api: SaytApi,
    private val daftar: Daftar,
    private val jonat: suspend (Xabar) -> Natija,
    private val qismBoshlandi: () -> Unit = {},
    private val tanaffus: Long = 5_000,
    private val muddat: Long = 7 * 60_000,
) {
    /** [yangi] `false` — faqat aytilmagan natijalar saytga yetkaziladi, SMS ketmaydi. */
    suspend fun ishla(yangi: Boolean = true): Xulosa {
        val boshi = System.currentTimeMillis()
        natijalarniAyt()
        if (!yangi) return Xulosa(0, 0, 0, null)
        val navbat = api.navbat()
        if (!navbat.ochiq) return Xulosa(0, 0, 0, null)

        var ketdi = 0
        var xato = 0
        var ketmaKet = 0
        var sabab = ""
        for (x in navbat.xabarlar) {
            if (daftar.bormi(x)) {
                daftar.qaytaAyt(x)
                continue
            }
            // SIM da pul tugagan yoki aloqa yo'q — qolganini behuda urintirmaymiz
            if (ketmaKet >= 3 || System.currentTimeMillis() - boshi > muddat) break
            if (ketdi + xato > 0) delay(tanaffus) else qismBoshlandi()
            daftar.boshlandi(x)
            val n = jonat(x)
            daftar.tugadi(x, n)
            if (n.kod == Natija.JONATILDI) { ketdi++; ketmaKet = 0 } else { xato++; ketmaKet++; sabab = n.xato }
        }
        natijalarniAyt()
        val qolgan = navbat.qolgan + navbat.xabarlar.size - ketdi
        return Xulosa(ketdi, xato, qolgan, if (qolgan > 0) (if (ketmaKet >= 3) 125 else ORALIQ) else 125, sabab)
    }

    private fun natijalarniAyt() {
        val n = daftar.aytilmagan()
        if (n.isEmpty()) return
        api.natija(n)
        daftar.aytildi(n.keys.toList())
    }

    companion object {
        /** Android 30 daqiqada 30 ta SMS ga ruxsat beradi; sayt bir qismda 12 ta beradi. */
        const val ORALIQ = 16L
    }
}
