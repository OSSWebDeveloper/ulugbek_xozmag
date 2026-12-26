package uz.xozmag.sms

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Text
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.concurrent.futures.await
import androidx.core.content.IntentCompat
import androidx.core.content.PackageManagerCompat
import androidx.core.content.UnusedAppRestrictionsConstants
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.time.Instant
import java.time.LocalDate
import java.time.format.DateTimeFormatter

private val OYLAR = listOf("yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul", "avgust",
    "sentyabr", "oktyabr", "noyabr", "dekabr")

class MainActivity : ComponentActivity() {
    /** Ekranga har qaytilganda oshadi — ruxsatlar va holat qayta o'qiladi. */
    private var qaytish by mutableIntStateOf(0)

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        setContent {
            Mavzu { Ekran(qaytish) }
        }
    }

    override fun onResume() {
        super.onResume()
        qaytish++
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun Ekran(qaytish: Int) {
    val c = LocalContext.current
    val s = remember { Sozlama(c) }
    var holat by remember { mutableStateOf<SaytHolati?>(null) }
    var xato by remember { mutableStateOf("") }
    var yangi by remember { mutableStateOf(s.yangiIlova) }
    val belgi = remember { belgi(s.kalit).chunked(4).joinToString("-") }
    val egasi = LocalLifecycleOwner.current

    val ish = rememberCoroutineScope()
    var yangilanmoqda by remember { mutableStateOf(false) }
    var tortildi by remember { mutableIntStateOf(0) }

    suspend fun saytdanOl() {
        try {
            holat = withContext(Dispatchers.IO) { saytApi(c, s).ulash() }
            xato = ""
        } catch (e: SaytXatosi) {
            if (e.kod == 403) holat = null
            xato = when (e.kod) {
                403 -> "SMS bu telefondan jo'natilmaydi: hali tanlanmagan"
                404 -> "Sayt hali yangilanmagan"
                else -> e.message ?: ""
            }
        }
        yangi = s.yangiIlova
    }

    // Ekran ochiq turganda saytda tanlansa — shu zahoti ko'rinadi
    LaunchedEffect(Unit) {
        egasi.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                saytdanOl()
                delay(30_000)
            }
        }
    }

    // Pastga tortib yangilash. Bu faqat holatni o'qiydi, SMS jo'natmaydi
    PullToRefreshBox(
        isRefreshing = yangilanmoqda,
        onRefresh = {
            yangilanmoqda = true
            ish.launch {
                try {
                    val kamida = launch { delay(600) }  // javob darrov kelsa ham aylana ko'rinib ulgursin
                    saytdanOl()
                    kamida.join()
                    tortildi++                  // ruxsatlar va SIM ham qayta o'qiladi
                } finally {
                    yangilanmoqda = false
                }
            }
        },
        modifier = Modifier.fillMaxSize().background(rang.fon).safeDrawingPadding(),
    ) { Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Belgicha(R.drawable.ic_dokon)
            Column(Modifier.weight(1f)) {
                Text(BuildConfig.NOMI, fontSize = 22.sp, fontWeight = FontWeight.Bold, color = rang.matn)
                Izoh("$telefonNomi · v${BuildConfig.VERSIYA}")
            }
        }

        // Eski versiyada ekranda faqat yangilash turadi; fondagi ish esa to'xtamaydi
        yangi?.let {
            YangilashOynasi(it)
            Izoh("Belgisi: $belgi")
            return@Column
        }

        val h = holat
        when {
            h != null && xato.isEmpty() -> Eslatma(R.drawable.ic_tasdiq,
                if (h.ochiq) "SMS hozir jo'natilmoqda" else "SMS shu telefondan ketadi", rang.tasdiq, "Belgisi: $belgi")
            xato.isNotEmpty() -> Eslatma(R.drawable.ic_ogoh, xato, rang.xato, "Belgisi: $belgi")
            else -> Eslatma(R.drawable.ic_sms, "Tekshirilmoqda…", rang.matn2, "Belgisi: $belgi")
        }
        Ruxsatlar(qaytish + tortildi)
        val royxat = remember(qaytish, tortildi, h) { simlar(c) }
        val simXatosi = simMuammosi(h?.sim, royxat)
        if (simXatosi != null) Ogohlantirish("$simXatosi. SMS to'xtab turibdi", "Ilova ruxsatlari") {
            c.startActivity(ilovaSozlamasi(c))
        }
        if (h != null) {
            Quti(R.drawable.ic_odamlar, "Qarzdorlarga SMS") {
                val sana = LocalDate.parse(h.keyingi)
                if (!h.ochiq) Satr("Keyingisi", "${sana.dayOfMonth}-${OYLAR[sana.monthValue - 1]}, ${Vaqt.SOAT_BOSH}:00")
                Satr("Kimga", if (h.oladi > 0) "${h.oladi} ta qarzdorga" else "hozircha hech kimga")
                if (h.jonatildi + h.qolgan + h.xato > 0) {
                    Satr("Shu oy ketdi", "${h.jonatildi} ta", rang.tasdiq)
                    if (h.qolgan > 0) Satr("Navbatda", "${h.qolgan} ta")
                    if (h.xato > 0) Satr("Ketmadi", "${h.xato} ta", rang.xato)
                }
                if (h.raqamsiz.isNotEmpty())
                    Izoh("Raqami yo'q, SMS bormaydi: ${h.raqamsiz.joinToString(", ")}", rang.ogoh)
            }
            Quti(R.drawable.ic_quti, "Kam qolgan tovarlar") {
                Satr("Tekshiruv", "har 15 daqiqada")
                Satr("Oxirgisi", if (s.oxirgiQoldiq == 0L) "hali bo'lmagan" else
                    Instant.ofEpochMilli(s.oxirgiQoldiq).atZone(Vaqt.ZONA)
                        .format(DateTimeFormatter.ofPattern("dd.MM HH:mm")))
            }
        }
        if (s.oxirgiXabar.isNotEmpty()) Izoh("Oxirgi ish: ${s.oxirgiXabar}")
        SimTanlash(s, royxat.orEmpty(), h?.sim)
        SinovSms(s, h?.sim)
    } }
}

/** Yetishmayotgan ruxsatlar: hammasi berilgan bo'lsa hech narsa ko'rinmaydi. */
@SuppressLint("BatteryLife")
@Composable
private fun Ruxsatlar(qaytish: Int) {
    val c = LocalContext.current
    var soraldi by remember { mutableIntStateOf(0) }
    val sora = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { soraldi++ }
    val och = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { soraldi++ }
    val sms = remember(qaytish, soraldi) { ruxsatBor(c, Manifest.permission.SEND_SMS) }
    val batareya = remember(qaytish, soraldi) {
        c.getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(c.packageName)
    }
    var olinadi by remember { mutableStateOf(false) }
    LaunchedEffect(qaytish, soraldi) {
        olinadi = try {
            PackageManagerCompat.getUnusedAppRestrictionsStatus(c).await() in listOf(
                UnusedAppRestrictionsConstants.API_30_BACKPORT, UnusedAppRestrictionsConstants.API_30,
                UnusedAppRestrictionsConstants.API_31)
        } catch (e: Exception) {
            false
        }
    }
    LaunchedEffect(Unit) {
        val kerak = mutableListOf(Manifest.permission.SEND_SMS, Manifest.permission.READ_PHONE_STATE)
        if (Build.VERSION.SDK_INT >= 33) kerak += Manifest.permission.POST_NOTIFICATIONS
        if (kerak.any { !ruxsatBor(c, it) }) sora.launch(kerak.toTypedArray())
    }

    if (!sms) Ogohlantirish("SMS jo'natishga ruxsat berilmagan", "Sozlamadan ruxsat berish") {
        och.launch(ilovaSozlamasi(c))
    }
    if (!batareya) Ogohlantirish("Batareya tejash ilovani uxlatib qo'yishi mumkin", "Cheklovni olib tashlash") {
        och.launch(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:${c.packageName}")))
    }
    if (olinadi) Ogohlantirish(
        "Ilova uzoq ochilmasa Android SMS ruxsatini qaytarib oladi. Keyingi sahifada «ishlatilmasa " +
            "to'xtatish» (Pause app activity if unused) ni o'chiring", "Sahifani ochish") {
        och.launch(IntentCompat.createManageUnusedAppRestrictionsIntent(c, c.packageName))
    }
}

@Composable
private fun Ogohlantirish(matn: String, tugma: String, bos: () -> Unit) =
    Eslatma(R.drawable.ic_ogoh, matn, rang.ogoh) { Tugma(tugma, bos = bos) }

private fun ilovaSozlamasi(c: Context) =
    Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:${c.packageName}"))

@Composable
private fun SimTanlash(s: Sozlama, royxat: List<Sim>, saytdagi: Int?) {
    var tanlangan by remember { mutableIntStateOf(s.sim) }
    if (saytdagi != null) {
        val sim = royxat.firstOrNull { it.id == saytdagi } ?: return
        Quti(R.drawable.ic_sms, "Qaysi SIM dan jo'natiladi") { Satr("Saytda tanlangan", sim.nom) }
        return
    }
    if (royxat.size < 2 && tanlangan < 0) return
    Quti(R.drawable.ic_sms, "Qaysi SIM dan jo'natilsin") {
        for (sim in listOf(Sim(-1, "Telefon standarti", -1)) + royxat) {
            Tugma((if (sim.orin == tanlangan) "✓ " else "") + sim.nom,
                asosiy = sim.orin == tanlangan) {
                s.sim = sim.orin
                tanlangan = sim.orin
            }
        }
    }
}

@Composable
private fun SinovSms(s: Sozlama, sim: Int?) {
    val c = LocalContext.current
    val ish = rememberCoroutineScope()
    var raqam by rememberSaveable { mutableStateOf("") }
    var natija by remember { mutableStateOf("") }
    var band by remember { mutableStateOf(false) }
    val r = raqam.filter(Char::isDigit).let { if (it.length == 9) "998$it" else it }
    Quti(R.drawable.ic_sms, "Sinov SMS") {
        Izoh("O'z raqamingizga bitta SMS jo'natib tekshiring.")
        Maydon(raqam, { raqam = it }, "90 123 45 67", KeyboardType.Phone)
        Tugma(if (band) "Jo'natilmoqda…" else "Sinov SMS jo'natish",
            yoniq = !band && r.length == 12 && r.startsWith("998")) {
            band = true
            ish.launch {
                val n = SmsYuboruvchi(c, s.sim).yubor("+$r", "${BuildConfig.NOMI}: sinov xabari.", sim)
                natija = if (n.kod == Natija.JONATILDI) "SMS ketdi" else n.xato
                band = false
            }
        }
        if (natija.isNotEmpty()) Izoh(natija, if (natija == "SMS ketdi") rang.tasdiq else rang.xato)
    }
}
