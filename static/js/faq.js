/* FAQ: bir vaqtda bitta savol ochiq; ochilayotgan savol ko'z oldidan qochmaydi; chapdagi bo'lim kuzatib boradi. */
(function () {
  "use strict";
  var ildiz = document.querySelector(".faq-sahifa");
  var quti = ildiz && ildiz.closest(".sahifa");
  var yolak = ildiz && ildiz.querySelector(".faq-bolimlar");
  var bolimlar = ildiz ? Array.from(ildiz.querySelectorAll(".faq-bolim")) : [];
  if (!quti || !bolimlar.length) return;

  var havolalar = Array.from(yolak.querySelectorAll(".faq-otish"));
  var surgich = yolak.querySelector(".faq-surgich");
  var sokin = matchMedia("(prefers-reduced-motion: reduce)");
  var tor = matchMedia("(max-width: 900px)");
  var ochiq = null, faol = -1, qulf = false, kadr = 0;
  var VAQT = 340, CHET = 10, PAST = 44;      /* PAST: ostidagi keyingi savol ham ko'rinib tursin */

  /* :root da zoom bor: o'lchov (rect) va scrollTop birliklari farq qilishi mumkin */
  function nisbat() { return quti.getBoundingClientRect().height / quti.offsetHeight || 1; }
  function tepasi(el) { return (el.getBoundingClientRect().top - quti.getBoundingClientRect().top) / nisbat(); }
  function yuqoriChet() { return tor.matches ? yolak.offsetHeight : CHET; }

  /* ---- Siljitish: elementning tepasini `VAQT` ichida `maqsad` ga olib boradi ---- */
  function toxta() { cancelAnimationFrame(kadr); kadr = 0; }
  /* Sekin kompyuterda ochilish VAQT dan kechroq tugaydi, shuning uchun soat emas, animatsiyaning o'zi so'raladi */
  function ochilyapti() {
    return ildiz.getAnimations({ subtree: true }).some(function (a) { return a.transitionProperty === "grid-template-rows"; });
  }
  function olibBor(el, bosh, maqsad) {
    toxta();
    var t0 = performance.now(), vaqt = sokin.matches ? 0 : VAQT, davomEtyapti = true;
    (function qadam(hozir) {
      var t = vaqt ? Math.min(Math.max((hozir - t0) / vaqt, 0), 1) : 1;
      var kerak = bosh + (maqsad - bosh) * (1 - Math.pow(1 - t, 3));
      quti.scrollTop += tepasi(el) - kerak;
      kadr = t < 1 || davomEtyapti || ochilyapti() ? requestAnimationFrame(qadam) : 0;
      davomEtyapti = ochilyapti();       /* tugagach yana bir kadr: oxirgi balandlik bo'yicha joylanadi */
    })(t0);
  }

  /* ---- Bo'limlar ---- */
  function belgila(i) {
    if (i !== faol) {
      faol = i;
      havolalar.forEach(function (h, n) {
        if (n === i) h.setAttribute("aria-current", "true"); else h.removeAttribute("aria-current");
      });
    }
    var h = havolalar[i];
    surgich.className = "faq-surgich faq-rang-" + (i + 1);
    surgich.style.setProperty("--x", h.offsetLeft + "px");
    surgich.style.setProperty("--y", h.offsetTop + "px");
    surgich.style.setProperty("--en", h.offsetWidth + "px");
    surgich.style.setProperty("--boy", h.offsetHeight + "px");
    if (yolak.scrollWidth > yolak.clientWidth) {
      yolak.scrollTo({ left: h.offsetLeft - (yolak.clientWidth - h.offsetWidth) / 2, behavior: sokin.matches ? "auto" : "smooth" });
    }
  }
  /* Qarash chizig'i siljigan sari tepadan pastga tushadi: oxirgi qisqa bo'limlar ham navbati bilan belgilanadi */
  function kuzat() {
    if (qulf || ildiz.classList.contains("yor-ochiq")) return;      /* yordamchi ochiq: bo'limlar yashirin */
    var yol = quti.scrollHeight - quti.clientHeight;
    var ulush = yol > 0 ? quti.scrollTop / yol : 0;
    var chiziq = yuqoriChet() + 20 + ulush * (quti.clientHeight - yuqoriChet() - 40);
    var i = 0;
    bolimlar.forEach(function (b, n) { if (tepasi(b) <= chiziq) i = n; });
    belgila(i);
  }

  havolalar.forEach(function (h, i) {
    h.addEventListener("click", function (e) {
      e.preventDefault();
      qulf = true;
      belgila(i);
      var joy = tepasi(bolimlar[i]);
      if (ochiq) yop(ochiq);          /* boshqa bo'limga o'tildi: video ko'rinmay o'ynab turmasin */
      olibBor(bolimlar[i], joy, yuqoriChet());
      bolimlar[i].querySelector(".faq-bolim-nomi").focus({ preventScroll: true });
    });
  });
  quti.addEventListener("scroll", kuzat, { passive: true });
  /* Odam o'zi siljitsa: avtomatik siljish to'xtaydi, kuzatish qaytadi */
  ["wheel", "touchmove"].forEach(function (n) {
    quti.addEventListener(n, function () { toxta(); qulf = false; }, { passive: true });
  });
  quti.addEventListener("pointerdown", function (e) { if (e.target === quti) { toxta(); qulf = false; } });
  document.addEventListener("keydown", function (e) {
    if (/^(Page(Up|Down)|Home|End|Arrow(Up|Down)|Tab)$/.test(e.key)) { toxta(); qulf = false; }
  });

  /* ---- Video: host uni bo'lib bermaydi (Range yo'q), oqim holida surilsa boshiga qaytib ketardi.
     Shuning uchun butunlay yuklab olinadi, keyin istalgan joyiga suriladi ---- */
  function oyna(q) {
    if (q !== ochiq || ildiz.classList.contains("yor-ochiq")) return;
    var p = q.querySelector("video").play();
    if (p) p.catch(function () { /* brauzer o'zi boshlamasa, videoning tugmasi bor */ });
  }
  function yukla(q) {
    var video = q.querySelector("video"), foiz = q.querySelector(".faq-yuklash"), xato = q.querySelector(".faq-xato");
    if (video.src) { oyna(q); return; }
    if (!foiz.hidden) return;               /* yuklanyapti */
    foiz.textContent = "Video yuklanyapti";
    foiz.hidden = false;
    var s = new XMLHttpRequest();
    s.open("GET", video.dataset.manba);
    s.responseType = "blob";
    s.onprogress = function (e) {
      if (e.lengthComputable) foiz.textContent = "Video yuklanyapti: " + Math.floor(e.loaded / e.total * 100) + "%";
    };
    s.onloadend = function () {
      foiz.hidden = true;
      if (s.status !== 200 || !s.response || s.response.type.indexOf("video/") !== 0) { xato.hidden = false; return; }
      video.src = URL.createObjectURL(s.response);
      video.controls = true;
      oyna(q);
    };
    s.send();
  }

  /* ---- Savollar ---- */
  function yop(q) {
    q.classList.remove("faq-ochiq");
    q.querySelector(".faq-savol").setAttribute("aria-expanded", "false");
    q.querySelector("video").pause();
    if (ochiq === q) { ochiq = null; ildiz.classList.remove("faq-korish"); }
  }
  function och(q) {
    var joy = tepasi(q);        /* oldingi savol yopilishidan avval: harakatsiz rejimda u birdan yopiladi */
    if (ochiq) yop(ochiq);
    var video = q.querySelector("video"), xato = q.querySelector(".faq-xato");
    if (!video.poster) video.poster = video.dataset.muqova;
    xato.hidden = true;
    ochiq = q;
    q.classList.add("faq-ochiq");
    ildiz.classList.add("faq-korish");
    q.querySelector(".faq-savol").setAttribute("aria-expanded", "true");

    /* Savol va video butunicha sig'adigan joyga; sig'ib tursa, qator joyidan jilmaydi */
    var boyi = q.querySelector(".faq-savol").offsetHeight + q.querySelector(".faq-ekran").offsetHeight;
    var past = quti.clientHeight - PAST - boyi;
    qulf = true;
    belgila(bolimlar.indexOf(q.closest(".faq-bolim")));
    olibBor(q, joy, Math.max(yuqoriChet(), Math.min(joy, past)));
    yukla(q);
  }

  ildiz.querySelectorAll(".faq-qator").forEach(function (q) {
    var video = q.querySelector("video");
    q.querySelector(".faq-savol").addEventListener("click", function () {
      if (q === ochiq) { toxta(); yop(q); } else och(q);
    });
    video.addEventListener("play", function () { if (q !== ochiq) video.pause(); });
    video.addEventListener("error", function () { q.querySelector(".faq-xato").hidden = false; });
    q.addEventListener("keydown", function (e) {
      if (e.key !== "Escape" || q !== ochiq || document.fullscreenElement) return;
      yop(q);
      q.querySelector(".faq-savol").focus();
    });
  });

  addEventListener("resize", function () { belgila(faol); kuzat(); });
  kuzat();
  requestAnimationFrame(function () { requestAnimationFrame(function () { ildiz.classList.add("faq-tayyor"); }); });
})();
