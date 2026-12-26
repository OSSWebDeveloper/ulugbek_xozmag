package uz.xozmag.sms

import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.net.URL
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
        assertEquals("XozmagSms/1.2.0 (TECNO LH6n)", agent("1.2.0", "TECNO LH6n"))
        assertEquals("XozmagSms/1.2.0 (Android)", agent("1.2.0", "Телефон"))
        assertEquals("XozmagSms/1.2.0 (${"x".repeat(60)})", agent("1.2.0", "x\n".repeat(70)))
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
