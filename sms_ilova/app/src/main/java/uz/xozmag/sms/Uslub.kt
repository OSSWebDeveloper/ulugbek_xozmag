package uz.xozmag.sms

import androidx.annotation.DrawableRes
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** Ranglar saytniki bilan bir xil (static/css/uslub.css): kunduzgi va kechki, telefon mavzusiga qarab. */
class Ranglar(
    val fon: Color, val panel: Color, val panel2: Color, val chegara: Color, val matn: Color, val matn2: Color,
    val urgu: Color, val tasdiq: Color, val tasdiqMatn: Color, val ogoh: Color, val xato: Color,
)

private val Kunduzgi = Ranglar(
    fon = Color(0xFFF2F4F7), panel = Color.White, panel2 = Color(0xFFF8FAFC), chegara = Color(0xFFD5DBE3),
    matn = Color(0xFF202020), matn2 = Color(0xFF60656B), urgu = Color(0xFF0068E0),
    tasdiq = Color(0xFF0B7D45), tasdiqMatn = Color.White, ogoh = Color(0xFF8A5A00), xato = Color(0xFFD93025))

private val Kechki = Ranglar(
    fon = Color(0xFF232323), panel = Color(0xFF2D2D2D), panel2 = Color(0xFF404040), chegara = Color(0xFF404040),
    matn = Color.White, matn2 = Color(0xFFADADAD), urgu = Color(0xFF468FF3),
    tasdiq = Color(0xFF5AD39E), tasdiqMatn = Color(0xFF0A2617), ogoh = Color(0xFFFFB020), xato = Color(0xFFF87171))

private val LocalRanglar = staticCompositionLocalOf { Kunduzgi }
val rang: Ranglar @Composable get() = LocalRanglar.current

private val Radius = RoundedCornerShape(14.dp)
private val RadiusS = RoundedCornerShape(10.dp)

@Composable
fun Mavzu(ichi: @Composable () -> Unit) {
    val r = if (isSystemInDarkTheme()) Kechki else Kunduzgi
    val sxema = if (r === Kechki) darkColorScheme(primary = r.urgu, background = r.fon, surface = r.panel, onSurface = r.matn,
        onBackground = r.matn, surfaceContainerHigh = r.panel2)
    else lightColorScheme(primary = r.urgu, background = r.fon, surface = r.panel, onSurface = r.matn,
        onBackground = r.matn, surfaceContainerHigh = r.panel)
    CompositionLocalProvider(LocalRanglar provides r) { MaterialTheme(colorScheme = sxema, content = ichi) }
}

/** Oq (kechki: kulrang) karta: ikonka va sarlavha, ostida mazmuni. */
@Composable
fun Quti(@DrawableRes ikon: Int, sarlavha: String, ichi: @Composable ColumnScope.() -> Unit) = Column(
    Modifier.fillMaxWidth().background(rang.panel, Radius).border(1.dp, rang.chegara, Radius).padding(16.dp),
    verticalArrangement = Arrangement.spacedBy(10.dp)) {
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        Icon(painterResource(ikon), null, Modifier.size(22.dp), tint = rang.urgu)
        Text(sarlavha, fontSize = 17.sp, fontWeight = FontWeight.Bold, color = rang.matn)
    }
    ichi()
}

/** «Nomi ........ qiymati» satri. */
@Composable
fun Satr(nom: String, qiymat: String, qiymatRangi: Color = rang.matn) = Row(
    Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(16.dp)) {
    Text(nom, color = rang.matn2, fontSize = 15.sp)
    Text(qiymat, Modifier.weight(1f), color = qiymatRangi, fontSize = 15.sp, fontWeight = FontWeight.SemiBold,
        textAlign = TextAlign.End)
}

@Composable
fun Izoh(matn: String, r: Color = rang.matn2) = Text(matn, color = r, fontSize = 14.sp, lineHeight = 20.sp)

/** Rangli eslatma: yashil — joyida, sariq — e'tibor bering, qizil — ishlamayapti. */
@Composable
fun Eslatma(@DrawableRes ikon: Int, matn: String, r: Color, izoh: String = "", ichi: @Composable () -> Unit = {}) = Column(
    Modifier.fillMaxWidth().background(r.copy(alpha = .12f), Radius).border(1.dp, r.copy(alpha = .35f), Radius)
        .padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Icon(painterResource(ikon), null, Modifier.size(24.dp), tint = r)
        Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
            Text(matn, color = r, fontSize = 16.sp, fontWeight = FontWeight.Bold, lineHeight = 21.sp)
            if (izoh.isNotEmpty()) Izoh(izoh)
        }
    }
    ichi()
}

@Composable
fun Belgicha(@DrawableRes ikon: Int) = Box(
    Modifier.size(44.dp).background(Color(0xFF0068E0), RoundedCornerShape(12.dp)), Alignment.Center) {
    Icon(painterResource(ikon), null, Modifier.size(24.dp), tint = Color.White)
}

@Composable
fun Tugma(matn: String, asosiy: Boolean = true, yoniq: Boolean = true, bos: () -> Unit) = Button(
    onClick = bos, enabled = yoniq, shape = RadiusS, elevation = null,
    colors = ButtonDefaults.buttonColors(
        containerColor = if (asosiy) rang.urgu else rang.panel2, contentColor = if (asosiy) Color.White else rang.matn,
        disabledContainerColor = rang.panel2, disabledContentColor = rang.matn2),
    border = if (asosiy && yoniq) null else androidx.compose.foundation.BorderStroke(1.dp, rang.chegara),
    modifier = Modifier.fillMaxWidth().heightIn(min = 50.dp)) { Text(matn, fontSize = 16.sp, fontWeight = FontWeight.SemiBold) }

@Composable
fun Maydon(qiymat: String, ozgardi: (String) -> Unit, namuna: String, tur: KeyboardType = KeyboardType.Text) =
    OutlinedTextField(qiymat, ozgardi, Modifier.fillMaxWidth(), placeholder = { Text(namuna) }, singleLine = true,
        shape = RadiusS, keyboardOptions = KeyboardOptions(keyboardType = tur, autoCorrectEnabled = false),
        colors = OutlinedTextFieldDefaults.colors(
            unfocusedContainerColor = rang.panel2, focusedContainerColor = rang.panel2,
            unfocusedBorderColor = rang.chegara, focusedBorderColor = rang.urgu,
            unfocusedPlaceholderColor = rang.matn2, focusedPlaceholderColor = rang.matn2))
