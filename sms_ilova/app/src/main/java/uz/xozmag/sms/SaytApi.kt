package uz.xozmag.sms

import android.os.Build
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.SocketTimeoutException
import java.net.URL
import java.net.UnknownHostException

/** [kod] 0 — sayt bilan aloqa bo'lmadi. */
class SaytXatosi(val kod: Int, matn: String) : Exception(matn)

data class Navbat(val ochiq: Boolean, val xabarlar: List<Xabar>, val qolgan: Int)

data class Sim(val orin: Int, val nom: String, val id: Int, val operator: String = "")

/** Saytga boradigan ro'yxat; null — SIMlarni ko'rishga ruxsat yo'q. SIM raqami yuborilmaydi: uni
 *  operator nomi o'rniga yozib qo'yadigan telefonlar ham bor. */
fun simJson(simlar: List<Sim>?): Any = if (simlar == null) JSONObject.NULL else JSONArray().apply {
    for (s in simlar) put(JSONObject().put("id", s.id).put("orin", s.orin + 1)
        .put("nom", s.operator.takeIf { it.count(Char::isDigit) <= 4 }.orEmpty()))
}

/** Faqat tanlangan telefonga keladi. */
data class SaytHolati(
    val ochiq: Boolean, val keyingi: String, val oladi: Int, val raqamsiz: List<String>,
    val jonatildi: Int, val qolgan: Int, val xato: Int, val sim: Int?,
)

val telefonNomi: String = run {
    val (zavod, model) = Build.MANUFACTURER.orEmpty() to Build.MODEL.orEmpty()  // kompyuterdagi sinovda null
    if (model.startsWith(zavod, true)) model else "$zavod $model"
}

/** Saytdagi «SMS xabarnoma» ro'yxati telefon nomi va versiyani shundan oladi. Sarlavhaga faqat ASCII sig'adi. */
fun agent(versiya: String, nom: String): String =
    "${BuildConfig.AGENT}/$versiya (${nom.filter { it in ' '..'~' }.trim().take(60).ifEmpty { "Android" }})"

private val AGENT = agent(BuildConfig.VERSIYA, telefonNomi)

/**
 * Sayt bilan aloqa (`qarz/sms.py`). Tarmoq so'rovlari — faqat fon oqimidan chaqiriladi.
 * [simlar] har so'rovda qayta o'qiladi: SIM almashtirilsa sayt darrov biladi.
 * [ilova] — sayt aytgan eng yangi versiya (`qarz/sms_ilova.py`), telefon tanlanmagan bo'lsa ham keladi.
 * [bolim] "qoldiq/" — kam qolgan tovarlar haqida egasiga SMS navbati (`qarz/sms_qoldiq.py`).
 */
class SaytApi(
    private val asos: String, private val kalit: String, private val bolim: String = "",
    private val ilova: (YangiIlova?) -> Unit = {},
    private val simlar: () -> List<Sim>?,
) {

    /** Telefon tanlanmagan bo'lsa [SaytXatosi] 403. */
    fun ulash(): SaytHolati {
        val j = sorov("ulash", simlarBilan())
        val r = j.getJSONArray("raqamsiz")
        return SaytHolati(j.getBoolean("ochiq"), j.getString("keyingi"), j.getInt("oladi"),
            (0 until r.length()).map { r.getString(it) }, j.getInt("jonatildi"), j.getInt("qolgan"), j.getInt("xato"),
            sim(j))
    }

    fun navbat(): Navbat {
        val j = sorov("${bolim}navbat", simlarBilan())
        val m = j.getJSONArray("xabarlar")
        val sim = sim(j)
        return Navbat(j.getBoolean("ochiq"), (0 until m.length()).map { m.getJSONObject(it) }.map {
            Xabar(it.getLong("id"), it.getInt("urinish"), it.getString("telefon"), it.getString("matn"), sim)
        }, j.getInt("qolgan"))
    }

    fun natija(natijalar: Map<String, Natija>) {
        val m = JSONArray()
        for ((belgi, n) in natijalar) {
            val (id, urinish) = belgi.split(":")
            m.put(JSONObject().put("id", id.toLong()).put("urinish", urinish.toInt())
                .put("holat", n.kod).put("xato", n.xato))
        }
        sorov("${bolim}natija", JSONObject().put("natijalar", m))
    }

    companion object {
        const val QOLDIQ = "qoldiq/"

        /** Yangi APK oqimini [ol] ga beradi. */
        fun apk(asos: String, ol: (InputStream) -> Unit) {
            var u: HttpURLConnection? = null
            aloqa({ u?.disconnect() }) {
                u = (URL("$asos/sms/ilova/").openConnection() as HttpURLConnection).apply {
                    connectTimeout = 20_000
                    readTimeout = 60_000
                    setRequestProperty("User-Agent", AGENT)
                    if (responseCode != 200) throw SaytXatosi(responseCode, "Yangi versiya saytda topilmadi ($responseCode)")
                    inputStream.use(ol)
                }
            }
        }

        /** Tarmoq xatolarini tushunarli matnga o'giradi. */
        private inline fun <T> aloqa(oxirida: () -> Unit, ish: () -> T): T = try {
            ish()
        } catch (e: UnknownHostException) {
            throw SaytXatosi(0, "Internet yo'q.")
        } catch (e: SocketTimeoutException) {
            throw SaytXatosi(0, "Sayt javob bermadi.")
        } catch (e: IOException) {
            throw SaytXatosi(0, "Sayt bilan aloqa bo'lmadi.")
        } finally {
            oxirida()
        }
    }

    private fun simlarBilan() = JSONObject().put("simlar", simJson(simlar()))

    /** Eski saytda bu maydon yo'q — tanlanmagan bilan bir xil. */
    private fun sim(j: JSONObject): Int? = if (j.isNull("sim")) null else j.getInt("sim")

    private fun sorov(yol: String, tana: JSONObject): JSONObject {
        var u: HttpURLConnection? = null
        return aloqa({ u?.disconnect() }) {
            val s = URL("$asos/sms/$yol/").openConnection() as HttpURLConnection
            u = s
            s.connectTimeout = 20_000
            s.readTimeout = 60_000  // bepul hostda birinchi javob sekin
            s.useCaches = false
            s.setRequestProperty("User-Agent", AGENT)
            s.setRequestProperty("Authorization", "Bearer $kalit")
            s.setRequestProperty("Content-Type", "application/json")
            s.requestMethod = "POST"
            s.doOutput = true
            s.outputStream.use { it.write(tana.toString().toByteArray()) }
            val kod = s.responseCode
            val matn = (if (kod in 200..299) s.inputStream else s.errorStream)
                ?.bufferedReader()?.use { it.readText() } ?: ""
            val j = try { JSONObject(matn) } catch (e: Exception) { null }
            if (j != null && (kod in 200..299 || kod == 403)) ilova(YangiIlova.oqi(j.optJSONObject("ilova")))
            if (kod !in 200..299) throw SaytXatosi(kod, j?.optString("xato")?.ifBlank { null } ?: "Sayt xatosi ($kod)")
            j ?: throw SaytXatosi(kod, "Sayt javobi tushunarsiz.")
        }
    }
}
