/* Savatdagi − / + tugmalari: sahifa qayta yuklanmaydi.

   Bosilganda miqdor, qator summasi va pastdagi «Jami» darhol o'zgaradi, saqlash orqada ketadi (fetch, X-Requested-With: fetch —
   server JSON qaytaradi: qator miqdori va «Jami»). Har qator uchun bir vaqtda bitta so'rov:
   ketma-ket bosishlar yig'iladi va oxirgisidan KUTISH ms keyin birga yuboriladi (har bosishga
   alohida so'rov ketsa hostda navbat bo'lib qolardi).
   Server oxirgi tasdiqlagan miqdor `eski_miqdor` bo'lib boradi — eskirgan so'rov o'tmaydi.
   Saqlash tugamagan paytda boshqa forma (masalan «Sotuvni yakunlash») yuborilsa, avval
   saqlash tugashi kutiladi. */
(function () {
  "use strict";

  var KUTISH = 350;
  var holatlar = new Map();
  // Bir nechta qator bir vaqtda saqlansa javoblar aralash kelishi mumkin — eskirgan «Jami» yozilmasin:
  // ustma-ust so'rovlar bo'lsa, hammasi tugagach «Jami» bir marta qayta so'raladi.
  var yolda = 0, jamiEskirgan = false;

  function son(s) { return Number(String(s).replace(/\s/g, "").replace(",", ".")); }
  function yaxlit(n) { return Math.round(n * 1000) / 1000; }
  function matn(n) {
    var q = yaxlit(n).toFixed(3).replace(/0+$/, "").replace(/\.$/, "").split(".");
    var butun = q[0].replace(/\B(?=(\d{3})+(?!\d))/g, " ");
    return q[1] ? butun + "," + q[1] : butun;
  }

  function xabar(t) {
    var q = document.getElementById("xabarlar");
    if (!q) {
      q = document.createElement("div");
      q.id = "xabarlar";
      q.className = "xabarlar";
      q.setAttribute("role", "status");
      q.setAttribute("aria-live", "polite");
      document.body.appendChild(q);
    }
    var d = document.createElement("div");
    d.className = "xabar error";
    var s = document.createElement("span");
    s.textContent = t;
    d.appendChild(s);
    q.appendChild(d);
    setTimeout(function () { d.remove(); }, 5000);
  }

  function holat(td) {
    var h = holatlar.get(td);
    if (!h) {
      var f = td.querySelector(".miqdor-qadam-forma");
      var server = son(f.querySelector("[name=eski_miqdor]").value);
      h = { server: server, maqsad: server, band: false, url: f.getAttribute("action"),
            csrf: f.querySelector("[name=csrfmiddlewaretoken]").value };
      holatlar.set(td, h);
    }
    return h;
  }

  // Qator summasi: narx × miqdor (so'm butunga, dollar 2 xonaga) — server javobi kelguncha ham to'g'ri
  function summaMatn(el, miqdor) {
    var narx = son(el.getAttribute("data-narx"));
    if (el.getAttribute("data-valyuta") === "dollar") return matn(Math.round(narx * miqdor * 100) / 100) + " $";
    return matn(Math.round(narx * miqdor)) + " so'm";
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
    if (!j || !j.toliq) return;
    [["jami", j.som], ["jami-dollar", j.dollar]].forEach(function (p) {
      var el = document.getElementById(p[0]);
      if (el && el.value !== p[1]) {
        el.value = p[1];
        el.dispatchEvent(new Event("input", { bubbles: true }));
      }
    });
  }

  // Pastdagi «Jami» server javobini kutmaydi: ekrandagi qatorlardan darhol hisoblanadi
  // (ombor/hisob.py bilan bir xil). Narxsiz qator bo'lsa tegilmaydi — uni kassir qo'lda yozadi.
  function jamiHisobla() {
    var som = 0, dollar = 0, toliq = true;
    document.querySelectorAll(".qator-summa").forEach(function (el) {
      var f = el.closest("tr").querySelector(".miqdor-qadam-forma");
      if (!f || !el.hasAttribute("data-narx")) { toliq = false; return; }
      var summa = son(el.getAttribute("data-narx")) * holat(f.closest("td")).maqsad;
      if (el.getAttribute("data-valyuta") === "dollar") dollar += summa; else som += summa;
    });
    jamiYoz({ toliq: toliq, som: matn(Math.round(som)), dollar: matn(Math.round(dollar * 100) / 100) });
  }

  function tinchmi() {
    var ok = true;
    holatlar.forEach(function (h) { if (h.band || h.maqsad !== h.server) ok = false; });
    return ok;
  }

  var kutganlar = [];
  function tekshirKutganlar() {
    if (!tinchmi()) return;
    var k = kutganlar;
    kutganlar = [];
    k.forEach(function (fn) { fn(); });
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
    if (h.band) return;
    if (h.maqsad === h.server && !faqatJami) {
      if (kutganlar.length) tekshirKutganlar(); else jaminiYangila();   // sahifa ketayotgan bo'lsa so'ramaymiz
      return;
    }
    h.band = true;
    yolda += 1;
    if (yolda > 1) jamiEskirgan = true;
    var maqsad = h.maqsad;
    var fd = new FormData();
    fd.append("csrfmiddlewaretoken", h.csrf);
    fd.append("amal", "almashtirish");
    fd.append("miqdor", String(maqsad));
    fd.append("eski_miqdor", String(h.server));
    fetch(h.url, { method: "POST", body: fd, credentials: "same-origin",
                   headers: { "X-Requested-With": "fetch", "Accept": "application/json" } })
      .then(function (r) { return r.json().then(function (d) { return [r, d]; }); })
      .then(function (rd) {
        var r = rd[0], d = rd[1];
        if (d.qayta_yukla) { location.reload(); return; }
        if (d.miqdor !== undefined) h.server = son(d.miqdor);
        if (!r.ok) {
          xabar(d.xato || "Miqdor o‘zgarmadi.");
          h.maqsad = h.server;
          korsat(td, h, d.summa);
          jamiHisobla();
        } else {
          korsat(td, h, d.summa);
        }
        if (yolda > 1 || jamiEskirgan) jamiEskirgan = true;
        else if (h.maqsad === h.server) jamiYoz(d.jami);   // yana bosilgan bo'lsa bu «Jami» eskirgan
      })
      .catch(function () {
        xabar("Aloqa uzildi — sahifa yangilanadi.");
        setTimeout(function () { location.reload(); }, 1500);
      })
      .then(function () {
        h.band = false;
        yolda -= 1;
        yubor(td, h);
      });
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
      h.maqsad = yangi;
      korsat(td, h);
      jamiHisobla();
      keyinYubor(td, h);
      return;
    }
    if (!tinchmi()) {
      // Miqdor hali saqlanmoqda: tugashini kutib, shu formani qayta yuboramiz.
      e.preventDefault();
      e.stopImmediatePropagation();
      var tugma = e.submitter || null;
      kutganlar.push(function () {
        if (f.requestSubmit) f.requestSubmit(tugma && tugma.form === f ? tugma : undefined);
        else f.submit();
      });
      holatlar.forEach(function (h, td) { yubor(td, h); });   // endi yig'ib o'tirmaymiz
    }
  }, true);

  window.addEventListener("beforeunload", function (e) {
    if (!tinchmi()) { e.preventDefault(); e.returnValue = ""; }
  });
})();
