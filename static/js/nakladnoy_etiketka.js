/* PDF kirimdan keyin hamma tovar shtrixlarini bir yo'la chiqarish.
   Saqlangach sahifa `?shtrix=1` bilan ochiladi: shu kompyuterda printer oldin tanlangan bo'lsa
   yorliqlar o'zi ketadi, bo'lmasa bir marta so'raladi. Ikki marta chiqmasligini server
   ta'minlaydi (ombor/nakladnoy_etiketka.py): avtomatik so'rovda `id` yo'q, kirimga bittagina. */
(function () {
  "use strict";

  var E = window.Etiketka;
  var USUL_KALIT = "ux_etiketka_usul";      // «brauzer» — bu kompyuterda yordamchi yo'q
  var AVTO_KALIT = "ux_etiketka_avto";      // «0» — saqlashda belgi olib qo'yilgan

  function oqi(kalit) {
    try { return localStorage.getItem(kalit); } catch (e) { return null; }
  }
  function olcham() {
    var o = oqi(E.KALIT);
    return E.OLCHAMLAR[o] ? o : "40x30";
  }

  // ---------- Qoralama: «Shtrixlari ham chiqsin» ----------
  var belgi = document.getElementById("shtrix-belgi");
  if (belgi) {
    belgi.checked = oqi(AVTO_KALIT) !== "0";
    belgi.addEventListener("change", function () { E.yoz(belgi.checked ? "1" : "0", AVTO_KALIT); });
  }

  var olchamEl = document.getElementById("shtrix-olcham");

  // ---------- Brauzerdan chop etish sahifasi ----------
  var joy = document.getElementById("shtrix-bosma");
  if (joy) {
    document.querySelectorAll("template[data-soni]").forEach(function (t) {
      for (var i = 0; i < +t.dataset.soni; i++) joy.appendChild(t.content.firstElementChild.cloneNode(true));
    });
    olchamEl.value = joy.dataset.olcham = olcham();
    olchamEl.addEventListener("change", function () {
      joy.dataset.olcham = olchamEl.value;
      E.yoz(olchamEl.value);
    });
    document.getElementById("shtrix-bosma-tugma").addEventListener("click", function () { window.print(); });
    if (/[?&]chop=1/.test(location.search)) {
      // Yangilansa oyna qayta ochilmasin; `qoldiq` (faqat chiqmaganlari) joyida qoladi
      history.replaceState(null, "", location.pathname + location.search.replace(/[?&]chop=1/, ""));
      if (joy.children.length) window.addEventListener("load", function () { window.print(); });
    }
    return;
  }

  // ---------- Kirim qilingan hujjat ----------
  var panel = document.getElementById("shtrix-panel");
  if (!panel) return;
  var tugma = document.getElementById("shtrix-tugma");
  var holatEl = document.getElementById("shtrix-holat");
  var xatolarEl = document.getElementById("shtrix-xatolar");
  var oyna = document.getElementById("etiketka-printer-dialog");
  var printerEl = document.getElementById("shtrix-printer");
  var izoh = document.getElementById("etiketka-printer-izoh");
  var yuborTugma = document.getElementById("shtrix-yubor");
  var brauzerTugma = document.getElementById("shtrix-brauzer");
  var qoldiqTugma = document.getElementById("shtrix-qoldiq");
  var jami = +panel.dataset.jami;
  var kop = jami > +panel.dataset.chegara;
  var kuzatilgan = null;                    // holati ko'rsatilayotgan partiya
  var chiqmadi = 0;                         // undagi chiqmagan yorliqlar
  var qoldiq = null;                        // oyna faqat shu partiyaning chiqmaganlari uchun ochilgan
  var chiqqan = !!panel.dataset.oxirgi;     // birinchi marta chiqarilganmi
  var qaytaId = null;                       // ataylab qayta chiqarish kaliti: javob kelmasa o'sha qoladi
  var band = false;

  function yangiId() {
    var b = window.crypto.getRandomValues(new Uint8Array(16));
    b[6] = (b[6] & 15) | 64; b[8] = (b[8] & 63) | 128;
    return Array.from(b, function (x) { return (x + 256).toString(16).slice(1); }).join("")
      .replace(/^(.{8})(.{4})(.{4})(.{4})/, "$1-$2-$3-$4-");
  }
  function kut(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }

  async function sorov(manzil, body) {
    var javob;
    try {
      javob = await fetch(manzil, body ? {
        method: "POST", body: JSON.stringify(body),
        headers: { "Content-Type": "application/json",
                   "X-CSRFToken": panel.querySelector("[name=csrfmiddlewaretoken]").value }
      } : { cache: "no-store" });
    } catch (e) { throw new Error("Aloqa yo'q. Internetni tekshiring."); }
    if (javob.redirected) throw new Error("Seans tugadi. Sahifani yangilang.");
    var d;
    try { d = await javob.json(); } catch (e) { throw new Error("Server xatosi. Qayta urinib ko'ring."); }
    if (!javob.ok) { var x = new Error(d.xato || "Printer bilan aloqa xatosi."); x.javob = d; throw x; }
    return d;
  }

  function holatYoz(matn, xato) {
    holatEl.textContent = matn;
    holatEl.className = xato ? "ogoh-yozuv" : "";
  }

  async function kuzat(id) {
    var manzil = panel.dataset.holat.replace("00000000-0000-0000-0000-000000000000", id), uzildi = 0;
    kuzatilgan = id;
    qoldiqTugma.hidden = true;
    xatolarEl.textContent = "";
    for (;;) {
      var d = null;
      try { d = await sorov(manzil); uzildi = 0; }
      catch (e) { if (++uzildi > 4) { holatYoz(e.message, true); return; } }
      if (kuzatilgan !== id) return;        // shu orada yangisi yuborildi
      if (d) {
        if (d.qoldi) holatYoz("Printerga yuborilmoqda: " + d.ketdi + " / " + d.jami);
        else if (d.brauzer) holatYoz("Brauzerdan chiqarilgan.");
        else if (d.xato) holatYoz(d.ketdi + " ta yuborildi, " + d.xato + " ta chiqmadi:", true);
        else holatYoz(d.ketdi + " ta printerga yuborildi.");
        if (!d.qoldi) {
          xatolar(d.xatolar);
          chiqmadi = d.xato;
          qoldiqTugma.querySelector("span").textContent = "Chiqmaganini qayta chiqarish (" + chiqmadi + " ta)";
          qoldiqTugma.hidden = !chiqmadi;
          return;
        }
      }
      await kut(2000);
    }
  }

  // Chiqmagan tovar nomi — o'zining yorliq sahifasiga havola (soni tayyor)
  function xatolar(royxat) {
    xatolarEl.textContent = "";
    royxat.forEach(function (x) {
      var q = document.createElement("div"), a = document.createElement("a");
      a.href = x.manzil;
      a.textContent = x.nom + " · " + x.soni + " ta";
      q.append(a, " — " + x.sabab);
      xatolarEl.appendChild(q);
    });
  }

  /* `tanlov`: {printer} yoki {brauzer: true}. Printer topilmasa yoki tasdiq kerak bo'lsa oyna ochiladi. */
  async function yubor(tanlov, tasdiq) {
    if (band) return;
    band = true;
    var faqat = qoldiq;
    tugma.disabled = qoldiqTugma.disabled = yuborTugma.disabled = brauzerTugma.disabled = true;
    holatYoz("Yuborilmoqda…");
    if (chiqqan && !faqat && !qaytaId) qaytaId = yangiId();
    var d = null, xato = null;
    try {
      d = await sorov(panel.dataset.chop, {
        id: faqat ? null : qaytaId, qoldiq: faqat, printer: tanlov.printer, brauzer: !!tanlov.brauzer,
        olcham: olcham(), tasdiq: !!tasdiq });
    } catch (e) { xato = e; }
    band = tugma.disabled = qoldiqTugma.disabled = brauzerTugma.disabled = false;
    yuborTugma.disabled = !printerEl.value;
    if (xato) {
      if (xato.javob && (xato.javob.tanlash || xato.javob.tasdiq)) {
        holatYoz("");
        och(xato.javob.tanlash ? xato.message : "");
      } else {
        holatYoz(xato.message, true);
        izoh.textContent = xato.message;
      }
      return;
    }
    if (oyna.open) oyna.close();
    var birinchi = !chiqqan;
    chiqqan = true;
    if (!faqat) qaytaId = null;
    tugma.querySelector("span").textContent = "Shtrixlarni qayta chiqarish";
    if (tanlov.brauzer && (faqat ? d.brauzer : !(birinchi && d.takror))) {
      location.href = d.bosma + (faqat ? "&" : "?") + "chop=1";
      return;
    }
    kuzat(d.id);
  }

  function printerlarni_qoy(royxat) {
    var oxirgi = oqi(E.PRINTER_KALIT);
    printerEl.replaceChildren();
    royxat.slice().sort(function (a, b) { return E.printerOchko(b.nom, oxirgi) - E.printerOchko(a.nom, oxirgi); })
      .forEach(function (p) { printerEl.add(new Option(p.nom + " · " + p.port, p.nom)); });
  }

  /* Printer va o'lcham tanlash oynasi; 500 dan ko'p shtrixga tasdiq ham shu yerda olinadi. */
  async function och(xabar, d) {
    var soni = qoldiq ? chiqmadi : jami;
    document.getElementById("shtrix-sarlavha").textContent =
      String(soni).replace(/\B(?=(\d{3})+$)/g, " ") + (qoldiq ? " ta chiqmagan shtrix qayta chiqadi" : " ta shtrix chiqadi");
    document.getElementById("shtrix-eslatma").hidden = !qoldiq;
    olchamEl.value = olcham();
    printerEl.replaceChildren();
    yuborTugma.disabled = true;
    izoh.textContent = "Printerlar olinmoqda…";
    if (!oyna.open) oyna.showModal();
    try {
      d = d || await sorov(panel.dataset.printerlar);
      printerlarni_qoy(d.printerlar);
      yuborTugma.disabled = band || !d.printerlar.length;
      izoh.textContent = d.brauzer ? d.sabab : xabar || (!d.printerlar.length ? "Printer topilmadi." :
        soni > +panel.dataset.chegara ? "Shtrix ko'p — printerda qog'oz yetishini tekshiring." : "");
    } catch (e) { izoh.textContent = e.message; }
  }

  async function avto() {
    var printer = oqi(E.PRINTER_KALIT);
    if (kop) return och("");
    if (printer && oqi(USUL_KALIT) !== "brauzer") return yubor({ printer: printer });
    var d;
    try { d = await sorov(panel.dataset.printerlar); }
    catch (e) { return holatYoz(e.message, true); }
    if (d.brauzer && oqi(USUL_KALIT) === "brauzer") return yubor({ brauzer: true });
    if (d.printerlar.some(function (p) { return p.nom === printer; })) return yubor({ printer: printer });
    och("", d);
  }

  tugma.addEventListener("click", function () { qoldiq = null; och(""); });
  qoldiqTugma.addEventListener("click", function () { qoldiq = kuzatilgan; och(""); });
  document.getElementById("shtrix-bekor").addEventListener("click", function () { oyna.close(); });
  olchamEl.addEventListener("change", function () { E.yoz(olchamEl.value); });
  brauzerTugma.addEventListener("click", function () {
    E.yoz("brauzer", USUL_KALIT);
    yubor({ brauzer: true }, true);
  });
  document.getElementById("shtrix-forma").addEventListener("submit", function (e) {
    e.preventDefault();
    if (!printerEl.value) return;
    E.yoz(printerEl.value, E.PRINTER_KALIT);
    E.yoz("printer", USUL_KALIT);
    yubor({ printer: printerEl.value }, true);
  });

  if (panel.hasAttribute("data-avto")) history.replaceState(null, "", location.pathname);
  if (panel.dataset.oxirgi) kuzat(panel.dataset.oxirgi);
  else if (panel.hasAttribute("data-avto")) avto();
})();
