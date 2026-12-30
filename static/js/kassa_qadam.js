/* Savatdagi − / + tugmalari: sahifa qayta yuklanmaydi.

   Bosilganda miqdor, qator summasi va pastdagi «Jami» darhol o'zgaradi, saqlash orqada ketadi (fetch, X-Requested-With: fetch —
   server JSON qaytaradi: qator miqdori va «Jami»). Har qator uchun bir vaqtda bitta so'rov:
   ketma-ket bosishlar yig'iladi va oxirgisidan KUTISH ms keyin birga yuboriladi (har bosishga
   alohida so'rov ketsa hostda navbat bo'lib qolardi).
   Server oxirgi tasdiqlagan miqdor `eski_miqdor` bo'lib boradi — eskirgan so'rov o'tmaydi.
   Saqlash tugamagan paytda boshqa forma (masalan «Sotuvni yakunlash») yuborilsa, avval
   saqlash tugashi kutiladi. Miqdor saqlanmasa yakunlash to'xtaydi: kassir boshqa summani ko'rgan edi.
   Navbatda bitta forma turadi (har biri sahifani yangilaydi). Tovar qo'shish ustun va jimgina
   yo'qolmaydi: aloqa uzilsa tiklanguncha kutadi, sahifa yangilansa kassirga aytiladi.
   Aloqa uzuq bo'lsa navbat faqat «Jami» so'rovi o'tgandan keyin yuboriladi. Navbatdagi tovar
   panelda ko'rinib turadi, «C» yoki «Bekor qilish» uni (hali yuborilmagan bo'lsa) bekor qiladi.
   «Jami» ga qo'lda (savdolashib) yozilgan summani kechikib kelgan javob o'zgartirmaydi. */
(function () {
  "use strict";

  var KUTISH = 350, QAYTA = 3000;   // QAYTA — aloqa uzilsa qancha kutib qayta yuboriladi
  var holatlar = new Map();
  // Bir nechta qator bir vaqtda saqlansa javoblar aralash kelishi mumkin — eskirgan «Jami» yozilmasin:
  // ustma-ust so'rovlar bo'lsa, hammasi tugagach «Jami» bir marta qayta so'raladi.
  var yolda = 0, jamiEskirgan = false;
  var jamiQolda = false;    // oxirgi − / + dan keyin «Jami» ni kassir o'zi yozdi
  var ozimiz = false;       // «Jami» ga shu skript yozyapti
  var ketyapti = false;     // sahifa qayta yuklanyapti — endi hech narsa yuborilmaydi
  var uzilgan = false;
  var YOQOLDI = "kassa_qadam_yoqoldi";   // sahifa yangilangandan keyin aytiladigan gap (sessionStorage)
  var ESKIRADI = 12 * 3600 * 1000;       // bundan eski gap (kechagi) aytilmaydi

  function son(s) { return Number(String(s).replace(/\s/g, "").replace(",", ".")); }
  function yaxlit(n) { return Math.round(n * 1000) / 1000; }
  function matn(n) {
    var q = yaxlit(n).toFixed(3).replace(/0+$/, "").replace(/\.$/, "").split(".");
    var butun = q[0].replace(/\B(?=(\d{3})+(?!\d))/g, " ");
    return q[1] ? butun + "," + q[1] : butun;
  }

  /* Pul aniq (butun sonlarda) hisoblanadi: suzuvchi nuqtada 1,255 × 3 = 3,7649999… bo'lib,
     server 3,77 degan joyda ekran 3,76 ko'rsatardi. Birlik: so'm — 1, dollar — 1 sent. */
  function mayda(n, xona) {
    var q = String(n).replace(/\s/g, "").replace(",", ".").split(".");
    return BigInt(q[0] + ((q[1] || "") + "0".repeat(xona)).slice(0, xona));
  }
  function qatorPuli(el, miqdor) {
    var sent = el.getAttribute("data-valyuta") === "dollar" ? 100n : 1n;
    var p = mayda(el.getAttribute("data-narx"), 4) * mayda(miqdor.toFixed(3), 3) * sent;
    return (p + 5000000n) / 10000000n;       // 4 + 3 xona, yarmi yuqoriga (ombor/hisob.py dagidek)
  }
  function pulMatn(p, dollar) {
    var s = String(p), kasr = "";
    if (dollar) {
      s = s.padStart(3, "0");
      kasr = s.slice(-2).replace(/0+$/, "");
      s = s.slice(0, -2);
    }
    return s.replace(/\B(?=(\d{3})+(?!\d))/g, " ") + (kasr ? "," + kasr : "");
  }

  function xabar(t, muddat) {
    var q = document.getElementById("xabarlar");
    if (!q) {
      q = document.createElement("div");
      q.id = "xabarlar";
      q.className = "xabarlar";
      q.setAttribute("role", "status");
      q.setAttribute("aria-live", "polite");
      document.body.appendChild(q);
    }
    var oxirgi = q.lastElementChild;
    if (oxirgi && oxirgi.textContent === t) return;    // tez bosilganda bir xil gap takrorlanmasin
    var d = document.createElement("div");
    d.className = "xabar error";
    var s = document.createElement("span");
    s.textContent = t;
    d.appendChild(s);
    d.onclick = function () { d.remove(); };
    q.appendChild(d);
    setTimeout(function () { d.remove(); }, muddat || 5000);
  }

  // Ekrandagi chek yoki qarz hujjati («chek #12»)
  function hujjatNomi() {
    var el = document.querySelector("[data-hujjat]");
    return el ? el.getAttribute("data-hujjat") : "";
  }

  function eslanganlar() {
    try {
      var r = JSON.parse(sessionStorage.getItem(YOQOLDI) || "[]");
      return Array.isArray(r) ? r : [];
    } catch (e) { return []; }     // eski versiya oddiy matn yozgan
  }

  function eslabQol(gap) {
    try {
      var r = eslanganlar();
      r.push({ gap: gap, hujjat: hujjatNomi(), vaqt: Date.now() });
      sessionStorage.setItem(YOQOLDI, JSON.stringify(r));
    } catch (e) { /* sessionStorage yopiq */ }
  }

  // Boshqa hujjat ochilgan bo'lsa gap shu yerga tegishli bo'lib ko'rinmasin
  function eslanganMatn(x, hozir) {
    if (!x.hujjat || x.hujjat === hozir) return x.gap;
    return "Boshqa hujjat — " + x.hujjat + ": " + x.gap + " Bu yerga emas, o'sha hujjatga qo'shing.";
  }

  // bildirishnoma.js dan keyin: u sahifadagi xabarlarni 5 soniyada o'chiradi, bu uzoqroq tursin
  document.addEventListener("DOMContentLoaded", function () {
    try {
      var r = eslanganlar();
      sessionStorage.removeItem(YOQOLDI);
      var hozir = hujjatNomi();
      var gap = r.filter(function (x) { return Date.now() - x.vaqt < ESKIRADI; })
        .map(function (x) { return eslanganMatn(x, hozir); }).join(" ");
      if (gap) xabar(gap, 20000);
    } catch (e) { /* sessionStorage yopiq */ }
  });

  function holat(td) {
    var h = holatlar.get(td);
    if (!h) {
      var f = td.querySelector(".miqdor-qadam-forma");
      var server = son(f.querySelector("[name=eski_miqdor]").value);
      h = { server: server, maqsad: server, band: false, qoldiq: son(f.getAttribute("data-qoldiq")), url: f.getAttribute("action"),
            csrf: f.querySelector("[name=csrfmiddlewaretoken]").value };
      holatlar.set(td, h);
    }
    return h;
  }

  // Qator summasi server javobi kelguncha ham to'g'ri
  function summaMatn(el, miqdor) {
    var dollar = el.getAttribute("data-valyuta") === "dollar";
    return pulMatn(qatorPuli(el, miqdor), dollar) + (dollar ? " $" : " so'm");
  }

  function korsat(td, h, serverSumma) {
    var s = td.querySelector(".miqdor-son");
    if (s) s.textContent = matn(h.maqsad);
    var tr = td.closest("tr");
    var summa = tr && tr.querySelector(".qator-summa");
    if (summa && summa.hasAttribute("data-narx")) {
      summa.querySelector("b").textContent = serverSumma && h.maqsad === h.server ? serverSumma : summaMatn(summa, h.maqsad);
    }
    td.querySelectorAll(".miqdor-qadam-forma").forEach(function (f) {
      f.querySelector("[name=eski_miqdor]").value = String(h.maqsad);
      var t = f.querySelector("button");
      if (f.querySelector("[name=amal]").value === "kamaytir") t.disabled = h.maqsad <= 1;
    });
  }

  function jamiYoz(j) {
    if (!j || !j.toliq || jamiQolda) return;
    ozimiz = true;
    [["jami", j.som], ["jami-dollar", j.dollar]].forEach(function (p) {
      var el = document.getElementById(p[0]);
      if (el && el.value !== p[1]) {
        el.value = p[1];
        el.dispatchEvent(new Event("input", { bubbles: true }));
      }
    });
    ozimiz = false;
  }

  // Klaviatura ham, ekrandagi raqamlar ham (kassa.js) `input` hodisasini chiqaradi
  document.addEventListener("input", function (e) {
    if (!ozimiz && (e.target.id === "jami" || e.target.id === "jami-dollar")) jamiQolda = true;
  });

  // Pastdagi «Jami» server javobini kutmaydi: ekrandagi qatorlardan darhol hisoblanadi
  // (ombor/hisob.py bilan bir xil). Narxsiz qator bo'lsa tegilmaydi — uni kassir qo'lda yozadi.
  function jamiHisobla() {
    var som = 0n, dollar = 0n, toliq = true;
    document.querySelectorAll(".qator-summa").forEach(function (el) {
      var f = el.closest("tr").querySelector(".miqdor-qadam-forma");
      if (!f || !el.hasAttribute("data-narx")) { toliq = false; return; }
      var summa = qatorPuli(el, holat(f.closest("td")).maqsad);
      if (el.getAttribute("data-valyuta") === "dollar") dollar += summa; else som += summa;
    });
    jamiYoz({ toliq: toliq, som: pulMatn(som, false), dollar: pulMatn(dollar, true) });
  }

  function tinchmi() {
    var ok = true;
    if (ketyapti) return ok;
    holatlar.forEach(function (h) { if (h.band || h.maqsad !== h.server) ok = false; });
    return ok;
  }

  var kutganlar = [];
  var navbatQatori = null;   // paneldagi «Navbatda: …»

  // Ushlab turilgan qo'shish va skaner navbati (kassa.js) bitta qatorda: «Navbatda: Sement +2»
  function navbatChiz() {
    if (navbatQatori) { navbatQatori.remove(); navbatQatori = null; }
    var n = kutganlar[0], skan = window.SkanNavbat;
    var nom = (n && n.nom) || "", yana = skan ? skan.soni() : 0;
    if (!nom && yana) { nom = skan.birinchi(); yana -= 1; }
    var forma = n && n.nom ? n.forma : document.getElementById("qator-forma");
    if (!nom || !forma) return;
    navbatQatori = document.createElement("div");
    navbatQatori.className = "navbat-qator";
    var s = document.createElement("span"), t = document.createElement("button");
    s.textContent = "Navbatda: " + nom + (yana ? " +" + yana : "");
    t.type = "button";
    t.className = "tugma tinch kichik";
    t.textContent = "Bekor qilish";
    t.onclick = bekorVaTozala;
    navbatQatori.appendChild(s);
    navbatQatori.appendChild(t);
    forma.insertBefore(navbatQatori, forma.querySelector(".qosh-qator"));
  }

  window.KassaQadam = { chiz: navbatChiz, ketyapti: function () { return ketyapti; } };

  // Navbatda turgani hali yuborilmagan — bekor qilish xavfsiz. Yuborilgani navbatda bo'lmaydi.
  function navbatniBekorQil() {
    var n = kutganlar[0];
    if (!n || !n.nom) return;
    kutganlar = [];
    n.forma.removeAttribute("data-navbatda");
    navbatChiz();
    xabar("«" + n.nom + "» bekor qilindi — chekka qo'shilmaydi.");
  }

  function bekorVaTozala() {
    navbatniBekorQil();
    var c = document.getElementById("tozala-tugma");
    if (c) c.click();        // tanlov ham tozalansin (kassa.js)
  }

  document.addEventListener("click", function (e) {
    if (e.target.closest && e.target.closest("#tozala-tugma")) navbatniBekorQil();
  });

  function tekshirKutganlar() {
    if (uzilgan || !tinchmi()) return;
    var k = kutganlar;
    kutganlar = [];
    navbatChiz();
    k.forEach(function (n) {
      n.forma.removeAttribute("data-navbatda");
      n.yubor();
    });
  }

  // Miqdor saqlanmadi: kutib turgan yakunlash (`hammasi` bo'lsa boshqa formalar ham) yuborilmaydi
  function navbatniToxtat(hammasi) {
    var yakun = false;
    kutganlar = kutganlar.filter(function (n) {
      if (!hammasi && n.forma.id !== "jami-forma") return true;
      if (n.forma.id === "jami-forma") yakun = true;
      n.forma.removeAttribute("data-navbatda");
      return false;
    });
    navbatChiz();
    return yakun ? " Yakunlash to'xtatildi — miqdor va «Jami» ni tekshirib, qayta bosing." : "";
  }

  function qoshilmadi(nom) {
    var gap = "«" + nom + "» qo'shilMADI — qayta skanerlang yoki qayta tanlang.";
    eslabQol(gap);
    xabar(gap, 20000);
  }

  // Sahifa yangilanadi: navbatdagi hech narsa saqlab bo'lmaydi
  function navbatniTashla() {
    kutganlar.forEach(function (n) { if (n.nom) qoshilmadi(n.nom); });
    return navbatniToxtat(true);
  }

  function qaytaYukla() {
    ketyapti = true;
    location.reload();
  }

  function jaminiYangila() {
    if (!jamiEskirgan || yolda > 0 || !tinchmi()) return;
    jamiEskirgan = false;
    var td = holatlar.keys().next().value;
    if (!td) return;
    yubor(td, holat(td), true);
  }

  function keyinYubor(td, h) {
    clearTimeout(h.taymer);
    h.taymer = setTimeout(function () { yubor(td, h); }, KUTISH);
  }

  function yubor(td, h, faqatJami) {
    clearTimeout(h.taymer);
    if (h.band || ketyapti) return;
    if (h.maqsad === h.server && !faqatJami) {
      if (!kutganlar.length) { jaminiYangila(); return; }   // sahifa ketayotgan bo'lsa so'ramaymiz
      if (!uzilgan) { tekshirKutganlar(); return; }
      if (yolda > 0) return;   // bitta tekshiruv yetadi
      faqatJami = true;    // aloqa uzuq: navbatdan oldin «Jami» so'rovi bilan tekshiriladi
    }
    h.band = true;
    yolda += 1;
    if (yolda > 1) jamiEskirgan = true;
    var maqsad = h.maqsad, kutish = 0;
    var fd = new FormData();
    fd.append("csrfmiddlewaretoken", h.csrf);
    fd.append("amal", "almashtirish");
    fd.append("miqdor", String(maqsad));
    fd.append("eski_miqdor", String(h.server));
    fetch(h.url, { method: "POST", body: fd, credentials: "same-origin",
                   headers: { "X-Requested-With": "fetch", "Accept": "application/json" } })
      .then(function (r) {
        uzilgan = false;
        return r.json().then(function (d) { return [r, d]; }, function () { return [r, { buzuq: true }]; });
      })
      .then(function (rd) {
        var r = rd[0], d = rd[1];
        if (d.qayta_yukla) {
          var toxtadi = navbatniTashla();
          if (toxtadi) eslabQol(toxtadi.trim());
          qaytaYukla();
          return;
        }
        if (d.buzuq) {        // JSON emas: server xatosi yoki kirish sahifasi
          ketyapti = true;
          xabar("Miqdor saqlanmadi — sahifa yangilanadi." + navbatniTashla());
          setTimeout(qaytaYukla, 1500);
          return;
        }
        if (d.miqdor !== undefined) h.server = son(d.miqdor);
        if (d.qoldiq !== undefined) h.qoldiq = son(d.qoldiq);
        // Javobi yo'lda yo'qolgan so'rov qayta borgan bo'lsa miqdor allaqachon saqlangan
        if (!r.ok && h.server !== maqsad) {
          // Omborda kam qolgan bo'lsa — bori olinadi, bosishlar butunlay yo'qolmaydi
          h.maqsad = h.server < maqsad && h.maqsad > h.server ? Math.min(h.maqsad, engKop(h)) : h.server;
          xabar((d.xato || "Miqdor o‘zgarmadi.") + navbatniToxtat(false));
          korsat(td, h, d.summa);
          jamiHisobla();
        } else {
          korsat(td, h, d.summa);
        }
        if (yolda > 1 || jamiEskirgan) jamiEskirgan = true;
        else if (h.maqsad === h.server) jamiYoz(d.jami);   // yana bosilgan bo'lsa bu «Jami» eskirgan
      })
      .catch(function () {
        kutish = QAYTA;
        var gap = navbatniToxtat(false);     // tovar qo'shish navbatda qoladi
        var tovar = kutganlar.some(function (n) { return n.nom; }) ? " Tovar aloqa tiklanganda qo'shiladi." : "";
        var nima = h.maqsad === h.server ? "" : " — miqdor hali saqlanmadi";
        if (!uzilgan || gap) xabar("Aloqa uzildi" + nima + ", qayta urinilyapti." + gap + tovar);
        uzilgan = true;
      })
      .then(function () {
        h.band = false;
        yolda -= 1;
        // Navbatda forma bo'lsa «Jami» so'rovi ham aloqa tiklanganini tekshirib qayta boradi
        if (kutish) h.taymer = setTimeout(function () { yubor(td, h, faqatJami && kutganlar.length > 0); }, kutish);
        else yubor(td, h);
      });
  }

  // Savatdagi miqdordan boshlab 1 tadan qo'shganda ombordagidan oshmaydigan eng katta miqdor
  function engKop(h) {
    return yaxlit(h.server + Math.max(0, Math.floor(yaxlit(h.qoldiq - h.server))));
  }

  // Yuborish paytidagi qiymatlar: kutayotganda miqdor yoki tanlov o'zgarsa ham shu tovar ketadi
  function navbatYozuvi(f, tugma) {
    var qoshish = f.id === "qator-forma", nom = "", qiymatlar = [];
    if (qoshish) {
      var el = f.querySelector(".tanlangan-tovar .nom");
      nom = (el && el.textContent) || "Tanlangan tovar";
      ["mahsulot", "miqdor"].forEach(function (k) {
        var m = f.querySelector("[name=" + k + "]");
        if (m) qiymatlar.push([m, m.value]);
      });
    }
    return { forma: f, nom: nom, yubor: function () {
      qiymatlar.forEach(function (q) { q[0].value = q[1]; });
      if (f.requestSubmit) f.requestSubmit(tugma && tugma.form === f ? tugma : undefined);
      else f.submit();
    } };
  }

  // Navbatda bitta forma: ikkita sahifa POST i bir-birini bekor qilardi. Tovar qo'shish boshqasini siqib chiqaradi.
  function navbatgaQoy(f, tugma) {
    var oldingi = kutganlar[0], yangi = navbatYozuvi(f, tugma);
    if (oldingi && (oldingi.nom || !yangi.nom)) {
      if (oldingi.forma !== f) xabar(oldingi.nom ? "Tovar hali qo'shilmadi — u qo'shilgach qayta bosing."
        : "Avvalgi amal kutilmoqda — u tugagach qayta bosing.");
      else if (yangi.nom) xabar("«" + oldingi.nom + "» navbatda turibdi — saqlanishi bilan qo'shiladi.");
      return;
    }
    if (oldingi) {
      oldingi.forma.removeAttribute("data-navbatda");
      xabar((oldingi.forma.id === "jami-forma" ? "Yakunlash to'xtatildi" : "Avvalgi amal bekor qilindi") +
            " — avval tovar qo'shiladi, keyin qayta bosing.");
    } else if (uzilgan && f.id !== "jami-forma") {
      xabar("Aloqa yo'q — " + (yangi.nom ? "tovar aloqa tiklanganda qo'shiladi." : "aloqa tiklanganda bajariladi."));
    }
    f.setAttribute("data-navbatda", "");
    kutganlar = [yangi];
    navbatChiz();
  }

  // Capture: forma.js (data-bir-marta) va boshqa submit tinglovchilaridan oldin ishlaydi.
  window.addEventListener("submit", function (e) {
    var f = e.target;
    if (!(f instanceof HTMLFormElement)) return;
    if (f.classList.contains("miqdor-qadam-forma")) {
      e.preventDefault();
      e.stopImmediatePropagation();
      var td = f.closest("td");
      var h = holat(td);
      var qadam = f.querySelector("[name=amal]").value === "oshir" ? 1 : -1;
      var yangi = yaxlit(h.maqsad + qadam);
      if (yangi < 0.001) return;
      if (qadam > 0 && yangi > h.qoldiq) {
        xabar("Omborda " + matn(h.qoldiq) + " " + f.getAttribute("data-birlik") + " bor. Yangi kirim bo'lgan bo'lsa sahifani yangilang.");
        return;
      }
      h.maqsad = yangi;
      jamiQolda = false;
      korsat(td, h);
      jamiHisobla();
      keyinYubor(td, h);
      return;
    }
    if (ketyapti) {       // sahifa yangilanyapti: hozir yuborilgan so'rov uzilib qolardi
      e.preventDefault();
      e.stopImmediatePropagation();
      var nom = navbatYozuvi(f).nom;
      if (nom) qoshilmadi(nom);
      return;
    }
    if (uzilgan || !tinchmi() || kutganlar.length) {
      // Miqdor hali saqlanmoqda yoki aloqa uzuq: kutib, shu formani keyin yuboramiz.
      e.preventDefault();
      e.stopImmediatePropagation();
      navbatgaQoy(f, e.submitter || null);
      // Tinch bo'lsa qayta urinish taymeri o'zi yuboradi: forma o'z submit i ichida qayta yuborilmaydi
      if (uzilgan || !tinchmi()) holatlar.forEach(function (h, td) { yubor(td, h); });   // endi yig'ib o'tirmaymiz
    }
  }, true);

  window.addEventListener("beforeunload", function (e) {
    if (!tinchmi() || kutganlar.length) { e.preventDefault(); e.returnValue = ""; }
  });
})();
