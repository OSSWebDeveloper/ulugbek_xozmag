/* Hisobot: «Sof foyda» oynasi.

   Dollar kursi Markaziy bankdan shu yerda, brauzerda so'raladi: bepul hostdagi
   server cbu.uz ga chiqa olmaydi, bank esa brauzerga ruxsat beradi. Kurs
   doim bugungi — tanlangan sanalarga bog'liq emas; javob kelmasa server bergan
   oxirgi kurs qoladi. Odam ustidan o'zi yozsa o'shanisi turadi, maydonni
   bo'shatib chiqsa bugungi kurs qaytadi. */
(function () {
  "use strict";

  var BANK = "https://cbu.uz/uz/arkhiv-kursov-valyut/json/USD/";

  document.addEventListener("DOMContentLoaded", function () {
    var oyna = document.getElementById("foyda-oyna");
    var tugma = document.getElementById("foyda-tugma");
    if (!oyna || !tugma) return;
    var forma = document.getElementById("foyda-forma");
    // Server qo'ygan boshlang'ich sana — bugun (keyin o'zgartirilsa ham shu qoladi)
    var bugun = document.getElementById("foyda-gacha").defaultValue;
    var kurs = document.getElementById("foyda-kurs");
    var manba = document.getElementById("foyda-manba");
    var joy = document.getElementById("foyda-natija");
    var hisobla = document.getElementById("foyda-hisobla");
    var ozi = false, sorov = 0, kursKutilmoqda = Promise.resolve();

    function kursOl() {
      var n = ++sorov;
      if (ozi) return;
      var bekor = new AbortController();
      var soat = setTimeout(function () { bekor.abort(); }, 5000);
      manba.textContent = "Markaziy bankdan olinmoqda…";
      kursKutilmoqda = fetch(BANK + bugun + "/", { signal: bekor.signal, credentials: "omit" })
        .then(function (j) { if (!j.ok) throw new Error(j.status); return j.json(); })
        .then(function (m) {
          var q = Math.round(parseFloat(m[0].Rate));
          if (!(q > 0)) throw new Error("kurs");
          if (n !== sorov || ozi) return;
          kurs.value = String(q);
          window.Pul.tartibla(kurs);
          manba.textContent = "Markaziy bank kursi, " + m[0].Date;
        })
        .catch(function () {
          if (n !== sorov || ozi) return;
          manba.textContent = "Bankdan olinmadi. Kursni tekshiring, kerak bo'lsa o'zingiz yozing.";
        })
        .then(function () { clearTimeout(soat); });
    }

    function och() {
      oyna.classList.add("ochiq");
      kursOl();
      hisobla.focus();
    }
    function yop() {
      oyna.classList.remove("ochiq");
      tugma.focus();
    }

    tugma.addEventListener("click", och);
    oyna.addEventListener("click", function (e) {
      if (e.target === oyna || e.target.closest("[data-yop]")) yop();
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && oyna.classList.contains("ochiq")) yop();
    });
    kurs.addEventListener("input", function () {
      ozi = kurs.value.trim() !== "";
      manba.textContent = ozi ? "O'zingiz yozgan kurs" : "";
    });
    // Bosilganda eski kurs belgilanadi — yangisi darrov ustidan yoziladi
    kurs.addEventListener("focus", function () { kurs.select(); });
    kurs.addEventListener("change", function () { if (!ozi) kursOl(); });
    // Shartlar o'zgarsa eski natija yangi sanalar yonida turib chalg'itmasin
    forma.addEventListener("input", function () { joy.textContent = ""; });

    forma.addEventListener("submit", function (e) {
      e.preventDefault();
      hisobla.disabled = true;
      joy.textContent = "Hisoblanmoqda…";
      kursKutilmoqda.then(function () {
        return fetch(forma.action + "?" + new URLSearchParams(new FormData(forma)),
                     { credentials: "same-origin" });
      }).then(function (j) {
        // 400 — xato matni ham shu bo'lakda keladi; kirish sahifasiga o'tib ketsa — yangilaymiz
        if (j.redirected) { location.reload(); return ""; }
        if (!j.ok && j.status !== 400) throw new Error(j.status);
        return j.text();
      }).then(function (html) {
        joy.innerHTML = html;
      }).catch(function () {
        joy.textContent = "Hisoblab bo'lmadi. Internetni tekshirib, qayta bosing.";
      }).then(function () { hisobla.disabled = false; });
    });
  });
})();
