package uz.xozmag.sms

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.core.content.FileProvider
import androidx.core.content.pm.PackageInfoCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.io.InputStream
import java.security.MessageDigest
import java.time.ZonedDateTime

/*
 * Ilova eskirganini saytdan biladi (`qarz/sms_ilova.py`) va yangilanmaguncha ekranini to'sadi.
 *
 * Bu faqat EKRANGA tegishli: fondagi SMS jo'natish eski versiyada ham davom etadi, chunki do'kon
 * telefoniga oylab hech kim qaramasligi mumkin. Motor va Reja bu yerdagi hech narsaga qaramaydi.
 */

/** Saytda turgan eng yangi ilova. [soralgan] — saytda shu telefon uchun «Yangilash» bosilgan vaqt, 0 — bosilmagan. */
data class YangiIlova(val versiya: String, val sha256: String, val hajm: Long, val soralgan: Long = 0) {

    fun json(): String = JSONObject().put("versiya", versiya).put("sha256", sha256).put("hajm", hajm)
        .put("soralgan", soralgan).toString()

    companion object {
        /** Kelmagan yoki buzuq ma'lumot — null: ilova odatdagidek ishlayveradi. */
        fun oqi(j: JSONObject?): YangiIlova? = try {
            j?.let { YangiIlova(it.getString("versiya"), it.getString("sha256"), it.getLong("hajm"), it.optLong("soralgan")) }
                ?.takeIf { versiyaKodi(it.versiya) != null && it.sha256.matches(Regex("[0-9a-f]{64}")) &&
                    it.hajm in 1..ENG_KATTA }
        } catch (e: Exception) {
            null
        }

        private const val ENG_KATTA = 100L * 1024 * 1024
    }
}

/** build.gradle.kts dagi versionCode bilan bir xil; versiyaga o'xshamasa null. */
fun versiyaKodi(v: String): Int? =
    if (!v.matches(Regex("""\d{1,3}\.\d{1,2}\.\d{1,2}"""))) null
    else v.split(".").map(String::toInt).let { (a, b, c) -> a * 10000 + b * 100 + c }

fun eskirganmi(hozirgi: String, saytdagi: YangiIlova?): Boolean {
    val yangi = saytdagi?.let { versiyaKodi(it.versiya) } ?: return false
    return yangi > (versiyaKodi(hozirgi) ?: return false)
}

/** Bildirishnoma: kunduzi va kuniga ko'pi bilan bir marta. Saytda «Yangilash» bosilsa ([korilgan] dan boshqa
 *  so'rov) darrov, lekin har so'rovga bittadan. */
fun eslatishKerak(y: YangiIlova, hozir: ZonedDateTime, oxirgi: Long, korilgan: Long) =
    y.soralgan != 0L && y.soralgan != korilgan ||
        hozir.hour in 9 until 21 && hozir.toInstant().toEpochMilli() - oxirgi !in 0 until 20 * 3_600_000L

private fun xesh(fayl: File): String {
    val h = MessageDigest.getInstance("SHA-256")
    fayl.inputStream().use { i ->
        val b = ByteArray(64 * 1024)
        while (true) { val n = i.read(b); if (n < 0) break; h.update(b, 0, n) }
    }
    return h.digest().joinToString("") { "%02x".format(it) }
}

fun butunmi(fayl: File, y: YangiIlova) = fayl.length() == y.hajm && xesh(fayl) == y.sha256

/** Oqimni [fayl] ga yozadi. Hajmi yoki xeshi to'g'ri kelmasa fayl qolmaydi. */
fun saqla(manba: InputStream, y: YangiIlova, fayl: File, jarayon: (Long) -> Unit) {
    val chala = File(fayl.path + ".chala")
    try {
        var jami = 0L
        chala.outputStream().use { o ->
            val b = ByteArray(64 * 1024)
            while (true) {
                val n = manba.read(b)
                if (n < 0) break
                jami += n
                if (jami > y.hajm) break
                o.write(b, 0, n)
                jarayon(jami)
            }
        }
        if (!butunmi(chala, y)) throw SaytXatosi(0, "Fayl buzilib yuklandi. Yana urinib ko'ring.")
        fayl.delete()
        if (!chala.renameTo(fayl)) throw SaytXatosi(0, "Faylni saqlab bo'lmadi. Telefonda joy bormi?")
    } finally {
        chala.delete()
    }
}

fun yangilashPapkasi(c: Context) = File(c.cacheDir, "yangilash").apply { mkdirs() }

/** Yuklangan APK aynan shu ilovaning yangirog'imi. Imzosini Android o'rnatishda o'zi tekshiradi. */
private fun apkMuammosi(c: Context, fayl: File, y: YangiIlova): String? {
    val p = c.packageManager.getPackageArchiveInfo(fayl.path, 0) ?: return "Fayl o'qilmadi. Yana urinib ko'ring."
    return if (p.packageName != c.packageName.removeSuffix(".sinov") || p.versionName != y.versiya ||
        PackageInfoCompat.getLongVersionCode(p) <= BuildConfig.VERSION_CODE) "Saytdagi fayl bu ilovaniki emas." else null
}

/** Yuklab, tekshirib, tayyor faylni qaytaradi. Oldin yuklangani butun bo'lsa qayta yuklanmaydi. */
private suspend fun yangisiniOl(c: Context, y: YangiIlova, jarayon: (Long) -> Unit): File = withContext(Dispatchers.IO) {
    val fayl = File(yangilashPapkasi(c), "${y.versiya}.apk")
    if (!butunmi(fayl, y)) {
        if (c.cacheDir.usableSpace < y.hajm * 2) throw SaytXatosi(0, "Telefonda joy yetmaydi. Biroz joy bo'shating.")
        SaytApi.apk(BuildConfig.SAYT) { manba -> saqla(manba, y, fayl) { ensureActive(); jarayon(it) } }
    }
    apkMuammosi(c, fayl, y)?.let { fayl.delete(); throw SaytXatosi(0, it) }
    fayl
}

/** Tizim o'rnatuvchisi; ochilmasa sababi. */
private fun ornatuvchi(c: Context, fayl: File): String = try {
    c.startActivity(Intent(Intent.ACTION_VIEW)
        .setDataAndType(FileProvider.getUriForFile(c, "${c.packageName}.yangilash", fayl),
            "application/vnd.android.package-archive")
        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION))
    ""
} catch (e: ActivityNotFoundException) {
    "Telefon o'rnatish oynasini ochmadi."
}

private fun mb(hajm: Long) = "%.1f".format(hajm / 1048576.0)

/** Eski versiyada boshqa hamma narsa o'rnida turadi. */
@Composable
fun YangilashOynasi(y: YangiIlova) {
    val c = LocalContext.current
    val ish = rememberCoroutineScope()
    val egasi = LocalLifecycleOwner.current
    val korinish = LocalView.current
    var band by remember(y.sha256) { mutableStateOf(false) }
    var yuklandi by remember(y.sha256) { mutableLongStateOf(0L) }
    var tayyor by remember(y.sha256) { mutableStateOf(false) }
    var xato by remember(y.sha256) { mutableStateOf("") }

    // Internet sekin bo'lsa yuklash bir necha daqiqa oladi: ekran o'chib, ish uzilmasin
    DisposableEffect(band) {
        korinish.keepScreenOn = band
        onDispose { korinish.keepScreenOn = false }
    }

    fun yukla() {
        band = true
        xato = ""
        ish.launch {
            try {
                val fayl = yangisiniOl(c, y) { yuklandi = it }
                tayyor = true
                // Ilova orqa fonda bo'lsa Android oyna ochtirmaydi: qaytganda «O'rnatish» bosiladi
                if (egasi.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) xato = ornatuvchi(c, fayl)
            } catch (e: SaytXatosi) {
                xato = e.message ?: ""
            } finally {
                band = false
            }
        }
    }

    val ruxsat = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) {
        if (c.packageManager.canRequestPackageInstalls()) yukla()
        else xato = "Ruxsat berilmadi. «Yangilash» ni bosib, shu ilova uchun o'rnatishga ruxsat bering."
    }

    Eslatma(R.drawable.ic_ogoh, "Ilova eskirgan, yangilash kerak", rang.ogoh,
        "Sizda ${BuildConfig.VERSIYA}, yangisi ${y.versiya}") {
        if (band) {
            LinearProgressIndicator({ (yuklandi.toFloat() / y.hajm).coerceIn(0f, 1f) }, Modifier.fillMaxWidth(),
                color = rang.urgu, trackColor = rang.chegara)
            Izoh("Yuklanmoqda: ${mb(yuklandi)} / ${mb(y.hajm)} MB")
        } else Tugma(if (tayyor) "O'rnatish" else "Yangilash") {
            if (c.packageManager.canRequestPackageInstalls()) yukla()
            else try {
                ruxsat.launch(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${c.packageName}")))
            } catch (e: ActivityNotFoundException) {
                xato = "Telefon sozlamasidan shu ilovaga dastur o'rnatish ruxsatini bering."
            }
        }
        if (xato.isNotEmpty()) Izoh(xato, rang.xato)
    }
    Izoh("Yangisi eskisining ustiga o'rnatiladi, ilovani o'chirmang. SMS jo'natish yangilanguncha ham to'xtamaydi.")
}
