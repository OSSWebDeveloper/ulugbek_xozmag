/* Jonli qidiruv: har harfda natija o'zi yangilanadi, «Qidirish» ni bosish shart emas.

   <form method="get" data-jonli> — qidiruv formasi; natija bo'laklari — data-jonli-qism="nom".
   Shu sahifaning o'zi yangi so'rov bilan olinadi va faqat bo'laklar almashtiriladi: qidiruv
   maydoni joyida qoladi, qidirish qoidalari esa serverda bitta (ombor/excel.py).
   Bo'laklar almashgach hujjatda «jonli-yangilandi» hodisasi chiqadi.
   Hech narsa topilmasa va server ruxsat bersa ([data-ai]) xodim yozishdan to'xtagach AI dan so'raladi.
   JS yoki aloqa bo'lmasa forma avvalgidek tugma bilan ishlaydi. */
(function () {
  "use strict";

  var KUTISH = 200;      // ms: tez yozilganda har harfga alohida so'rov ketmasin
  var AI_KUTISH = 1200;  // ms: har AI so'rovi pullik, chala yozilgan so'zga ketmasin

  function ula(forma) {
    var soat = null, aiSoat = null, sorov = null, oxirgi = manzil();

    function manzil() {
      var p = new URLSearchParams();
      new FormData(forma).forEach(function (qiymat, nom) {
        qiymat = String(qiymat).trim();
        if (qiymat) p.append(nom, qiymat);
      });
      var satr = p.toString();
      return location.pathname + (satr ? "?" + satr : "");
    }

    function belgila(band) {
      document.querySelectorAll("[data-jonli-qism]").forEach(function (el) {
        el.classList.toggle("jonli-kutmoqda", band);
      });
    }

    function qidir() {
      clearTimeout(soat);
      var yangi = manzil();
      if (yangi === oxirgi) return aidan();      // skaner maydonni o'zi tiklagan yoki faqat bo'shliq qo'shilgan
      oxirgi = yangi;
      ol(yangi, false);
    }

    function aidan() {
      clearTimeout(aiSoat);
      if (!document.querySelector("[data-jonli-qism][data-ai]")) return;
      aiSoat = setTimeout(function () {
        ol(oxirgi + (oxirgi.indexOf("?") < 0 ? "?" : "&") + "ai=1", true);
      }, AI_KUTISH);
    }

    function ol(yol, ai) {
      if (sorov) sorov.abort();          // eski harfning javobi yangisining ustiga tushmasin
      var shu = sorov = new AbortController();
      belgila(true);
      fetch(yol, { credentials: "same-origin", cache: "no-store", signal: shu.signal })
        .then(function (javob) {
          if (!javob.ok || javob.redirected) throw new Error(javob.status);
          return javob.text();
        })
        .then(function (html) {
          if (shu !== sorov) return;
          var sahifa = new DOMParser().parseFromString(html, "text/html");
          document.querySelectorAll("[data-jonli-qism]").forEach(function (el) {
            var yangisi = sahifa.querySelector('[data-jonli-qism="' + el.dataset.jonliQism + '"]');
            if (yangisi) el.replaceWith(document.importNode(yangisi, true));
          });
          document.querySelectorAll(".jadval-quti").forEach(function (el) { el.scrollTop = 0; });
          history.replaceState(history.state, "", oxirgi);   // yangilash va «orqaga» qidiruvni yo'qotmasin
          document.dispatchEvent(new CustomEvent("jonli-yangilandi"));
          if (!ai) aidan();
        })
        .catch(function (xato) {
          if (xato.name === "AbortError" || shu !== sorov) return;
          oxirgi = null;                 // keyingi harf yoki «Qidirish» qayta urinadi
          belgila(false);
          if (ai) return;                // AI javob bermasa oddiy «topilmadi» qoladi
          window.xabarBer("Qidirib bo'lmadi. Internetni tekshirib, qayta urining.", "error");
        });
    }

    // Belgi va valyuta (forma tashqarisida bo'lsa ham, form="..." bilan) darhol qo'llanadi
    document.addEventListener("input", function (e) {
      if (e.target.form !== forma || e.isComposing) return;
      clearTimeout(soat);
      clearTimeout(aiSoat);
      soat = setTimeout(qidir, e.target.type === "text" ? KUTISH : 0);
    });
    forma.addEventListener("submit", function (e) {
      e.preventDefault();
      qidir();
    });
    aidan();                             // sahifa tayyor qidiruv bilan ochilgan bo'lsa
  }

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("form[data-jonli]").forEach(ula);
  });
})();
