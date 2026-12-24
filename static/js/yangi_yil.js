/* Yangi yil taymeri. Qolgan vaqtni server beradi (data-qoldi) — bu yerda faqat sahifa
   ochilgandan beri o'tgan vaqt ayriladi, kompyuter soati noto'g'ri bo'lsa ham farqi yo'q. */
(function () {
  "use strict";

  var taxta = document.getElementById("yy-taymer");
  if (!taxta || taxta.classList.contains("yy-bayram")) return;

  var tugash = Date.now() + Number(taxta.dataset.qoldi) * 1000;
  var joylar = {};
  taxta.querySelectorAll("[data-yy]").forEach(function (b) { joylar[b.dataset.yy] = b; });

  function yoz(nom, son) {
    var matn = (son < 10 ? "0" : "") + son;
    if (joylar[nom].textContent !== matn) joylar[nom].textContent = matn;
  }

  function yangila() {
    var ms = tugash - Date.now();
    if (ms <= 0) { taxta.classList.add("yy-bayram"); return; }
    var s = Math.ceil(ms / 1000);
    yoz("kun", Math.floor(s / 86400));
    yoz("soat", Math.floor(s / 3600) % 24);
    yoz("minut", Math.floor(s / 60) % 60);
    yoz("sekund", s % 60);
    setTimeout(yangila, ms % 1000 || 1000);      // keyingi soniya almashadigan payt
  }
  yangila();
})();
