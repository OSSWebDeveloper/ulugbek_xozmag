/* Bildirishnomalar: qo'ng'iroq raqami va yangi xabar oynachasi.

   Boshlang'ich holat sahifaning o'zida keladi (#bx-holat), keyin sahifa ko'rinib
   turgandagina 60 soniyada bir so'raladi. Oddiy xabar 10 soniya turib o'zi ketadi
   (qo'ng'iroqda o'qilmagan bo'lib qoladi), muhimi «Ko'rdim» bosilguncha turadi.

   Kassaga xalaqit bermasligi kerak: oynacha fokusni olmaydi — skaner va kassir
   yozayotgan maydon o'z joyida qoladi. Xabar matni faqat `textContent` bilan yoziladi. */
(function () {
  "use strict";

  var ORALIQ = 60000;     // so'rovlar orasi, ms
  var KORINISH = 10000;   // oddiy xabar oynachasi shuncha turadi

  var qongiroq = document.getElementById("bx-qongiroq");
  if (!qongiroq || window.top !== window) return;

  var chek = document.querySelector(".kassa .chek");
  var SIGIM = chek ? 1 : 3;       // kassada bir vaqtda bitta oynacha
  var KALIT = "bx_korsatildi_" + qongiroq.dataset.user;
  var holat = JSON.parse(document.getElementById("bx-holat").textContent);
  var oxirgi = Date.now();        // oxirgi so'rov vaqti
  var navbat = 0;                 // kechikib kelgan eski javob yangisini bosib ketmasin
  var tugadi = false;             // seans tugagan: bekorga so'ralmaydi
  var ochiq = {};                 // id -> oynacha
  var quti = null;

  // Oddiy xabar oynachasi qachon ochilgani: kassada sahifa har tovarda yangilanadi,
  // oynacha esa qolgan vaqtini turib, ikkinchi marta chiqmasligi kerak.
  function xotira() {
    try { return JSON.parse(localStorage.getItem(KALIT)) || {}; } catch (e) { return {}; }
  }
  function eslab(q) {
    try { localStorage.setItem(KALIT, JSON.stringify(q)); } catch (e) { /* localStorage yopiq */ }
  }

  function el(teg, klass, matn) {
    var e = document.createElement(teg);
    e.className = klass;
    if (matn) e.textContent = matn;
    return e;
  }

  function yop(id) {
    if (!ochiq[id]) return;
    ochiq[id].remove();
    delete ochiq[id];
  }

  function och(x, qoldi) {
    if (!quti) {
      quti = el("div", "bx-toastlar");
      quti.setAttribute("role", "status");
      quti.setAttribute("aria-live", "polite");
      // Bosilganda ham fokus avvalgi maydonda qoladi
      quti.addEventListener("mousedown", function (e) { e.preventDefault(); });
      (chek || document.body).appendChild(quti);
    }
    var t = el("div", "bx-toast" + (x.muhim ? " bx-muhim" : ""));
    var bosh = el("div", "bx-toast-bosh");
    bosh.appendChild(el("b", "", x.sarlavha));
    bosh.appendChild(el("time", "", x.vaqt));
    t.appendChild(bosh);
    t.appendChild(el("div", "bx-matn", x.matn));

    var amal = el("div", "bx-toast-amal");
    var toliq = el("a", "tugma tinch kichik", "Ochish");
    toliq.href = qongiroq.href;
    var tugma = el("button", "tugma asosiy kichik", "Ko'rdim");
    tugma.type = "button";
    tugma.addEventListener("click", function () { korildi([x.id], tugma); });
    amal.appendChild(toliq);
    amal.appendChild(tugma);
    t.appendChild(amal);

    quti.appendChild(t);
    ochiq[x.id] = t;
    if (!x.muhim) setTimeout(function () { if (ochiq[x.id] === t) { yop(x.id); chiz(); } }, qoldi + 50);
  }

  /* Ekranni `holat` ga keltiradi. */
  function chiz() {
    var soni = qongiroq.querySelector(".bx-soni");
    soni.hidden = !holat.soni;
    soni.textContent = holat.soni > 99 ? "99+" : holat.soni;

    var bor = {};
    holat.yangi.forEach(function (x) { bor[x.id] = true; });
    Object.keys(ochiq).forEach(function (id) { if (!bor[id]) yop(id); });   // o'qildi yoki o'chirildi

    var eski = xotira(), yangi = {}, hozir = Date.now();
    holat.yangi.forEach(function (x) {
      var vaqti = eski[x.belgi];
      if (vaqti) yangi[x.belgi] = vaqti;
      if (ochiq[x.id] || Object.keys(ochiq).length >= SIGIM) return;
      if (document.querySelector('[data-bx-id="' + x.id + '"]')) return;    // ro'yxat sahifasida ko'rinib turibdi
      if (x.muhim) return och(x);
      if (!vaqti) vaqti = yangi[x.belgi] = hozir;
      var qoldi = KORINISH - (hozir - vaqti);
      if (qoldi > 0) och(x, qoldi);
    });
    eslab(yangi);
  }

  function yubor(manzil, sozlama, xatoda) {
    var raqam = ++navbat;
    sozlama.credentials = "same-origin";
    sozlama.headers = Object.assign({ Accept: "application/json" }, sozlama.headers);
    return fetch(manzil, sozlama).then(function (j) {
      // Kirish sahifasiga burildi yoki ruxsat yo'q — sahifa yangilanmaguncha foydasi yo'q
      if (j.redirected || j.status === 403 || j.status === 404) tugadi = true;
      if (!j.ok || j.redirected) throw new Error(j.status);
      return j.json();
    }).then(function (h) {
      if (raqam !== navbat) return;
      holat = h;
      chiz();
    }).catch(xatoda || function () { /* internet uzildi: keyingi daqiqada yana so'raladi */ });
  }

  function sora() {
    if (tugadi) return;
    oxirgi = Date.now();
    yubor(qongiroq.dataset.soni, { cache: "no-store" });
  }

  function korildi(idlar, tugma) {
    var kuki = /(?:^|; )csrftoken=([^;]+)/.exec(document.cookie);
    var tana = new URLSearchParams();
    idlar.forEach(function (id) { tana.append("id", id); });
    if (tugma) tugma.disabled = true;
    return yubor(qongiroq.dataset.oqildi, {
      method: "POST", body: tana, headers: { "X-CSRFToken": kuki ? kuki[1] : qongiroq.dataset.csrf }
    }, function () {
      if (!tugma) return;
      tugma.disabled = false;
      if (window.xabarBer) window.xabarBer("Saqlanmadi. Internetni tekshiring yoki sahifani yangilang.", "error");
    });
  }

  /* Ro'yxat sahifasi: oddiy xabarlar ko'ringan zahoti o'qilgan bo'ladi. */
  function royxatniOqi() {
    var kartalar = [].slice.call(document.querySelectorAll("[data-bx-oqish]"));
    if (!kartalar.length) return;
    korildi(kartalar.map(function (k) { k.removeAttribute("data-bx-oqish"); return k.dataset.bxId; }));
  }

  document.addEventListener("click", function (e) {
    var tugma = e.target.closest("[data-bx-korildi]");
    if (!tugma) return;
    korildi([tugma.dataset.bxKorildi], tugma).then(function () {
      if (!tugma.disabled) return;      // saqlanmadi
      var karta = tugma.closest(".bx-karta");
      karta.classList.remove("bx-yangi");
      karta.querySelector(".bx-yangi-belgi").remove();
      tugma.remove();
    });
  });

  function koringanda() {
    if (document.hidden) return;
    if (Date.now() - oxirgi >= ORALIQ) sora(); else chiz();
    royxatniOqi();
  }

  document.addEventListener("visibilitychange", koringanda);
  setInterval(function () { if (!document.hidden) sora(); }, ORALIQ);
  // «Orqaga» bilan qaytilgan sahifadagi holat eskirgan bo'lishi mumkin
  window.addEventListener("pageshow", function (e) { if (e.persisted) sora(); });
  var kirish = performance.getEntriesByType("navigation")[0];
  if (kirish && kirish.type === "back_forward") { sora(); royxatniOqi(); } else koringanda();
})();
