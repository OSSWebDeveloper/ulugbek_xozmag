package uz.xozmag.sms

import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.io.File
import java.net.ServerSocket
import java.net.URL
import java.security.MessageDigest
import kotlin.concurrent.thread
import java.time.ZonedDateTime

class VaqtTest {
    private fun v(oy: Int, kun: Int, soat: Int, daq: Int = 0): ZonedDateTime =
        ZonedDateTime.of(2027, oy, kun, soat, daq, 0, 0, Vaqt.ZONA)

    @Test fun oyna() {
        assertFalse(Vaqt.ochiq(v(1, 2, 12)))
        assertFalse(Vaqt.ochiq(v(1, 3, 9, 59)))
        assertTrue(Vaqt.ochiq(v(1, 3, 10)))
        assertTrue(Vaqt.ochiq(v(1, 5, 19, 59)))
        assertFalse(Vaqt.ochiq(v(1, 5, 20)))
    }

    @Test fun keyingi() {
        assertEquals(v(1, 3, 10), Vaqt.keyingiOchilish(v(1, 1, 0)))
        assertEquals(v(1, 4, 10), Vaqt.keyingiOchilish(v(1, 3, 20)))
        assertEquals(v(2, 3, 10), Vaqt.keyingiOchilish(v(1, 5, 20)))
        assertEquals(ZonedDateTime.of(2028, 1, 3, 10, 0, 0, 0, Vaqt.ZONA), Vaqt.keyingiOchilish(v(12, 23, 14)))
    }

    @Test fun qoldiq_kunduzi_har_kuni_kechasi_yoq() {
        assertFalse(Vaqt.qoldiqOchiq(v(6, 20, 6, 59)))
        assertTrue(Vaqt.qoldiqOchiq(v(6, 20, 7)))
        assertFalse(Vaqt.qoldiqOchiq(v(6, 20, 22)))
        assertEquals(v(6, 20, 12, 15), Vaqt.keyingiQoldiq(v(6, 20, 12), 15))
        assertEquals(v(7, 1, 7), Vaqt.keyingiQoldiq(v(6, 30, 21, 50), 15))
        assertEquals(v(6, 20, 7), Vaqt.keyingiQoldiq(v(6, 19, 23, 50), 15))
        assertEquals(v(6, 20, 7), Vaqt.keyingiQoldiq(v(6, 20, 3), 15))
    }
}

class DaftarTest {
    private var disk = "[]"
    private fun daftar() = Daftar({ disk }, { disk = it })
    private fun x(id: Long, u: Int = 1) = Xabar(id, u, "+998901234567", "salom")

    @Test fun ortada_ochib_qolsa_nomalum_boladi() {
        daftar().boshlandi(x(1))
        assertEquals(mapOf("1:1" to Natija(Natija.NOMALUM)), daftar().aytilmagan())
        assertTrue(daftar().bormi(x(1)))
        assertFalse(daftar().bormi(x(1, 2)))
    }

    @Test fun aytilgani_qayta_aytilmaydi() {
        val d = daftar()
        d.boshlandi(x(1)); d.tugadi(x(1), Natija.OK); d.aytildi(listOf("1:1"))
        assertTrue(d.aytilmagan().isEmpty())
        d.qaytaAyt(x(1))
        assertEquals(mapOf("1:1" to Natija.OK), d.aytilmagan())
    }

    @Test fun daftar_cheksiz_osmaydi_lekin_aytilmagani_ochmaydi() {
        val d = daftar()
        d.boshlandi(x(0))
        for (i in 1L..700L) { d.boshlandi(x(i)); d.aytildi(listOf("$i:1")) }
        assertTrue(d.bormi(x(0)))
        assertFalse(d.bormi(x(5)))
        assertTrue(d.bormi(x(700)))
    }

    @Test fun buzuq_fayl() {
        disk = "%%%"
        assertTrue(daftar().aytilmagan().isEmpty())
    }
}

class AgentTest {
    @Test fun sarlavhaga_sigadi() {
        assertEquals("${BuildConfig.AGENT}/1.2.0 (TECNO LH6n)", agent("1.2.0", "TECNO LH6n"))
        assertEquals("${BuildConfig.AGENT}/1.2.0 (Android)", agent("1.2.0", "Телефон"))
        assertEquals("${BuildConfig.AGENT}/1.2.0 (${"x".repeat(60)})", agent("1.2.0", "x\n".repeat(70)))
    }
}

class SimTest {
    private val ikkita = listOf(Sim(0, "SIM 1: Ish", 3, "Uzmobile"), Sim(1, "SIM 2: Uy", 7, "+998901234567"))

    @Test fun saytga_raqam_ketmaydi() {
        val m = simJson(ikkita) as JSONArray
        assertEquals(listOf("3 1 Uzmobile", "7 2 "), (0 until m.length()).map { m.getJSONObject(it) }
            .map { "${it.getInt("id")} ${it.getInt("orin")} ${it.getString("nom")}" })
        assertEquals(3, m.getJSONObject(1).length())
        assertEquals("null", simJson(null).toString())
    }

    @Test fun tanlangan_sim_bolmasa_jonatilmaydi() {
        assertEquals(null, simMuammosi(null, null))
        assertEquals(null, simMuammosi(null, ikkita))
        assertEquals(null, simMuammosi(7, ikkita))
        assertEquals("Saytda tanlangan SIM karta telefonda yo'q", simMuammosi(8, ikkita))
        assertEquals("Saytda tanlangan SIM karta telefonda yo'q", simMuammosi(3, emptyList()))
        assertEquals("SIM kartalarni ko'rishga ruxsat berilmagan", simMuammosi(3, null))
    }
}

class YangilashTest {
    private val apk = ByteArray(200_000) { (it % 251).toByte() }
    private val y = YangiIlova("99.0.0", xesh(apk), apk.size.toLong())
    private fun xesh(b: ByteArray) = MessageDigest.getInstance("SHA-256").digest(b).joinToString("") { "%02x".format(it) }

    @Test fun eskirganini_biladi() {
        fun e(hozirgi: String, saytda: String) = eskirganmi(hozirgi, y.copy(versiya = saytda))
        assertTrue(e("1.5.0", "1.5.1"))
        assertTrue(e("1.9.0", "1.10.0"))
        assertFalse(e("1.5.0", "1.5.0"))
        assertFalse(e("1.10.0", "1.9.9"))
        assertFalse(eskirganmi("1.5.0", null))
    }

    @Test fun buzuq_malumot_hisobga_olinmaydi() {
        val x = "a".repeat(64)
        fun j(v: Any, s: Any, h: Any) = YangiIlova.oqi(JSONObject().put("versiya", v).put("sha256", s).put("hajm", h))
        assertEquals(YangiIlova("1.6.0", x, 5), j("1.6.0", x, 5))
        assertEquals(j("1.6.0", x, 5), YangiIlova.oqi(JSONObject(j("1.6.0", x, 5)!!.json())))
        for (b in listOf(j("1.6", x, 5), j("../1", x, 5), j("1.6.0", "x", 5), j("1.6.0", x, 0), j("1.6.0", x, "katta"),
            j("1.6.0", x, 1L shl 40), YangiIlova.oqi(null), YangiIlova.oqi(JSONObject()))) assertEquals(null, b)
    }

    @Test fun kuniga_bir_marta_kunduzi_eslatadi() {
        val v = ZonedDateTime.of(2027, 1, 6, 12, 0, 0, 0, Vaqt.ZONA)
        fun ms(t: ZonedDateTime) = t.toInstant().toEpochMilli()
        assertTrue(eslatishKerak(y, v, 0, 0))
        assertFalse(eslatishKerak(y, v, ms(v.minusHours(3)), 0))
        assertTrue(eslatishKerak(y, v, ms(v.minusHours(21)), 0))
        assertTrue(eslatishKerak(y, v, ms(v.plusDays(3)), 0))      // telefon soati orqaga surilgan
        assertFalse(eslatishKerak(y, v.withHour(8), 0, 0))
        assertFalse(eslatishKerak(y, v.withHour(21), 0, 0))
        // Saytda «Yangilash» bosildi: vaqtga qaramay darrov, lekin har bosilganga bittadan
        val s = y.copy(soralgan = 500)
        assertTrue(eslatishKerak(s, v.withHour(23), ms(v.withHour(22)), 0))
        assertFalse(eslatishKerak(s, v.withHour(23), ms(v.withHour(22)), 500))
        assertTrue(eslatishKerak(s.copy(soralgan = 600), v, ms(v), 500))
    }

    @Test fun yuklangan_fayl_tekshiriladi() {
        val fayl = File.createTempFile("ilova", ".apk").apply { delete() }
        val foiz = mutableListOf<Long>()
        saqla(apk.inputStream(), y, fayl) { foiz += it }
        assertTrue(butunmi(fayl, y))
        assertEquals(apk.size.toLong(), foiz.last())
        fayl.delete()
        val almashgan = apk.clone().also { it[7] = 0 }
        for (b in listOf(almashgan, apk.copyOf(1000), apk + 1, ByteArray(0))) {
            try { saqla(b.inputStream(), y, fayl) {}; error("buzuq fayl o'tib ketdi") } catch (e: SaytXatosi) {}
            assertFalse(fayl.exists())
            assertFalse(File(fayl.path + ".chala").exists())
        }
    }

    /** Hamma so'rovga bitta javob beradigan sayt. */
    private fun soxtaSayt(kod: Int, javob: (String) -> String, ish: (String) -> Unit) = ServerSocket(0).use { s ->
        thread(isDaemon = true) {
            try { while (true) s.accept().use { u ->
                val o = u.getInputStream().bufferedReader()
                val yol = o.readLine().split(" ")[1]
                var uzun = 0
                while (true) { val q = o.readLine(); if (q.isNullOrEmpty()) break
                    if (q.startsWith("Content-Length:", true)) uzun = q.substringAfter(":").trim().toInt() }
                repeat(uzun) { o.read() }
                val t = javob(yol).toByteArray()
                u.getOutputStream().run {
                    write("HTTP/1.1 $kod X\r\nContent-Length: ${t.size}\r\nConnection: close\r\n\r\n".toByteArray() + t); flush() }
            } } catch (e: java.io.IOException) {}
        }
        ish("http://127.0.0.1:${s.localPort}")
    }

    /** ENG MUHIMI: ilova eskirgan bo'lsa ham SMS ketaveradi, buzuq ma'lumot ham xalaqit bermaydi. */
    @Test fun eski_ilovada_ham_sms_ketadi() {
        for ((ilova, kutilgan) in listOf(y.json() to y, """{"versiya": 5}""" to null, "[]" to null, "null" to null)) {
            var disk = "[]"
            var kelgan: YangiIlova? = null
            val ketgan = mutableListOf<Long>()
            soxtaSayt(200, { yol ->
                if (yol.endsWith("natija/")) """{"ok": true, "ilova": $ilova}"""
                else """{"ochiq": true, "sim": null, "qolgan": 0, "ilova": $ilova, "xabarlar": [
                    {"id": 1, "urinish": 1, "telefon": "+998900000001", "matn": "a"},
                    {"id": 2, "urinish": 1, "telefon": "+998900000002", "matn": "b"}]}"""
            }) { asos ->
                val api = SaytApi(asos, "a".repeat(64), "", { kelgan = it }) { null }
                val x = runBlocking { Motor(api, Daftar({ disk }, { disk = it }), { ketgan += it.id; Natija.OK }, tanaffus = 0).ishla() }
                assertEquals(2, x.jonatildi)
            }
            assertEquals(kutilgan, kelgan)
            assertEquals(eskirganmi(BuildConfig.VERSIYA, kelgan), kutilgan != null)
            assertEquals(listOf(1L, 2L), ketgan)
        }
    }

    @Test fun tanlanmagan_telefon_ham_biladi() {
        var kelgan: YangiIlova? = null
        soxtaSayt(403, { """{"xato": "Bu telefon tanlanmagan.", "ilova": ${y.json()}}""" }) { asos ->
            try { SaytApi(asos, "a".repeat(64), "", { kelgan = it }) { null }.ulash(); error("403 bo'lmadi") }
            catch (e: SaytXatosi) { assertEquals(403, e.kod) }
        }
        assertEquals(y, kelgan)
    }
}

/** Haqiqiy Django sayti bilan: `py -3 sms_ilova/sinov_server.py` ishlab turganda. SMS soxta. */
class SaytBilanTest {
    private val asos = System.getenv("XOZMAG_SINOV") ?: ""
    private var disk = "[]"
    private var disk2 = "[]"
    private val daftar = Daftar({ disk }, { disk = it })
    private val ketgan = mutableListOf<Xabar>()
    private var simlar: List<Sim>? = listOf(Sim(0, "SIM 1", 3, "Uzmobile"), Sim(1, "SIM 2", 7, "Beeline"))
    private fun sinov(buyruq: String) = URL("$asos/sinov/$buyruq/").readText()
    private fun motor(api: SaytApi, jonat: suspend (Xabar) -> Natija = { ketgan += it; Natija.OK }) =
        Motor(api, daftar, jonat, tanaffus = 0)

    @Test fun toliq_yol() = runBlocking {
        assumeTrue("Sinov serveri yo'q", asos.isNotEmpty())
        sinov("boshla")  // 15 ta raqamli, 1 ta raqamsiz qarzdor
        val api = SaytApi(asos, "a".repeat(64)) { simlar }
        try { motor(api).ishla(); error("tanlanmagan telefon navbat oldi") } catch (e: SaytXatosi) {
            assertEquals(403, e.kod)
        }
        sinov("tanla/${belgi("a".repeat(64))}")
        assertEquals(15, api.ulash().oladi)
        assertEquals(1, api.ulash().raqamsiz.size)

        // 1-qism: 12 ta; natija saytga yetmay qolsa ham SMS takrorlanmaydi
        val a = motor(api).ishla()
        assertEquals(listOf(12, 0), listOf(a.jonatildi, a.xato))
        assertEquals(3, a.qolgan)

        // 2-qism: SIM ishlamayapti — uchtasidan keyin to'xtaydi
        val b = motor(api) { Natija(Natija.XATO, "SIM da aloqa yo'q") }.ishla()
        assertEquals(3, b.xato)
        assertEquals(125L, b.keyinDaqiqa)
        assertEquals(0, motor(api).ishla().jonatildi)

        // 2 soat o'tgach qolgani ketadi. SMS ketib, aytishdan oldin ilova o'chib qoldi deylik
        sinov("ikki_soat")
        val navbat = api.navbat()
        assertEquals(3, navbat.xabarlar.size)
        for (x in navbat.xabarlar.take(2)) { daftar.boshlandi(x); ketgan += x; daftar.tugadi(x, Natija.OK) }
        sinov("ikki_soat")
        val d = motor(api).ishla()
        assertEquals(1, d.jonatildi)

        assertEquals(15, ketgan.size)
        assertEquals(15, ketgan.map { it.telefon }.toSet().size)
        assertEquals(15, api.ulash().jonatildi)
        assertTrue(daftar.aytilmagan().isEmpty())

        val yangi = SaytApi(asos, "b".repeat(64)) { simlar }
        sinov("tanla/${belgi("b".repeat(64))}")
        try { motor(api).ishla(); error("eski telefon uzilmadi") } catch (e: SaytXatosi) { assertEquals(403, e.kod) }
        assertEquals(0, motor(yangi).ishla().jonatildi)
    }

    /** Sayt yangi versiyani aytadi, APK login'siz yuklanadi va tekshiruvdan o'tadi; SMS esa ketaveradi. */
    @Test fun yangi_versiya() = runBlocking {
        assumeTrue("Sinov serveri yo'q", asos.isNotEmpty())
        sinov("boshla")
        var yangi: YangiIlova? = null
        val kalit = "e".repeat(64)
        val api = SaytApi(asos, kalit, "", { yangi = it }) { simlar }
        try { api.ulash() } catch (e: SaytXatosi) { assertEquals(403, e.kod) }
        assertEquals(null, yangi)
        sinov("ilova/99.0.0")
        try { api.ulash() } catch (e: SaytXatosi) { assertEquals(403, e.kod) }
        assertTrue(eskirganmi(BuildConfig.VERSIYA, yangi))
        val fayl = File.createTempFile("ilova", ".apk")
        SaytApi.apk(asos) { saqla(it, yangi!!, fayl) {} }
        assertTrue(butunmi(fayl, yangi!!))
        fayl.delete()
        sinov("tanla/${belgi(kalit)}")
        assertEquals(0L, yangi!!.soralgan)
        sinov("yangila/${belgi(kalit)}")
        assertEquals(12, motor(api).ishla().jonatildi)
        assertTrue(yangi!!.soralgan > 0)
    }

    /** SIM saytda tanlanadi; u telefondan olinsa SMS to'xtaydi, qaytarilsa o'zi davom etadi. */
    @Test fun saytda_tanlangan_sim() = runBlocking {
        assumeTrue("Sinov serveri yo'q", asos.isNotEmpty())
        sinov("boshla")
        val kalit = "d".repeat(64)
        sinov("tanla/${belgi(kalit)}")
        val api = SaytApi(asos, kalit) { simlar }
        assertEquals(null, api.ulash().sim)
        sinov("sim/${belgi(kalit)}/7")
        assertEquals(7, api.ulash().sim)

        val ikkalasi = simlar
        for (yoq in listOf(ikkalasi!!.take(1), emptyList(), null)) {
            simlar = yoq
            val x = motor(api).ishla()
            assertEquals(listOf(0, 0, 16), listOf(x.jonatildi, x.xato, x.qolgan))
        }
        simlar = ikkalasi
        assertEquals(12, motor(api).ishla().jonatildi)
        assertEquals(setOf<Int?>(7), ketgan.map { it.sim }.toSet())
    }

    /** Kam qolgan tovar: bitta SMS, ikki navbatning raqamlari aralashmaydi. */
    @Test fun kam_qolgan_tovar() = runBlocking {
        assumeTrue("Sinov serveri yo'q", asos.isNotEmpty())
        sinov("boshla")
        val kalit = "c".repeat(64)
        sinov("tanla/${belgi(kalit)}")
        val qoldiqDaftari = Daftar({ disk2 }, { disk2 = it })
        fun qoldiq(natija: Natija = Natija.OK) =
            Motor(SaytApi(asos, kalit, SaytApi.QOLDIQ) { simlar }, qoldiqDaftari, { ketgan += it; natija }, tanaffus = 0)

        assertEquals(0, qoldiq().ishla().jonatildi)
        sinov("qoldiq/4")       // chiziq 5
        assertEquals(1, qoldiq(Natija(Natija.XATO, "SIM da aloqa yo'q")).ishla().xato)
        assertEquals(0, qoldiq().ishla().jonatildi)
        sinov("ikki_soat")
        assertEquals(1, qoldiq().ishla().jonatildi)
        assertEquals("Xozmag, kam qolgan tovarlar: Sinov tovar - 4 dona.", ketgan.last().matn)
        assertEquals("+998900000099", ketgan.last().telefon)
        sinov("ikki_soat")
        assertEquals(0, qoldiq().ishla().jonatildi)

        sinov("qoldiq/50")
        assertEquals(0, qoldiq().ishla().jonatildi)
        sinov("qoldiq/0")
        assertEquals(1, qoldiq().ishla().jonatildi)
        assertTrue(ketgan.last().matn.endsWith("Sinov tovar - tugadi."))
        assertTrue(qoldiqDaftari.aytilmagan().isEmpty())
        assertEquals(12, motor(SaytApi(asos, kalit) { simlar }).ishla().jonatildi)     // qarzdorlar navbati o'z holicha
    }
}
