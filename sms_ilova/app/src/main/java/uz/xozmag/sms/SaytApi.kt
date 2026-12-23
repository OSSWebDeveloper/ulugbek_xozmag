package uz.xozmag.sms

import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.SocketTimeoutException
import java.net.URL
import java.net.UnknownHostException

/** [kod] 0 — sayt bilan aloqa bo'lmadi. */
class SaytXatosi(val kod: Int, matn: String) : Exception(matn)

data class Navbat(val ochiq: Boolean, val xabarlar: List<Xabar>, val qolgan: Int)

data class SaytHolati(
    val ochiq: Boolean, val keyingi: String, val oladi: Int, val raqamsiz: List<String>, val namuna: String,
    val jonatildi: Int, val kutilmoqda: Int, val xato: Int, val xatolar: List<Pair<String, String>>,
)

/** Sayt bilan aloqa (`qarz/sms.py`). Tarmoq so'rovlari — faqat fon oqimidan chaqiriladi. */
class SaytApi(manzil: String, private val kalit: String) {
    private val asos = tartibla(manzil)

    fun ulash(login: String, parol: String, telefon: String): String =
        sorov("ulash", JSONObject().put("username", login).put("password", parol).put("telefon", telefon))
            .getString("kalit")

    fun holat(): SaytHolati {
        val j = sorov("holat", null)
        val son = j.getJSONObject("sonlar")
        val raqamsiz = j.getJSONArray("raqamsiz")
        val xatolar = j.getJSONArray("xatolar")
        return SaytHolati(
            j.getBoolean("ochiq"), j.getString("keyingi"), j.getInt("oladi"),
            (0 until raqamsiz.length()).map { raqamsiz.getString(it) }, j.getString("namuna"),
            son.optInt("jonatildi"), son.optInt("kutilmoqda") + son.optInt("berildi"), son.optInt("xato"),
            (0 until xatolar.length()).map { xatolar.getJSONObject(it) }
                .map { it.getString("nom") to it.getString("xato") },
        )
    }

    fun navbat(): Navbat {
        val j = sorov("navbat", JSONObject())
        val m = j.getJSONArray("xabarlar")
        return Navbat(j.getBoolean("ochiq"), (0 until m.length()).map { m.getJSONObject(it) }.map {
            Xabar(it.getLong("id"), it.getInt("urinish"), it.getString("telefon"), it.getString("matn"))
        }, j.getInt("qolgan"))
    }

    fun natija(natijalar: Map<String, Natija>) {
        val m = JSONArray()
        for ((belgi, n) in natijalar) {
            val (id, urinish) = belgi.split(":")
            m.put(JSONObject().put("id", id.toLong()).put("urinish", urinish.toInt())
                .put("holat", n.kod).put("xato", n.xato))
        }
        sorov("natija", JSONObject().put("natijalar", m))
    }

    private fun sorov(yol: String, tana: JSONObject?): JSONObject {
        var u: HttpURLConnection? = null
        try {
            u = URL("$asos/sms/$yol/").openConnection() as HttpURLConnection
            u.connectTimeout = 20_000
            u.readTimeout = 60_000  // bepul hostda birinchi javob sekin
            u.useCaches = false
            u.setRequestProperty("User-Agent", "XozmagSms")
            if (kalit.isNotEmpty()) u.setRequestProperty("Authorization", "Bearer $kalit")
            if (tana != null) {
                u.requestMethod = "POST"
                u.doOutput = true
                u.setRequestProperty("Content-Type", "application/json")
                u.outputStream.use { it.write(tana.toString().toByteArray()) }
            }
            val kod = u.responseCode
            val matn = (if (kod in 200..299) u.inputStream else u.errorStream)
                ?.bufferedReader()?.use { it.readText() } ?: ""
            val j = try { JSONObject(matn) } catch (e: Exception) { null }
            if (kod !in 200..299) throw SaytXatosi(kod, j?.optString("xato")?.ifBlank { null } ?: "Sayt xatosi ($kod)")
            return j ?: throw SaytXatosi(kod, "Sayt javobi tushunarsiz. Manzilni tekshiring.")
        } catch (e: UnknownHostException) {
            throw SaytXatosi(0, "Internet yo'q yoki sayt manzili noto'g'ri.")
        } catch (e: SocketTimeoutException) {
            throw SaytXatosi(0, "Sayt javob bermadi.")
        } catch (e: IOException) {
            throw SaytXatosi(0, "Sayt bilan aloqa bo'lmadi.")
        } finally {
            u?.disconnect()
        }
    }

    companion object {
        fun tartibla(manzil: String): String {
            val m = manzil.trim().trimEnd('/')
            return if ("://" in m) m else "https://$m"
        }
    }
}
