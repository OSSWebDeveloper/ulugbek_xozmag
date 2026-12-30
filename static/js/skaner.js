/* Shtrix skaner — kassada ham, ombor ro'yxatida ham bir xil ishlaydi.

   USB skaner kompyuterga klaviatura bo'lib ulanadi: kodni juda tez yozadi va
   oxirida Enter bosadi. Odam bunchalik tez yozolmaydi — skaner shundan
   bilinadi. Shuning uchun na drayver, na port sozlamasi kerak: skanerni
   ulash kifoya (uning o'zida «Enter suffiksi» yoqilgan bo'lsin).

   Fokus qayerda turganining ahamiyati yo'q — belgilar hujjat darajasida
   ushlanadi. Skaner biror maydonga yozib yuborgan bo'lsa maydon avvalgi
   holatiga qaytariladi, ya'ni qidiruv maydoniga kod tushib qolmaydi.

   Kodni tovarga aylantirish bu yerda emas, serverda (`ombor/kod.py`) —
   etiketka shtrixi, qisqa kod va tarozi etiketkasi qoidalari bitta joyda.

   Kassa sahifalari bu skriptni <head> da yuklaydi: klaviatura darrov eshitiladi,
   `ulash` gacha kelgan skanerlar saqlab turiladi. Sahifa yangilanishi o'rtasiga
   tushgan kodning faqat DUMI kelishi mumkin (4780000008999 -> 8999, ya'ni
   boshqa tovar) — shunday gumonli o'qish izlanmaydi, qayta skaner so'raladi. */
(function () {
  "use strict";

  var TEZLIK = 40;      // ms: belgilar orasi shundan tez bo'lsa — skaner
  var ENG_QISQA = 4;    // skaner o'qigan kod shuncha belgidan qisqa bo'lmaydi
  var TUGASH = 3;       // Enter oxirgi belgidan TEZLIK*TUGASH ichida kelishi kerak
  var YANGI = 1500;     // ms: sahifa tayyor bo'lgach shuncha vaqt birinchi o'qishga ishonilmaydi
  var UZILDI = "skaner_uzildi";   // sahifa ketayotganda yarim qolgan o'qish (sessionStorage)
  var QAYTA_SKAN = "Kod to'liq o'qilmadi (sahifa yangilanayotgan edi) — qayta skanerlang.";

  var bufer = "", oxirgi = -Infinity, boshi = 0, maydon = null, avvalgi = "";
  var qabul = null, ogohlantir = null, kutayotgan = [];
  var ulandi = soat(), tayyor = null, korildi = false, uzilgan = yarimQolgan();

  // e.timeStamp bilan bir xil o'lchov (sahifa ochilganidan beri, ms)
  function soat() {
    return window.performance && window.performance.now ? window.performance.now() : Date.now();
  }

  function yarimQolgan() {
    try {
      var vaqt = Number(sessionStorage.getItem(UZILDI));
      sessionStorage.removeItem(UZILDI);
      return !!vaqt && Date.now() - vaqt < 10000;
    } catch (e) { return false; }
  }

  function ogoh(matn) {
    if (ogohlantir) ogohlantir(matn);
    else if (window.xabarBer) window.xabarBer(matn, "error");
  }

  // To'liq o'qilganga o'xshaydimi: o'z etiketkamiz (6 yoki eski 10 raqam), rang cheki, EAN
  function butunKod(kod) {
    if (/^(0\d{5}|00000\d{5}|77\d{10})$/.test(kod)) return true;
    if (!/^(\d{8}|\d{12}|\d{13})$/.test(kod)) return false;
    var s = 0;
    for (var i = kod.length - 2, k = 3; i >= 0; i -= 1, k = 4 - k) s += Number(kod[i]) * k;
    return (10 - s % 10) % 10 === Number(kod[kod.length - 1]);
  }

  function dumBolishiMumkin(kod) {
    if (boshi - ulandi < TEZLIK * TUGASH) return true;       // skript ulanishi bilan boshlangan
    if (korildi || (tayyor !== null && boshi - tayyor >= YANGI)) return false;
    return uzilgan || !butunKod(kod);
  }

  /* Kodni serverga yuboradi va javobni sahifaga uzatadi.
     `skanerdan` — kod skanerdan keldimi: kassa skanerlangan tovarni darrov
     chekka qo'shadi, qo'lda urilganini esa faqat tanlaydi. */
  // Xatoda `javobBor` — server javob berdi (aloqa bor, shu kodning o'zi o'xshamadi)
  function sorash(manzil, kod) {
    return fetch(manzil + "?k=" + encodeURIComponent(kod), { credentials: "same-origin" })
      .then(function (javob) {
        function xato() { var e = new Error(javob.status); e.javobBor = true; throw e; }
        if (!javob.ok) xato();
        return javob.json().catch(xato);
      });
  }

  function sorovchi(manzil, topilganda, topilmaganda) {
    return function (kod, skanerdan) {
      if (!kod) return;
      skanerdan = !!skanerdan;
      sorash(manzil, kod)
        .then(function (javob) {
          if (javob.qaytarish_manzili) { window.location.assign(javob.qaytarish_manzili); return; }
          if (javob.topildi) return topilganda(javob, skanerdan);
          if (topilmaganda) return topilmaganda(javob, skanerdan);
          window.xabarBer(javob.xato, "error");
        })
        .catch(function () {
          window.xabarBer("Tovarni izlab bo'lmadi. Sahifani yangilang.", "error");
        });
    };
  }

  function maydonniTikla() {
    // Skaner yozgan belgilar maydonga tushib qolgan bo'lsa qaytarib olamiz.
    if (maydon && "value" in maydon && maydon.value !== avvalgi) {
      maydon.value = avvalgi;
      // Maydonga qarab hisoblanganlar (qarz bo'linishi, tugmalar) ham qaytsin
      if (maydon.dispatchEvent) maydon.dispatchEvent(new Event("input", { bubbles: true }));
    }
  }

  function berish(kod) {
    var barcodeInput = document.querySelector('.shtrix-form:not([hidden]) input[name="shtrix_kod"]');
    if (barcodeInput && !barcodeInput.disabled) {
      barcodeInput.value = kod;
      barcodeInput.dispatchEvent(new Event('input', {bubbles: true}));
      barcodeInput.form.requestSubmit();
    } else if (qabul) qabul(kod);
    else kutayotgan.push(kod);
  }

  /* Hujjat bo'ylab skanerni kutadi — skript yuklanishi bilan. */
  document.addEventListener("keydown", function (e) {
    // Barcode assignment fields receive scanner keystrokes and Enter normally.
    // Never restore their value or turn a new factory code into a lookup.
    if (e.target && e.target.closest && e.target.closest('input[name="shtrix_kod"]')) {
      bufer = "";
      oxirgi = -Infinity;
      maydon = null;
      avvalgi = "";
      return;
    }
    if (document.querySelector('#miqdor-dialog[open]')) {
      bufer = "";
      maydon = null;
      return;
    }
    if (e.ctrlKey || e.altKey || e.metaKey || e.isComposing) return;
    // Hodisa vaqti: brauzer band bo'lib ishlovchi kechiksa ham belgilar orasi to'g'ri chiqadi
    var hozir = e.timeStamp > 0 ? e.timeStamp : soat();

    if (e.key === "Enter") {
      var kod = bufer, tez = hozir - oxirgi <= TEZLIK * TUGASH;
      var dum = tez && kod.length >= (uzilgan ? 1 : 2) && dumBolishiMumkin(kod);
      if (!tez || (kod.length < ENG_QISQA && !dum)) {
        // Odam yozdi — sahifaning o'z Enter ishlovchisi bajarsin.
        bufer = "";
        return;
      }
      e.preventDefault();
      // Immediate: shu `document` dagi boshqa ishlovchi ham (qarz oynasi) Enter ni olmasin
      e.stopImmediatePropagation();
      maydonniTikla();
      bufer = "";
      maydon = null;
      korildi = true;
      uzilgan = false;
      if (dum) ogoh(QAYTA_SKAN); else berish(kod);
      return;
    }

    if (e.key.length !== 1) return;          // Shift, Tab, strelkalar va h.k.
    if (hozir - oxirgi > TEZLIK) {
      // Yangi kod boshlandi: fokus qayerda turganini eslab qolamiz.
      bufer = "";
      boshi = hozir;
      maydon = document.activeElement;
      avvalgi = maydon && "value" in maydon ? maydon.value : "";
    }
    oxirgi = hozir;
    bufer += e.key;
  }, true);                                   // capture: sahifadan oldin ushlaymiz

  // Sahifa ketyapti, kod esa yarmida: yangi sahifa dumini tanib tashlaydi
  window.addEventListener("pagehide", function () {
    if (!bufer || soat() - oxirgi > TEZLIK * TUGASH) return;
    try { sessionStorage.setItem(UZILDI, String(Date.now())); } catch (e) { /* yopiq */ }
  });

  document.addEventListener("DOMContentLoaded", function () {
    tayyor = soat();
  });

  /* Sahifa shu funksiyani chaqiradi.
     sozlama: {manzil, topilganda(javob, skanerdan), topilmaganda(javob, skanerdan),
     skanerlandi(kod), ogoh(matn)} — `skanerlandi` berilsa skanerlangan kod izlanmasdan unga
     beriladi (kassa navbati), `ogoh` — to'liq o'qilmagan kod haqidagi gap.
     Qaytadigan `sora(kod)` ni sahifa o'zi ham chaqira oladi — kod maydoni
     uchun (skanersiz, qo'lda uriladigan yo'l); u holda `skanerdan` false. */
  window.Skaner = {
    sorash: sorash,
    ulash: function (sozlama) {
      var sora = sorovchi(sozlama.manzil, sozlama.topilganda, sozlama.topilmaganda);
      qabul = sozlama.skanerlandi || function (kod) { sora(kod, true); };
      ogohlantir = sozlama.ogoh || null;
      if (uzilgan) ogoh("Skaner o'qishi sahifa yangilanishiga to'g'ri keldi — oxirgi tovarni qayta skanerlang.");
      kutayotgan.splice(0).forEach(qabul);
      return sora;
    },
  };
})();
