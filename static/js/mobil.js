/* Mobil kuzatuv: sof foydani hisoblatish, qidiruv, ro'yxat davomi va grafikni o'qish. */
(function () {
  "use strict";

  var BANK = "https://cbu.uz/uz/arkhiv-kursov-valyut/json/USD/";
  var KURS_KALIT = "ux_mobil_kurs";
  var OZ_KURS = "ux_mobil_oz_kurs";      // egasi o'zi yozgan kurs, shu telefonda qoladi

  function ol(manzil) {
    return fetch(manzil, { credentials: "same-origin" }).then(function (j) {
      // Seans tugab kirish sahifasiga o'tib ketsa — butun sahifa yangilanadi
      if (j.redirected) { location.reload(); return new Promise(function () {}); }
      if (!j.ok) throw new Error(j.status);
      return j.text();
    });
  }

  // ---------- Sof foyda ----------
  // Bepul hostdagi server cbu.uz ga chiqa olmaydi, kursni brauzer oladi (foyda.js dagidek).
  // Bankdan kelmasa bo'sh qaytadi — server saytdagi oxirgi kursni ishlatadi.
  function kursOl(bugun) {
    try {
      var eski = JSON.parse(sessionStorage.getItem(KURS_KALIT));
      if (eski && eski.sana === bugun) return Promise.resolve(eski.kurs);
    } catch (e) { /* sessionStorage yopiq bo'lsa ham ishlayversin */ }
    var bekor = new AbortController();
    var soat = setTimeout(function () { bekor.abort(); }, 5000);
    return fetch(BANK + bugun + "/", { signal: bekor.signal, credentials: "omit" })
      .then(function (j) { if (!j.ok) throw new Error(j.status); return j.json(); })
      .then(function (m) {
        var q = Math.round(parseFloat(m[0].Rate));
        if (!(q > 0)) throw new Error("kurs");
        try {
          sessionStorage.setItem(KURS_KALIT, JSON.stringify({ sana: bugun, kurs: q }));
        } catch (e) { /* saqlanmasa keyingi safar yana so'raladi */ }
        return q;
      })
      .catch(function () { return ""; })
      .then(function (q) { clearTimeout(soat); return q; });
  }

  function ozKurs() {
    try { return localStorage.getItem(OZ_KURS) || ""; } catch (e) { return ""; }
  }

  function foydaOl(joy) {
    var n = joy.sorov = (joy.sorov || 0) + 1, ozi = ozKurs();
    (ozi ? Promise.resolve(ozi) : kursOl(joy.dataset.bugun)).then(function (kurs) {
      return ol(joy.dataset.foyda + (kurs ? "&kurs=" + encodeURIComponent(kurs) : "") + (ozi ? "&ozi=1" : ""));
    }).then(function (html) {
      if (n === joy.sorov) joy.innerHTML = html;      // orada kurs yana o'zgargan bo'lsa, eskisi kerak emas
    }).catch(function () {
      if (n !== joy.sorov) return;
      joy.innerHTML = '<p class="m-xato">Hisoblab bo\'lmadi. Internetni tekshiring.</p>'
        + '<button type="button" class="m-qayta">Qayta urinish</button>';
      joy.querySelector("button").addEventListener("click", function () { foydaOl(joy); });
    });
  }

  function kursQoy(kurs) {
    try {
      if (kurs) localStorage.setItem(OZ_KURS, kurs); else localStorage.removeItem(OZ_KURS);
    } catch (e) { /* saqlanmasa bank kursi qoladi */ }
    document.querySelectorAll("[data-foyda]").forEach(foydaOl);
  }

  document.addEventListener("submit", function (e) {
    if (!e.target.matches("[data-kurs]")) return;
    e.preventDefault();
    var matn = e.target.elements.kurs.value.replace(/\s/g, "").replace(",", ".");
    var yaroqli = /^\d{4,6}(\.\d{1,2})?$/.test(matn) && +matn >= 1000 && +matn <= 100000;
    e.target.querySelector(".m-xato").hidden = yaroqli;
    if (yaroqli) kursQoy(matn);
  });
  document.addEventListener("click", function (e) {
    if (e.target.closest("[data-kurs-bank]")) kursQoy("");
  });

  // ---------- Ro'yxatlar ----------
  var sorov = 0;

  function almashtir(manzil, joy) {
    var n = ++sorov;
    joy.setAttribute("aria-busy", "true");
    return ol(manzil + (manzil.indexOf("?") < 0 ? "?" : "&") + "qism=natija").then(function (html) {
      if (n !== sorov) return;            // orada yangi harf yozildi
      joy.innerHTML = html;
      joy.removeAttribute("aria-busy");
      history.replaceState(null, "", manzil);
    }).catch(function () {
      if (n === sorov) location.href = manzil;
    });
  }

  function qidiruvniUla(forma) {
    var maydon = forma.elements.q, joy = document.getElementById(forma.dataset.qidiruv);
    var oxirgi = maydon.value.trim(), soat;

    function qidir() {
      clearTimeout(soat);
      var q = maydon.value.trim();
      if (q === oxirgi) return;
      oxirgi = q;
      // Tanlangan toifa yoki tartib saqlanadi
      var shart = new URLSearchParams(location.search);
      shart.delete("page");
      if (q) shart.set("q", q); else shart.delete("q");
      var satr = shart.toString();
      almashtir(forma.getAttribute("action") + (satr ? "?" + satr : ""), joy);
    }

    maydon.addEventListener("input", function () { clearTimeout(soat); soat = setTimeout(qidir, 400); });
    forma.addEventListener("submit", function (e) { e.preventDefault(); qidir(); maydon.blur(); });
  }

  document.addEventListener("click", function (e) {
    var chip = e.target.closest("[data-almashtir]"), yana = e.target.closest("[data-yana]");
    if (chip) {
      e.preventDefault();
      almashtir(chip.getAttribute("href"), document.getElementById(chip.dataset.almashtir));
    } else if (yana) {
      e.preventDefault();
      if (yana.getAttribute("aria-busy")) return;
      yana.setAttribute("aria-busy", "true");
      yana.textContent = "Yuklanmoqda…";
      ol(yana.getAttribute("href") + "&qism=qatorlar").then(function (html) {
        yana.closest("li").outerHTML = html;
      }).catch(function () {
        yana.removeAttribute("aria-busy");
        yana.textContent = "Yuklanmadi. Qayta bosing";
      });
    }
  });

  // ---------- Grafik: barmoq tekkan ustunning kuni va puli yuqorida yoziladi ----------
  function grafikniUla(quti) {
    var joy = quti.querySelector(".m-ustunlar");
    var ustunlar = joy.querySelectorAll(".m-ustun");
    var nom = quti.querySelector("[data-nom]"), qiymat = quti.querySelector("[data-qiymat]");

    function tanla(e) {
      if (e.type === "pointermove" && e.pointerType === "mouse" && !e.buttons) return;
      var r = joy.getBoundingClientRect();
      var i = Math.floor((e.clientX - r.left) / r.width * ustunlar.length);
      var u = ustunlar[Math.max(0, Math.min(ustunlar.length - 1, i))];
      ustunlar.forEach(function (x) { x.classList.toggle("tanlangan", x === u); });
      nom.textContent = u.dataset.nom;
      qiymat.textContent = u.dataset.qiymat;
    }
    joy.addEventListener("pointerdown", tanla);
    joy.addEventListener("pointermove", tanla);
  }

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("[data-foyda]").forEach(foydaOl);
    document.querySelectorAll("[data-qidiruv]").forEach(qidiruvniUla);
    document.querySelectorAll("[data-grafik]").forEach(grafikniUla);
    // Tanlangan chip ekrandan tashqarida qolmasin
    document.querySelectorAll(".m-chiplar [aria-current]").forEach(function (c) {
      c.parentNode.scrollLeft = c.offsetLeft - 16;
    });
  });
})();
