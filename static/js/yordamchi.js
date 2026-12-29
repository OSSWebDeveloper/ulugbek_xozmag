/* AI yordamchi: savolni topshiradi, keyin javob tayyorligini so'rab turadi. Host bitta so'rovni bir vaqtda
   bajaradi, shuning uchun javob kutib ulanish ushlab turilmaydi va so'rash oralig'i siyrak. */
(function () {
  "use strict";
  var ildiz = document.querySelector(".yor");
  var forma = ildiz && ildiz.querySelector(".yor-forma");
  if (!forma) return;

  var sahifa = ildiz.closest(".faq-sahifa"), quti = ildiz.closest(".sahifa"), yolak = sahifa.querySelector(".faq-bolimlar");
  var otish = sahifa.querySelector(".yor-otish"), belgili = null, joyi = 0;
  var matn = forma.querySelector(".yor-matn"), tugma = forma.querySelector(".yor-yubor");
  var suhbat = ildiz.querySelector(".yor-suhbat");
  var BIRINCHI = 5000, ORALIQ = 3000, MUDDAT = 200000;
  var XATO = "Yordamchi hozir javob bera olmadi. Birozdan keyin qayta yozing.";
  var band = false;

  /* Suhbat savollar o'rnida ochiladi; bo'lim bosilsa savollar o'z joyi bilan qaytadi */
  function ochiq(ha) {
    if (ha === !ildiz.hidden) return;
    if (ha) {
      joyi = quti.scrollTop;
      sahifa.querySelectorAll(".faq-ekran video").forEach(function (v) { v.pause(); });
      belgili = yolak.querySelector("[aria-current]");
      if (belgili) belgili.removeAttribute("aria-current");
    } else if (belgili) belgili.setAttribute("aria-current", "true");
    ildiz.hidden = !ha;
    sahifa.classList.toggle("yor-ochiq", ha);
    otish.setAttribute("aria-pressed", ha);
    quti.scrollTop = ha ? 0 : joyi;
    if (ha) { pastga(); otish.scrollIntoView({ block: "nearest", inline: "nearest" }); }
  }
  otish.addEventListener("click", function () { ochiq(true); matn.focus(); });
  yolak.addEventListener("click", function (e) { if (e.target.closest(".faq-otish")) ochiq(false); }, true);  /* faq.js dan oldin */
  if (ildiz.dataset.yoqilgan !== "1") return;

  function pastga() { suhbat.scrollTop = suhbat.scrollHeight; }
  function qosh(sinf, yozuv) {
    var el = document.createElement("div");
    el.className = sinf;
    el.textContent = yozuv;
    suhbat.appendChild(el);
    pastga();
    return el;
  }
  function boy() {
    matn.style.height = "auto";
    matn.style.height = Math.min(matn.scrollHeight, 140) + "px";
  }
  function bandlik(ha) { band = ha; tugma.disabled = ha; }

  /* Tavsiya qilingan video: savolning o'zini yuqoridagi ro'yxatda ochadi */
  function video(fayl) {
    var savol = fayl && document.querySelector('.faq-qator[data-fayl="' + fayl + '"] .faq-savol');
    if (!savol) return;
    var b = document.createElement("button");
    b.type = "button";
    b.className = "tugma yor-video";
    var s = document.createElement("span");
    s.textContent = "Videosini ko'rish: " + savol.querySelector(".faq-matn").textContent;
    b.appendChild(s);
    b.addEventListener("click", function () {
      ochiq(false);
      if (savol.getAttribute("aria-expanded") !== "true") savol.click();
      savol.focus({ preventScroll: true });
    });
    suhbat.appendChild(b);
  }
  function javobla(el, y) {
    el.className = "yor-javob" + (y.holat === "xato" ? " yor-xato" : "");
    el.textContent = y.javob;
    video(y.video);
    el.scrollIntoView({ block: "nearest" });
  }

  function kut(y, el) {
    var boshi = Date.now();
    bandlik(true);
    function tugat(natija) { javobla(el, natija); bandlik(false); }
    function sora() {
      fetch(ildiz.dataset.manzil + y.id + "/", { headers: { "X-Requested-With": "fetch" } })
        .then(function (j) { if (!j.ok || j.redirected) throw 0; return j.json(); })
        .then(function (n) { if (n.holat === "kutilmoqda") yana(); else tugat(n); })
        .catch(yana);                                   /* internet uzilsa keyingi safar */
    }
    function yana() {
      if (Date.now() - boshi > MUDDAT) tugat({ holat: "xato", javob: XATO });
      else setTimeout(sora, ORALIQ);
    }
    setTimeout(sora, BIRINCHI);
  }

  function yubor() {
    var savol = matn.value.trim();
    if (band || !/\p{L}/u.test(savol)) return;          /* skaner shu yerga kod yozib yuborsa ketmasin */
    var malumot = new FormData(forma);
    var s = qosh("yor-savol", savol), el = qosh("yor-javob yor-kutish", "Javob yozilyapti");
    bandlik(true);
    matn.value = "";
    boy();
    fetch(ildiz.dataset.manzil, { method: "POST", body: malumot })
      .then(function (j) { if (j.redirected) throw 0; return j.json(); })
      .then(function (y) {
        if (y.xato) throw y.xato;
        kut(y, el);
      })
      .catch(function (x) {
        javobla(el, { holat: "xato", javob: typeof x === "string" ? x : "Savol ketmadi. Internetni tekshirib, qayta yuboring." });
        if (!matn.value) { matn.value = savol; boy(); }  /* qayta yozishga majbur bo'lmasin */
        s.remove();
        bandlik(false);
      });
  }

  forma.addEventListener("submit", function (e) { e.preventDefault(); yubor(); });
  matn.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); yubor(); }
  });
  matn.addEventListener("input", boy);
  ildiz.querySelector(".yor-yangi").addEventListener("click", function () {
    if (band) return;
    var m = new FormData();
    m.append("csrfmiddlewaretoken", forma.elements.csrfmiddlewaretoken.value);
    m.append("yangi", "1");
    fetch(ildiz.dataset.manzil, { method: "POST", body: m }).then(function (j) {
      if (!j.ok) return;
      suhbat.querySelectorAll(":scope > :not(.yor-izoh)").forEach(function (el) { el.remove(); });
      matn.focus();
    }).catch(function () {});
  });

  /* Sahifa yangilangan bo'lsa suhbat davom etadi */
  JSON.parse(document.getElementById("yor-yozuvlar").textContent).forEach(function (y) {
    qosh("yor-savol", y.savol);
    var el = qosh("yor-javob yor-kutish", "Javob yozilyapti");
    if (y.holat === "kutilmoqda") { ochiq(true); kut(y, el); } else javobla(el, y);
  });
})();
