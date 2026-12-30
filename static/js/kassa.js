/* Kassa ekrani: tovar tanlash va miqdor kiritish.
   «Jami» serverda qatorlarning sotish narxi × miqdori bo'yicha to'ldiriladi.
   Savdolashilgan yakuniy summani pastdagi maydonda o'zgartirish mumkin.
   Raqamlar klaviaturasi faqat sensorli rejimda ko'rinadi (CSS hal qiladi),
   lekin sichqoncha rejimida maydonlarga klaviaturadan yozish har doim ishlaydi.

   Tovar uch yo'l bilan tanlanadi va uchalasi ham tovarTanla() ga boradi:
   ro'yxatdan bosib, «Kod» maydoniga oxirgi 4 raqamni urib, yoki skanerlab.
   Skanerlangani tanlanibgina qolmaydi — darrov chekka qo'shiladi. Har qo'shish sahifani
   yangilaydi, shuning uchun skanerlar navbatga (sessionStorage) tushib, birma-bir yuboriladi.
   Kodni tovarga aylantirish serverda (ombor/kod.py) — bu yerda takrorlanmaydi. */
(function () {
  "use strict";

  var oyna, qidiruv, miqdorEl, mahsulotId, tanlanganEl, qoshTugma, forma;
  var kodEl, kodiEl, kodSora;
  var faolMaydon = "miqdor";

  // Pul maydonlarida son guruhlangan turadi («200 000») — js/forma.js o'qiydi
  function son(matn) {
    return window.Pul.son(matn);
  }

  function sensorMi() {
    return document.body.classList.contains("rejim-sensor");
  }

  // ---------- Qator qo'shish ----------
  function holatYangila() {
    // Tovar tanlanib miqdor yozilmaguncha qator qo'shilmaydi.
    qoshTugma.disabled = !(mahsulotId.value && son(miqdorEl.value) > 0);
  }

  function faolQoy(nomi) {
    faolMaydon = nomi;
    document.querySelectorAll("[data-maydon]").forEach(function (el) {
      el.classList.toggle("faol", el.dataset.maydon === nomi);
    });
  }

  function joriyInput() {
    // Raqamlar klaviaturasi faol maydonga yozadi: miqdor yoki pastdagi «Jami».
    var quti = document.querySelector("[data-maydon].faol");
    var kirish = quti && quti.querySelector("input");
    return kirish || miqdorEl;
  }

  /* Numpad maydonga yozgach `input` hodisasini chiqaradi — pul maydoni
     o'zi guruhlanadi, «Qarzga» tugmasi ham yangi «Jami» ni ko'radi. */
  function yozildi(el) {
    el.dispatchEvent(new Event("input", { bubbles: true }));
    holatYangila();
  }

  function raqamBos(belgi) {
    var el = joriyInput();
    var q = el.value === "0" ? "" : el.value;
    var kasrli = belgi === "." || belgi === ",";
    if (kasrli && /[.,]/.test(q)) return;
    if (kasrli && q === "") q = "0";
    el.value = q + belgi;
    yozildi(el);
  }

  function tozalaHammasi() {
    mahsulotId.value = "";
    miqdorEl.value = "";
    qidiruvTozala();
    if (kodEl) kodEl.value = "";
    if (kodiEl) kodiEl.textContent = "";
    tanlanganEl.className = "tanlangan-tovar";
    tanlanganEl.querySelector(".nom").textContent = "Tovar tanlanmagan";
    tanlanganEl.querySelector(".nom").classList.add("bosh-yozuv");
    document.getElementById("tovar-qoldiq").innerHTML = "&mdash;";
    document.getElementById("miqdor-birlik").innerHTML = "&mdash;";
    faolQoy("miqdor");
    holatYangila();
  }

  /* `miqdor` faqat kodning o'zi miqdorni aytganda beriladi: tarozi
     etiketkasidagi og'irlik. Qolgan hollarda bo'sh qoladi — kassir o'zi
     yozadi. */
  function tovarTanla(karta, miqdor) {
    // Oldingi tovar navbatda (kassa_qadam.js) — yangisi uning o'rnini bosib, birortasi yo'qolmasin
    if (forma.hasAttribute("data-navbatda")) {
      oynaYop();
      qidiruvTozala();
      window.xabarBer("Oldingi tovar hali yuborilmadi — " + karta.dataset.nom +
                      " ni keyinroq qayta tanlang.", "warning");
      return false;
    }
    mahsulotId.value = karta.dataset.id;
    // Rang cheki faqat o'zi skanerlanganda bog'lanadi (rangChekQoy) — ro'yxatdan
    // tanlangan tovarga oldingi chek yopishib qolmasin
    miqdorEl.value = miqdor || "";
    if (kodEl) kodEl.value = "";
    if (kodiEl) kodiEl.textContent = karta.dataset.qisqa || "";

    tanlanganEl.className = "tanlangan-tovar tanlangan";
    var nom = tanlanganEl.querySelector(".nom");
    nom.textContent = karta.dataset.nom;
    nom.classList.remove("bosh-yozuv");
    nom.title = karta.dataset.nom;
    // Ikki birlikli tovarda ikkinchi birlik ham ko'rinadi (200 metr = 2 rulon).
    document.getElementById("tovar-qoldiq").textContent =
      "Omborda: " + karta.dataset.qoldiq + " " + karta.dataset.birlik +
      (karta.dataset.ikkinchi ? " · " + karta.dataset.ikkinchi : "") +
      // Dollarda kelgan tovar — summasi pastdagi dollar maydoniga yoziladi
      (karta.dataset.valyuta === "$" ? " · dollarda" : "");
    document.getElementById("miqdor-birlik").textContent = karta.dataset.birlik;

    oynaYop();
    qidiruvTozala();
    faolQoy("miqdor");
    holatYangila();
    if (!sensorMi()) miqdorEl.focus();
  }

  // ---------- Tovar tanlash oynasi ----------
  function oynaOch() {
    oyna.classList.add("ochiq");
    qidiruvTozala();
  }

  function oynaYop() {
    oyna.classList.remove("ochiq");
    dropdownYop();
  }

  // ---------- Qidiruv dropdowni ----------
  // Pastdagi kartalar hech qachon yashirilmaydi; natijalar maydon ostida chiqadi.
  var dropdown, nishonda = -1;

  function himoya(matn) {
    return matn.replace(/[&<>"]/g, function (b) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[b];
    });
  }

  function belgila(nom, soz) {
    var joy = nom.toLowerCase().indexOf(soz);
    if (joy === -1) return himoya(nom);
    return himoya(nom.slice(0, joy)) + "<mark>" + himoya(nom.slice(joy, joy + soz.length)) +
           "</mark>" + himoya(nom.slice(joy + soz.length));
  }

  function dropdownYop() {
    dropdown.classList.remove("ochiq");
    dropdown.innerHTML = "";
    qidiruv.setAttribute("aria-expanded", "false");
    nishonda = -1;
  }

  // Yo'lda qolgan so'rov ham bekor bo'ladi — ro'yxat keyin o'zi ochilib qolmasin
  function qidiruvTozala() {
    qidiruv.value = "";
    window.TovarOyna.izla("", dropdownYop);
  }

  // Ro'yxat panelga sig'maydi va panel ortiqchasini kesadi, shuning uchun
  // `position: fixed` — maydon ostida, panelning o'ng chetiga tekislanadi.
  function dropdownJoyla() {
    var r = qidiruv.getBoundingClientRect();
    dropdown.style.top = (r.bottom + 5) + "px";
    dropdown.style.right = (document.documentElement.clientWidth - r.right) + "px";
  }

  /* Qidiruv butun ombordan — serverda (static/js/tovar_oyna.js): oynaga faqat
     eng ko'p sotiladigan tovarlar chizilgan. Raqam yozilsa kod bo'yicha ham. */
  function dropdownYangila() {
    var soz = qidiruv.value.toLowerCase().trim();
    window.TovarOyna.izla(soz, function (tovarlar, yana) {
      if (!tovarlar || !qidiruv.value.trim()) return dropdownYop();
      if (!tovarlar.length) {
        dropdown.innerHTML = '<div class="dropdown-bosh">Bunday tovar topilmadi</div>';
      } else {
        dropdown.innerHTML = tovarlar.map(function (d) {
          // Kod chapda, ustun bo'lib turadi — raqam bilan izlanganda nega
          // topilgani ham ko'rinadi (mos kelgan raqamlar belgilanadi).
          return '<button type="button" class="dropdown-qator' + (d.yoq ? " yoq" : "") +
            '" role="option" data-id="' + d.id + '">' +
            '<span class="d-kod">' + belgila(d.qisqa || "", soz) + "</span>" +
            '<span class="d-nom">' + belgila(d.nom, soz) + "</span>" +
            '<span class="d-qoldiq">' +
            (d.yoq ? "tugagan" : himoya(d.qoldiq + " " + d.birlik +
              (d.ikkinchi ? " · " + d.ikkinchi : ""))) + "</span></button>";
        }).join("") + (yana ? '<div class="dropdown-bosh">Yana bor — aniqroq yozing</div>' : "");
      }
      dropdownJoyla();
      dropdown.classList.add("ochiq");
      qidiruv.setAttribute("aria-expanded", "true");
      nishonda = -1;
    });
  }

  function qatorlar() {
    return dropdown.querySelectorAll(".dropdown-qator:not(.yoq)");
  }

  function nishonQoy(yangi) {
    var r = qatorlar();
    if (!r.length) return;
    r.forEach(function (el) { el.classList.remove("nishonda"); });
    nishonda = (yangi + r.length) % r.length;
    r[nishonda].classList.add("nishonda");
    r[nishonda].scrollIntoView({ block: "nearest" });
  }

  function dropdowndanTanla(id) {
    var karta = window.TovarOyna.karta(id);
    if (karta && !karta.classList.contains("yoq")) {
      dropdownYop();
      tovarTanla(karta);
    }
  }

  // ---------- Yakunlashdan oldin ----------
  /* Server ham tekshiradi, lekin kassir xato uchun sahifa yangilanishini
     kutmasin — yozgan narsalari (qarz tanlovi ham) o'chib ketmasin.
     Bo'sh hujjat tekshirilmaydi: uni server o'zi o'chiradi. */
  function yakunTekshir(e) {
    if (skan.tovarlar.length || forma.hasAttribute("data-yuborildi")) {
      e.preventDefault();
      window.xabarBer("Skanerlangan tovar hali qo'shilmadi — kuting yoki «C» bilan bekor qiling.", "error");
      return;
    }
    if (!document.querySelector(".chek-royxat tbody tr")) return;
    var som = son(document.getElementById("jami").value);
    var dollar = son(document.getElementById("jami-dollar").value);
    var xato = "", maydon = "";
    if (som <= 0 && dollar <= 0) {
      xato = "Jami summasini yozing — so'mda yoki dollarda.";
      maydon = "jami";
    } else if (dollar > 0 && son(document.getElementById("kurs").value) <= 0) {
      xato = "Dollar summasi yozildi — o'sha kungi kursni ham yozing.";
      maydon = "kurs";
    }
    if (!xato) return;
    e.preventDefault();
    window.xabarBer(xato, "error");
    faolQoy(maydon);
    if (!sensorMi()) document.getElementById(maydon).focus();
  }

  // ---------- Kod, shtrix va tarozi etiketkasi ----------
  // Tovarni qo'shib bo'lmasa sababi, bo'lsa ""
  function tovarXatosi(javob) {
    if (!javob.faol) return javob.nom + " ombordan yashirilgan — avval faollashtiring.";
    if (window.TovarOyna.koddanKarta(javob).classList.contains("yoq")) {
      return javob.nom + " omborda tugagan.";
    }
    return "";
  }

  /* «Kod» maydoniga qo'lda urilgan kod: server topib bergan tovar faqat tanlanadi —
     miqdorni kassir yozadi (kartasi oynada bo'lmasa javobdan yasaladi). */
  function kodTopildi(javob) {
    var xato = tovarXatosi(javob);
    if (xato) return window.xabarBer(xato, "error");
    var karta = window.TovarOyna.koddanKarta(javob);
    if (tovarTanla(karta, javob.miqdor) !== false && javob.miqdor) {
      // Miqdorni kod o'zi aytdi (tarozi yoki quti) — kassir ko'rib tursin.
      window.xabarBer(javob.nom + ": " + javob.miqdor_matni + " " + javob.birlik);
    }
  }

  // ---------- Skaner navbati ----------
  /* Skanerlangan tovar Qo'shish bosilmasdan chekka qo'shiladi. Miqdor:
       1) kodning o'zi aytgani — tarozi etiketkasidagi og'irlik;
       2) skanerdan oldin «Miqdor» ga yozilgan son — faqat shu skanerga;
       3) bo'lmasa 1.
     Bir xil tovar qayta skanerlansa server mavjud qator miqdorini oshiradi.

     Qoidalar: navbat skaner tartibida, birma-bir; yozuv formasi yuborilishidan OLDIN
     navbatdan o'chadi va natijasi noma'lum so'rov qayta yuborilmaydi — ikki marta
     qo'shilmaydi. Qo'shilmay qolgani haqida albatta aytiladi. */
  var NAVBAT = "kassa_skan_navbat", ESKIRDI = 120000, KUTIB = 500, ULANMADI = 3000;
  var skan = { hujjat: "", tovarlar: [], xatolar: [] };
  var qidirilyapti = false, skanTaymer, ketilyapti = false, aloqaAytildi = false;
  var serverXato = [], xatoQatori = null, kodManzil = "";

  function hujjatNomi() {
    var el = document.querySelector("[data-hujjat]");
    return el && el.getAttribute ? el.getAttribute("data-hujjat") : "";
  }

  function saqla() {
    try { sessionStorage.setItem(NAVBAT, JSON.stringify(skan)); }
    catch (e) {   // yozib bo'lmasa eskisi qolmasin — ikki marta qo'shilib ketardi
      try { sessionStorage.removeItem(NAVBAT); } catch (x) { /* yopiq */ }
    }
  }

  function nomlar(r) {
    return r.map(function (y) { return "«" + (y.nom || y.kod) + "»"; }).join(", ");
  }

  function qadamChiz() {
    if (window.KassaQadam) window.KassaQadam.chiz();
  }

  // Qo'shilmaganlar panelda turadi: 5 soniyalik xabarni keyingi yangilanish o'chirib ketardi
  function xatoChiz() {
    var joy = document.getElementById("qator-forma");
    if (xatoQatori) { xatoQatori.remove(); xatoQatori = null; }
    if (!skan.xatolar.length || !joy.appendChild) return;
    xatoQatori = document.createElement("div");
    xatoQatori.className = "qoida-satri ogoh";
    xatoQatori.textContent = skan.xatolar.map(function (x) { return x.gap; }).join(" ");
    joy.appendChild(xatoQatori);
  }

  function otkazildi(gap) {
    skan.xatolar.push({ gap: gap, vaqt: Date.now() });
    saqla();
    xatoChiz();
    window.xabarBer(gap, "error");
  }

  function eskirganlar() {
    var chegara = Date.now() - ESKIRDI;
    var eski = skan.tovarlar.filter(function (y) { return y.vaqt < chegara; });
    if (!eski.length) return;
    skan.tovarlar = skan.tovarlar.filter(function (y) { return y.vaqt >= chegara; });
    otkazildi("Vaqt o'tib ketdi: " + nomlar(eski) + " qo'shilMADI — qayta skanerlang.");
    qadamChiz();
  }

  // Oldingi sahifadan qolgan navbat (faqat o'sha hujjatniki)
  function navbatYukla() {
    var eski = null, hozir = hujjatNomi();
    try { eski = JSON.parse(sessionStorage.getItem(NAVBAT)); } catch (e) { /* yo'q */ }
    skan = { hujjat: hozir, tovarlar: [], xatolar: [] };
    serverXato = [].map.call(document.querySelectorAll("#xabarlar .xabar.error span"),
                             function (el) { return el.textContent; });
    if (serverXato.length) setTimeout(function () { serverXato = []; }, 20000);   // eskisi qayta chiqmasin
    if (!eski || !eski.tovarlar) return;
    skan.xatolar = (eski.xatolar || []).filter(function (x) { return Date.now() - x.vaqt < ESKIRDI; });
    if (eski.hujjat === hozir) skan.tovarlar = eski.tovarlar;
    else if (eski.tovarlar.length) {
      otkazildi("Boshqa hujjat (" + eski.hujjat + ") uchun skanerlangan " +
                nomlar(eski.tovarlar) + " qo'shilMADI — bu yerga tushmaydi.");
    }
  }

  // Server rad etgani (sahifadagi qizil xabar) keyingi yangilanishda ham ko'rinsin
  function serverXatosiniOl() {
    serverXato.splice(0).forEach(function (gap) { skan.xatolar.push({ gap: gap, vaqt: Date.now() }); });
  }

  function navbatBoshla() {
    if (skan.tovarlar.length) serverXatosiniOl();
    eskirganlar();
    xatoChiz();
    saqla();
    if (!skan.tovarlar.length && skan.xatolar.length) {
      try { sessionStorage.removeItem(NAVBAT); } catch (e) { /* bir marta ko'rsatildi */ }
      skan.xatolar = [];
    }
    qadamChiz();
    yurit();
  }

  function qarzOynaOchiq() {
    var o = document.getElementById("qarz-oyna");
    return !!(o && o.classList.contains("ochiq"));
  }

  function skanerlandi(kod) {
    if (qarzOynaOchiq()) {
      return window.xabarBer("Qarz oynasi ochiq — avval uni yoping, keyin «" + kod +
                             "» ni qayta skanerlang.", "warning");
    }
    var miqdor = !mahsulotId.value && son(miqdorEl.value) > 0 ? miqdorEl.value : "";
    if (miqdor) { miqdorEl.value = ""; holatYangila(); }
    serverXatosiniOl();
    skan.tovarlar.push({ kod: kod, miqdor: miqdor, vaqt: Date.now() });
    saqla();
    qadamChiz();
    yurit();
  }

  function tosiq() {
    return ketilyapti || qarzOynaOchiq() || forma.hasAttribute("data-yuborildi") ||
           forma.hasAttribute("data-navbatda") ||
           !!(window.KassaQadam && window.KassaQadam.ketyapti());
  }

  function keyinroq(ms) {
    clearTimeout(skanTaymer);
    skanTaymer = setTimeout(yurit, ms);
  }

  // Bir vaqtda bitta qidiruv va faqat navbat boshi — javoblar tartibi aralashmaydi
  function yurit() {
    clearTimeout(skanTaymer);
    eskirganlar();
    var y = skan.tovarlar[0];
    if (!y || qidirilyapti) return;
    if (tosiq()) return keyinroq(KUTIB);
    qidirilyapti = true;
    window.Skaner.sorash(kodManzil, y.kod).then(function (javob) {
      qidirilyapti = false;
      aloqaAytildi = false;
      javobKeldi(y, javob);
    }, function (e) {
      qidirilyapti = false;
      qidiruvXatosi(y, e);
    });
  }

  function boshidanOl() {
    skan.tovarlar.shift();
    saqla();
    qadamChiz();
  }

  function qidiruvXatosi(y, e) {
    if (skan.tovarlar[0] !== y) return yurit();
    if (e && e.javobBor) y.urinish = (y.urinish || 0) + 1;
    if (y.urinish >= 3) {
      boshidanOl();
      otkazildi("«" + y.kod + "» ni izlab bo'lmadi — qayta skanerlang.");
      return yurit();
    }
    if (!aloqaAytildi) window.xabarBer("Aloqa yo'q — skanerlanganlar navbatda turibdi.", "error");
    aloqaAytildi = true;
    keyinroq(ULANMADI);
  }

  function javobKeldi(y, javob) {
    if (skan.tovarlar[0] !== y) return yurit();    // bekor qilingan
    if (tosiq()) return keyinroq(KUTIB);
    if (javob.qaytarish_manzili) { boshidanOl(); return window.location.assign(javob.qaytarish_manzili); }
    var xato = javob.topildi === false ? "«" + y.kod + "»: " + javob.xato : tovarXatosi(javob);
    if (xato) {
      boshidanOl();
      otkazildi(xato);
      return yurit();
    }
    y.nom = javob.nom;
    qoshish(y, javob);
  }

  function qoshish(y, javob) {
    var terilgan = mahsulotId.value ? "" : miqdorEl.value;   // keyingi skaner uchun yozilayotgan son
    boshidanOl();                                            // yuborishdan OLDIN
    tovarTanla(window.TovarOyna.koddanKarta(javob), javob.miqdor || y.miqdor || "1");
    forma.requestSubmit(qoshTugma);
    mahsulotId.value = "";                                   // so'rov qiymatlarni olib bo'ldi
    miqdorEl.value = terilgan;
    holatYangila();
    keyinroq(KUTIB);
  }

  function navbatniBekorQil() {
    if (!skan.tovarlar.length) return;
    var kimlar = nomlar(skan.tovarlar);
    skan.tovarlar = [];
    saqla();
    qadamChiz();
    window.xabarBer("Navbat bekor qilindi: " + kimlar + " qo'shilmaydi.", "warning");
  }

  window.SkanNavbat = {
    soni: function () { return skan.tovarlar.length; },
    birinchi: function () {
      var y = skan.tovarlar[0];
      return y ? y.nom || y.kod : "";
    },
  };

  // Boshqa forma yuborilsa sahifa ketadi: navbat keyingi sahifada davom etadi
  window.addEventListener("submit", function (e) {
    if (e.defaultPrevented || e.target === forma) return;
    ketilyapti = true;
    setTimeout(function () { ketilyapti = false; }, 15000);
  });
  window.addEventListener("pageshow", function (e) {
    if (!e.persisted) return;
    ketilyapti = false;
    yurit();
  });

  /* Rang (kolerovka) cheki: baza bo'yoq chekdagi miqdori bilan keladi, chek
     raqami forma bilan ketadi — server uni shu hujjatga bog'laydi va ikkinchi
     marta qabul qilmaydi (rang/kassa.py). */

  function kodniUlash() {
    var panel = document.querySelector(".ong-panel");
    kodEl = document.getElementById("kod-kirish");
    kodiEl = document.getElementById("tovar-kodi");
    if (!panel || !kodEl || !window.Skaner) return;

    kodManzil = panel.dataset.kodManzil;
    navbatYukla();
    kodSora = window.Skaner.ulash({
      manzil: kodManzil,
      topilganda: kodTopildi,
      skanerlandi: skanerlandi,
      ogoh: otkazildi,
    });

    function izla() {
      var kod = kodEl.value.trim();
      if (kod) kodSora(kod);
    }

    document.getElementById("kod-topish").addEventListener("click", izla);
    kodEl.addEventListener("focus", function () { faolQoy("kod"); });
    kodEl.addEventListener("keydown", function (e) {
      if (e.key !== "Enter") return;
      // Enter bu yerda qator qo'shmaydi, tovar izlaydi.
      e.preventDefault();
      e.stopPropagation();
      izla();
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    forma = document.getElementById("qator-forma");
    if (!forma) return;

    oyna = document.getElementById("tovar-oyna");
    qidiruv = document.getElementById("tovar-qidiruv");
    miqdorEl = document.getElementById("miqdor");
    mahsulotId = document.getElementById("mahsulot-id");
    tanlanganEl = document.getElementById("tanlangan");
    qoshTugma = document.getElementById("qosh-tugma");

    document.getElementById("yangi-tovar").addEventListener("click", oynaOch);
    document.getElementById("tozala-tugma").addEventListener("click", tozalaHammasi);
    document.getElementById("tozala-tugma").addEventListener("click", navbatniBekorQil);

    dropdown = document.getElementById("tovar-dropdown");
    kodniUlash();

    oyna.addEventListener("click", function (e) {
      if (e.target === oyna || e.target.closest("[data-yop]")) return oynaYop();

      var karta = e.target.closest(".tovar-karta");
      if (karta && !karta.classList.contains("yoq")) tovarTanla(karta);
    });

    dropdown.addEventListener("click", function (e) {
      var qator = e.target.closest(".dropdown-qator");
      if (qator && !qator.classList.contains("yoq")) dropdowndanTanla(qator.dataset.id);
    });
    // Ro'yxatdan tashqariga bosilsa yopiladi; numpad qidiruvga yozayotgan bo'lishi mumkin
    document.addEventListener("click", function (e) {
      if (!e.target.closest(".qidiruv-quti, #raqamlar")) dropdownYop();
    });
    window.addEventListener("resize", dropdownYop);

    qidiruv.addEventListener("focus", function () { faolQoy("qidiruv"); });
    qidiruv.addEventListener("input", dropdownYangila);
    qidiruv.addEventListener("keydown", function (e) {
      if (!dropdown.classList.contains("ochiq")) return;
      if (e.key === "ArrowDown") { e.preventDefault(); nishonQoy(nishonda + 1); }
      else if (e.key === "ArrowUp") { e.preventDefault(); nishonQoy(nishonda - 1); }
      else if (e.key === "Enter") {
        e.preventDefault();
        var r = qatorlar();
        var tanlov = nishonda >= 0 ? r[nishonda] : r[0];
        if (tanlov) dropdowndanTanla(tanlov.dataset.id);
      } else if (e.key === "Escape") {
        e.stopPropagation();
        dropdownYop();
      }
    });

    // Maydonni bosish uni faol qiladi (numpad shunga yozadi)
    document.querySelectorAll("[data-maydon]").forEach(function (el) {
      el.addEventListener("click", function () {
        faolQoy(el.dataset.maydon);
        if (!sensorMi()) {
          var kirish = el.querySelector("input");
          if (kirish) kirish.focus();
        }
      });
    });

    document.getElementById("raqamlar").addEventListener("click", function (e) {
      var t = e.target.closest("button");
      if (!t) return;
      if (t.dataset.raqam) raqamBos(t.dataset.raqam);
      else if (t.dataset.amal === "ochir") {
        var el = joriyInput();
        el.value = el.value.replace(/\s+$/, "").slice(0, -1);
        yozildi(el);
      }
    });

    miqdorEl.addEventListener("input", holatYangila);
    miqdorEl.addEventListener("focus", function () { faolQoy("miqdor"); });

    // Pastdagi summa maydonlari ham numpadga ulanadi (sensorli rejim uchun)
    document.querySelectorAll(".tolov-panel [data-maydon] input").forEach(function (el) {
      var quti = el.closest("[data-maydon]");
      el.addEventListener("focus", function () { faolQoy(quti.dataset.maydon); });
    });

    // Klaviatura yorliqlari (sichqoncha rejimi uchun)
    document.addEventListener("keydown", function (e) {
      if (document.querySelector('#miqdor-dialog[open]')) return;
      if (e.key === "Escape") return oynaYop();
      if (e.key === "F2") { e.preventDefault(); return oynaOch(); }
      if (oyna.classList.contains("ochiq")) return;
      if (e.key === "Enter" && document.activeElement.tagName !== "BUTTON") {
        // «Jami» maydonida Enter o'sha formani yuboradi — aralashmaymiz.
        if (document.activeElement.closest("form") !== forma) return;
        e.preventDefault();
        // requestSubmit — `submit` hodisasi chiqadi, ya'ni forma.js dagi
        // «bir marta» qoidasi ishlaydi: Enter ikki bosilsa tovar ikki marta tushmaydi
        if (!qoshTugma.disabled) forma.requestSubmit(qoshTugma);
      }
    });

    var jamiForma = document.getElementById("jami-forma");
    if (jamiForma) jamiForma.addEventListener("submit", yakunTekshir);

    tozalaHammasi();
    if (kodManzil) navbatBoshla();
    // Hozirgina qo'shilgan qator ko'rinsin — uzun chekda u pastda qolib ketadi
    var yangi = document.querySelector(".chek-royxat tr.yangi");
    if (yangi) yangi.scrollIntoView({ block: "nearest" });
    // Sichqoncha rejimida kursor darrov «Kod» da turadi: keyingi tovarning
    // raqami urilib, Enter bilan qo'shilaveradi (sahifa har qo'shishda yangilanadi)
    if (!sensorMi() && kodEl) kodEl.focus();
  });
})();
