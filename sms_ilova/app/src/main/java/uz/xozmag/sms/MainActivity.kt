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
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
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

private val Kok = Color(0xFF1F5FA8)
private val Yashil = Color(0xFF1B7A43)
private val Qizil = Color(0xFFB3261E)
private val Chiziq = Color(0xFFC9CED6)
private val Burchaksiz = RoundedCornerShape(0.dp)
private val OYLAR = listOf("yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul", "avgust",
    "sentyabr", "oktyabr", "noyabr", "dekabr")

class MainActivity : ComponentActivity() {
    /** Ekranga har qaytilganda oshadi — ruxsatlar va holat qayta o'qiladi. */
    private var qaytish by mutableIntStateOf(0)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            MaterialTheme(colorScheme = lightColorScheme(primary = Kok, background = Color.White)) { Ekran(qaytish) }
        }
    }

    override fun onResume() {
        super.onResume()
        qaytish++
    }
}

@Composable
private fun Ekran(qaytish: Int) {
    val c = LocalContext.current
    val s = remember { Sozlama(c) }
    var holat by remember { mutableStateOf<SaytHolati?>(null) }
    var xato by remember { mutableStateOf("") }
    val belgi = remember { belgi(s.kalit).chunked(4).joinToString("-") }
    val egasi = LocalLifecycleOwner.current

    // Ekran ochiq turganda saytda tanlansa — shu zahoti ko'rinadi
    LaunchedEffect(Unit) {
        egasi.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                try {
                    holat = withContext(Dispatchers.IO) { SaytApi(BuildConfig.SAYT, s.kalit).ulash() }
                    xato = ""
                } catch (e: SaytXatosi) {
                    if (e.kod == 403) holat = null
                    xato = when (e.kod) {
                        403 -> "SMS bu telefondan jo'natilmaydi: hali tanlanmagan"
                        404 -> "Sayt hali yangilanmagan"
                        else -> e.message ?: ""
                    }
                }
                delay(30_000)
            }
        }
    }

    Column(
        Modifier.fillMaxSize().background(Color.White).safeDrawingPadding()
            .verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween) {
            Text("Xozmag SMS", fontSize = 24.sp, fontWeight = FontWeight.Bold)
            Text("v${BuildConfig.VERSIYA}", color = Color.Gray)
        }
        val h = holat
        Quti {
            Text(telefonNomi, fontSize = 20.sp, fontWeight = FontWeight.Bold)
            Text(belgi, color = Color.Gray)
            if (h == null && xato.isEmpty()) Text("Tekshirilmoqda…", color = Color.Gray)
            if (h != null) {
                Text("✓ SMS shu telefondan jo'natiladi", color = Yashil, fontWeight = FontWeight.Bold)
                val sana = LocalDate.parse(h.keyingi)
                if (h.ochiq) Text("Hozir jo'natilmoqda")
                else Text("Keyingisi: ${sana.dayOfMonth}-${OYLAR[sana.monthValue - 1]}, soat ${Vaqt.SOAT_BOSH}:00 · " +
                    "${h.oladi} ta qarzdorga")
                if (h.jonatildi + h.qolgan + h.xato > 0)
                    Text("Shu oy ketdi: ${h.jonatildi}, qoldi: ${h.qolgan}, xato: ${h.xato}")
                Text("Kam qolgan tovarlar: har 15 daqiqada" + if (s.oxirgiQoldiq == 0L) "" else ", oxirgisi " +
                    Instant.ofEpochMilli(s.oxirgiQoldiq).atZone(Vaqt.ZONA)
                        .format(DateTimeFormatter.ofPattern("dd.MM HH:mm")), fontSize = 14.sp, color = Color.Gray)
                if (h.raqamsiz.isNotEmpty())
                    Text("Raqami yo'q, SMS bormaydi: ${h.raqamsiz.joinToString(", ")}", fontSize = 14.sp, color = Qizil)
            }
            if (xato.isNotEmpty()) Text(xato, color = Qizil)
            if (s.oxirgiXabar.isNotEmpty()) Text("Oxirgi ish: ${s.oxirgiXabar}", fontSize = 14.sp, color = Color.Gray)
        }
        Ruxsatlar(qaytish)
        SimTanlash(s, qaytish)
        SinovSms(s)
    }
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

private fun ilovaSozlamasi(c: Context) =
    Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:${c.packageName}"))

@Composable
private fun SimTanlash(s: Sozlama, qaytish: Int) {
    val c = LocalContext.current
    val royxat = remember(qaytish) { simlar(c) }
    var tanlangan by remember { mutableIntStateOf(s.sim) }
    if (royxat.size < 2 && tanlangan < 0) return
    Quti {
        Text("Qaysi SIM dan jo'natilsin", fontWeight = FontWeight.Bold)
        for (sim in listOf(Sim(-1, "Telefon standarti", -1)) + royxat) {
            Tugma((if (sim.orin == tanlangan) "✓ " else "") + sim.nom,
                rang = if (sim.orin == tanlangan) Yashil else Color.Gray) {
                s.sim = sim.orin
                tanlangan = sim.orin
            }
        }
    }
}

@Composable
private fun SinovSms(s: Sozlama) {
    val c = LocalContext.current
    val ish = rememberCoroutineScope()
    var raqam by rememberSaveable { mutableStateOf("") }
    var natija by remember { mutableStateOf("") }
    var band by remember { mutableStateOf(false) }
    val r = raqam.filter(Char::isDigit).let { if (it.length == 9) "998$it" else it }
    Quti {
        Text("Sinov SMS", fontWeight = FontWeight.Bold)
        Text("O'z raqamingizga bitta SMS jo'natib tekshiring.", fontSize = 14.sp)
        Maydon(raqam, { raqam = it }, "90 123 45 67", KeyboardType.Phone)
        Tugma(if (band) "Jo'natilmoqda…" else "Sinov SMS jo'natish",
            yoniq = !band && r.length == 12 && r.startsWith("998")) {
            band = true
            ish.launch {
                val n = SmsYuboruvchi(c, s.sim).yubor("+$r", "Xozmag SMS: sinov xabari.")
                natija = if (n.kod == Natija.JONATILDI) "SMS ketdi" else n.xato
                band = false
            }
        }
        if (natija.isNotEmpty()) Text(natija, color = if (natija == "SMS ketdi") Yashil else Qizil)
    }
}

// ---------- Umumiy bo'laklar: saytdagidek to'rtburchak va katta ----------

@Composable
private fun Quti(ichi: @Composable ColumnScope.() -> Unit) = Column(
    Modifier.fillMaxWidth().border(1.dp, Chiziq).padding(14.dp),
    verticalArrangement = Arrangement.spacedBy(6.dp), content = ichi)

@Composable
private fun Ogohlantirish(matn: String, tugma: String, bos: () -> Unit) = Column(
    Modifier.fillMaxWidth().background(Color(0xFFFDECEA)).border(1.dp, Qizil).padding(14.dp),
    verticalArrangement = Arrangement.spacedBy(8.dp)) {
    Text(matn)
    Tugma(tugma, rang = Qizil, bos = bos)
}

@Composable
private fun Tugma(matn: String, rang: Color = Kok, yoniq: Boolean = true, bos: () -> Unit) = Button(
    onClick = bos, enabled = yoniq, shape = Burchaksiz,
    colors = ButtonDefaults.buttonColors(containerColor = rang),
    modifier = Modifier.fillMaxWidth().heightIn(min = 52.dp)) { Text(matn, fontSize = 17.sp) }

@Composable
private fun Maydon(qiymat: String, ozgardi: (String) -> Unit, nom: String, tur: KeyboardType = KeyboardType.Text) =
    OutlinedTextField(qiymat, ozgardi, Modifier.fillMaxWidth(), label = { Text(nom) }, singleLine = true,
        shape = Burchaksiz, keyboardOptions = KeyboardOptions(keyboardType = tur, autoCorrectEnabled = false))
