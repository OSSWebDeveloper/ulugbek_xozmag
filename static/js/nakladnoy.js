/* PDF'dan kirim: ombor sahifasidagi tugma va qoralama qatorida tovar qidirish. */
(function () {
  "use strict";

  // Tugma fayl oynasini ochadi, fayl tanlanishi bilan yuklanadi
  document.querySelectorAll("[data-pdf-kirim]").forEach(function (forma) {
    var fayl = forma.querySelector('input[type="file"]');
    var tugma = forma.querySelector("button");
    tugma.addEventListener("click", function () { fayl.click(); });
    fayl.addEventListener("change", function () {
      if (!fayl.files.length) return;
      tugma.disabled = true;
      tugma.querySelector("span").textContent = "O'qilmoqda…";
      forma.submit();
    });
    // «Orqaga» bilan qaytilganda tugma yana ishlasin
    window.addEventListener("pageshow", function (e) {
      if (e.persisted) window.location.reload();
    });
  });

  // Tuzatilgan sonlar «Omborga saqlash» bilan ketadi. Orada boshqa qator tugmasi bosilsa
  // ham yo'qolmasin — o'sha formaga qo'shib yuboriladi.
  var sonlar = document.querySelectorAll("[data-pdf-son]");
  sonlar.forEach(function (m) {
    m.addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); m.blur(); }   // Enter kirim qilib yubormasin
    });
  });
  document.querySelectorAll('form[action*="/pdf-kirim/qator/"]').forEach(function (forma) {
    forma.addEventListener("submit", function () {
      sonlar.forEach(function (m) {
        if (m.value === m.defaultValue) return;
        var y = document.createElement("input");
        y.type = "hidden"; y.name = m.name; y.value = m.value;
        forma.appendChild(y);
      });
    });
  });

  // Qatorda qidiruv: natijalar taklif tugmalari o'rniga chiqadi
  document.querySelectorAll("[data-pdf-qidiruv]").forEach(function (maydon) {
    var forma = document.getElementById(maydon.dataset.pdfQidiruv);
    var joy = forma.querySelector("[data-natija]");
    var taklif = joy.innerHTML;
    var taymer = null, sorov = 0;

    function yozuv(matn) {
      var d = document.createElement("div");
      d.className = "sust";
      d.textContent = matn;
      return d;
    }

    maydon.addEventListener("keydown", function (e) {
      if (e.key === "Enter") e.preventDefault();
    });
    maydon.addEventListener("input", function () {
      clearTimeout(taymer);
      var soz = maydon.value.trim(), raqam = ++sorov;
      if (!soz) { joy.innerHTML = taklif; return; }
      taymer = setTimeout(function () {
        fetch(maydon.dataset.manzil + "?q=" + encodeURIComponent(soz), { credentials: "same-origin" })
          .then(function (j) { return j.json(); })
          .then(function (javob) {
            if (raqam !== sorov) return;
            joy.textContent = "";
            if (!javob.tovarlar.length) joy.appendChild(yozuv("Topilmadi"));
            javob.tovarlar.slice(0, 8).forEach(function (t) {
              var b = document.createElement("button");
              b.type = "submit"; b.name = "mahsulot"; b.value = t.id;
              b.className = "tugma kichik tinch";
              b.textContent = t.kod + " · " + t.nom;
              joy.appendChild(b);
            });
          })
          .catch(function () {
            if (raqam !== sorov) return;
            joy.textContent = "";
            joy.appendChild(yozuv("Qidiruv ishlamadi — aloqani tekshiring."));
          });
      }, 200);
    });
  });
})();
