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
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.concurrent.futures.await
import androidx.core.content.IntentCompat
import androidx.core.content.PackageManagerCompat
import androidx.core.content.UnusedAppRestrictionsConstants
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.time.LocalDate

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
    var ulangan by remember { mutableStateOf(s.kalit.isNotEmpty()) }
    Column(
        Modifier.fillMaxSize().background(Color.White).safeDrawingPadding()
            .verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween) {
            Text("Xozmag SMS", fontSize = 24.sp, fontWeight = FontWeight.Bold)
            Text("v${BuildConfig.VERSIYA}", color = Color.Gray)
        }
        if (ulangan) Asosiy(s, qaytish) { ulangan = false } else Kirish(s) { ulangan = true }
    }
}

@Composable
private fun Kirish(s: Sozlama, ulandi: () -> Unit) {
    val c = LocalContext.current
    val ish = rememberCoroutineScope()
    var manzil by rememberSaveable { mutableStateOf(s.manzil.removePrefix("https://")) }
    var login by rememberSaveable { mutableStateOf("") }
    var parol by remember { mutableStateOf("") }
    var xato by remember { mutableStateOf("") }
    var band by remember { mutableStateOf(false) }

    Text("Saytga kiradigan login va parolingizni yozing.")
    Maydon(manzil, { manzil = it }, "Sayt", KeyboardType.Uri)
    Maydon(login, { login = it }, "Login")
    Maydon(parol, { parol = it }, "Parol", KeyboardType.Password)
    if (xato.isNotEmpty()) Text(xato, color = Qizil)
    Tugma(if (band) "Ulanmoqda…" else "Ulash", yoniq = !band && login.isNotBlank() && parol.isNotEmpty()) {
        band = true
        ish.launch {
            try {
                val toliq = SaytApi.tartibla(manzil)
                val kalit = withContext(Dispatchers.IO) {
                    SaytApi(toliq, "").ulash(login.trim(), parol, "${Build.MANUFACTURER} ${Build.MODEL}")
                }
                s.manzil = toliq
                s.kalit = kalit
                Reja.qoy(c)
                ulandi()
            } catch (e: SaytXatosi) {
                xato = e.message ?: ""
            } finally {
                band = false
            }
        }
    }
}

@Composable
private fun Asosiy(s: Sozlama, qaytish: Int, uzildi: () -> Unit) {
    val c = LocalContext.current
    val ish = rememberCoroutineScope()
    var holat by remember { mutableStateOf<SaytHolati?>(null) }
    var xato by remember { mutableStateOf("") }
    var yangila by remember { mutableIntStateOf(0) }
    var uzish by remember { mutableStateOf(false) }

    Ruxsatlar(qaytish)

    LaunchedEffect(qaytish, yangila) {
        try {
            holat = withContext(Dispatchers.IO) { SaytApi(s.manzil, s.kalit).holat() }
            xato = ""
        } catch (e: SaytXatosi) {
            xato = e.message ?: ""
            if (e.kod == 401) {
                s.kalit = ""
                Reja.toxtat(c)
                uzildi()
            }
        }
    }

    val h = holat
    if (xato.isNotEmpty()) Text(xato, color = Qizil)
    if (h == null) {
        if (xato.isEmpty()) Text("Yuklanmoqda…", color = Color.Gray)
    } else {
        Quti {
            val sana = LocalDate.parse(h.keyingi)
            Text(if (h.ochiq) "Hozir jo'natilmoqda" else "Keyingi SMS", color = Color.Gray)
            Text("${sana.dayOfMonth}-${OYLAR[sana.monthValue - 1]}, soat ${Vaqt.SOAT_BOSH}:00",
                fontSize = 22.sp, fontWeight = FontWeight.Bold)
            Text("Hozirgi hisobda ${h.oladi} ta qarzdorga boradi")
            if (h.namuna.isNotEmpty()) {
                Text("SMS matni:", color = Color.Gray)
                Text("«${h.namuna}»")
            }
        }
        if (h.jonatildi + h.kutilmoqda + h.xato > 0) Quti {
            Text("Shu oy", fontWeight = FontWeight.Bold)
            Text("Jo'natildi: ${h.jonatildi}", color = Yashil)
            if (h.kutilmoqda > 0) Text(if (h.ochiq) "Navbatda: ${h.kutilmoqda}" else "Jo'natilmay qoldi: ${h.kutilmoqda}")
            if (h.xato > 0) Text("Xato: ${h.xato}", color = Qizil)
            for ((nom, x) in h.xatolar) Text("$nom — $x", fontSize = 14.sp)
        }
        if (h.raqamsiz.isNotEmpty()) Quti {
            Text("Telefon raqami yo'q yoki noto'g'ri: ${h.raqamsiz.size} ta", fontWeight = FontWeight.Bold, color = Qizil)
            Text("Ularga SMS bormaydi. Raqamini saytda qarzdor kartasiga yozing.", fontSize = 14.sp)
            for (nom in h.raqamsiz) Text(nom, fontSize = 14.sp)
        }
        if (h.ochiq) Tugma("Hozir jo'natish") { Reja.ishniBoshla(c) }
    }
    if (s.oxirgiXabar.isNotEmpty()) Text("Oxirgi ish: ${s.oxirgiXabar}", fontSize = 14.sp, color = Color.Gray)
    Tugma("Yangilash", rang = Color.Gray) { yangila++ }

    SimTanlash(s, qaytish)
    SinovSms(s, h?.namuna.orEmpty())

    Tugma(if (uzish) "Aniqmi? SMS lar ketmay qoladi" else "Saytdan uzish", rang = if (uzish) Qizil else Color.Gray) {
        if (uzish) {
            s.kalit = ""
            Reja.toxtat(c)
            uzildi()
        } else uzish = true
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
private fun SinovSms(s: Sozlama, namuna: String) {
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
                val n = SmsYuboruvchi(c, s.sim).yubor("+$r", namuna.ifEmpty { "Xozmag SMS: sinov xabari." })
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
        shape = Burchaksiz, keyboardOptions = KeyboardOptions(keyboardType = tur, autoCorrectEnabled = false),
        visualTransformation = if (tur == KeyboardType.Password) PasswordVisualTransformation()
        else androidx.compose.ui.text.input.VisualTransformation.None)
