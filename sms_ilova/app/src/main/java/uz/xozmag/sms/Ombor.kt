package uz.xozmag.sms

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.security.MessageDigest
import java.security.SecureRandom

/** Telefonning ochiq belgisi — serverda shu yoziladi (`qarz/sms.py` dagi `_belgi` bilan bir xil). */
fun belgi(kalit: String): String = MessageDigest.getInstance("SHA-256").digest(kalit.toByteArray())
    .joinToString("") { "%02x".format(it) }.take(16)

/** Bitta SMS ning yakuni. [kod]: saytdagi `natija` qabul qiladigan qiymatlar. */
data class Natija(val kod: String, val xato: String = "") {
    companion object {
        const val JONATILDI = "jonatildi"
        const val XATO = "xato"
        const val NOMALUM = "nomalum"
        val OK = Natija(JONATILDI)
    }
}

/** [sim] — saytda tanlangan SIM ([Sim.id]); null — tanlanmagan, telefondagi sozlama ishlaydi. */
data class Xabar(val id: Long, val urinish: Int, val telefon: String, val matn: String, val sim: Int? = null) {
    val belgi get() = "$id:$urinish"
}

/**
 * Jo'natilgan xabarlar daftari — bir kishiga ikki marta SMS ketmasligi uchun.
 *
 * Yozuv SMS dan OLDIN diskka tushadi. Dastur o'rtada o'chib qolsa yozuv natijasiz qoladi va
 * saytga «noma'lum» deb aytiladi: ikki marta jo'natgandan ko'ra jo'natmagan yaxshi.
 */
class Daftar(private val oqi: () -> String, private val yoz: (String) -> Unit) {

    private fun hammasi(): JSONArray = try { JSONArray(oqi()) } catch (e: Exception) { JSONArray() }

    private fun top(massiv: JSONArray, belgi: String): JSONObject? =
        (0 until massiv.length()).map { massiv.getJSONObject(it) }.firstOrNull { it.getString("b") == belgi }

    fun bormi(x: Xabar) = top(hammasi(), x.belgi) != null

    fun boshlandi(x: Xabar) {
        val eski = hammasi()
        val yangi = JSONArray()
        // Saytga aytilgan eski yozuvlar kerak emas, lekin oxirgi 500 tasi ehtiyot uchun turadi
        for (i in 0 until eski.length()) {
            val y = eski.getJSONObject(i)
            if (i >= eski.length() - 500 || !y.optBoolean("a")) yangi.put(y)
        }
        yangi.put(JSONObject().put("b", x.belgi).put("n", Natija.NOMALUM).put("x", "").put("a", false))
        yoz(yangi.toString())
    }

    fun tugadi(x: Xabar, n: Natija) = ozgartir(listOf(x.belgi)) { it.put("n", n.kod).put("x", n.xato) }

    /** Sayt xabarni qayta berdi — demak natijasi yetib bormagan. */
    fun qaytaAyt(x: Xabar) = ozgartir(listOf(x.belgi)) { it.put("a", false) }

    fun aytildi(belgilar: List<String>) = ozgartir(belgilar) { it.put("a", true) }

    /** Saytga hali aytilmagan natijalar: belgi → natija. */
    fun aytilmagan(): Map<String, Natija> {
        val massiv = hammasi()
        return (0 until massiv.length()).map { massiv.getJSONObject(it) }.filter { !it.optBoolean("a") }
            .associate { it.getString("b") to Natija(it.getString("n"), it.optString("x")) }
    }

    private fun ozgartir(belgilar: List<String>, amal: (JSONObject) -> Unit) {
        val massiv = hammasi()
        for (b in belgilar) top(massiv, b)?.let(amal)
        yoz(massiv.toString())
    }
}

/** Telefonda saqlanadigan sozlamalar. */
class Sozlama(context: Context) {
    private val p = context.applicationContext.getSharedPreferences("xozmag_sms", Context.MODE_PRIVATE)

    /** Shu telefonning o'zi yasagan maxfiy belgisi: sayt telefonni shundan taniydi. */
    val kalit: String
        get() = synchronized(qulf) {
            p.getString("kalit", null) ?: ByteArray(32).also { SecureRandom().nextBytes(it) }
                .joinToString("") { "%02x".format(it) }.also { p.edit().putString("kalit", it).commit() }
        }

    /** Shu ekranda tanlangan SIM ning o'rni (0, 1); -1 — telefonning standart SIM kartasi.
     *  Saytda SIM tanlangan bo'lsa bu ishlatilmaydi. */
    var sim: Int
        get() = p.getInt("sim", -1)
        set(q) = p.edit().putInt("sim", q).apply()

    /** Oxirgi marta SMS ketgan vaqt. */
    var oxirgiQism: Long
        get() = p.getLong("oxirgi_qism", 0)
        set(q) { p.edit().putLong("oxirgi_qism", q).commit() }

    /** Jo'natish vaqti bo'lmaganda saytga oxirgi marta «ilova joyida» deyilgan vaqt. */
    var oxirgiAloqa: Long
        get() = p.getLong("oxirgi_aloqa", 0)
        set(q) = p.edit().putLong("oxirgi_aloqa", q).apply()

    /** Oxirgi ishda nima bo'lgani — ekranda ko'rinadi. */
    var oxirgiXabar: String
        get() = p.getString("oxirgi_xabar", "") ?: ""
        set(q) = p.edit().putString("oxirgi_xabar", q).apply()

    /** Kam qolgan tovarlar keyingi safar qachon tekshiriladi. */
    var keyingiQoldiq: Long
        get() = p.getLong("keyingi_qoldiq", 0)
        set(q) = p.edit().putLong("keyingi_qoldiq", q).apply()

    /** Kam qolgan tovarlar sayt bilan oxirgi marta tekshirilgan vaqt. */
    var oxirgiQoldiq: Long
        get() = p.getLong("oxirgi_qoldiq", 0)
        set(q) = p.edit().putLong("oxirgi_qoldiq", q).apply()

    /** Saytda bundan yangiroq ilova bo'lsa o'sha. Yangilangandan keyin o'zi null bo'ladi. */
    var yangiIlova: YangiIlova?
        get() = try {
            YangiIlova.oqi(JSONObject(p.getString("yangi_ilova", "") ?: "")).takeIf { eskirganmi(BuildConfig.VERSIYA, it) }
        } catch (e: Exception) {
            null
        }
        set(q) = p.edit().putString("yangi_ilova", q?.json() ?: "").apply()

    /** «Yangilash kerak» bildirishnomasi oxirgi marta chiqqan vaqt. */
    var oxirgiEslatma: Long
        get() = p.getLong("oxirgi_eslatma", 0)
        set(q) = p.edit().putLong("oxirgi_eslatma", q).apply()

    /** Saytdagi «Yangilash» so'rovlaridan oxirgi bildirishnoma chiqqani ([YangiIlova.soralgan]). */
    var korilganSorov: Long
        get() = p.getLong("korilgan_sorov", 0)
        set(q) = p.edit().putLong("korilgan_sorov", q).apply()

    val daftar = daftar("daftar")

    /** Alohida daftar: saytda bu xabarlarning raqamlari qarzdorlarnikidan alohida yuradi. */
    val qoldiqDaftari = daftar("qoldiq_daftari")

    // commit(): SMS ketishidan oldin albatta diskda bo'lsin
    private fun daftar(nom: String) =
        Daftar({ p.getString(nom, "[]") ?: "[]" }, { p.edit().putString(nom, it).commit() })

    private companion object {
        val qulf = Any()
    }
}
