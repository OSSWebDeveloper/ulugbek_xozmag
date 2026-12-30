/* static/js/kassa_qadam.js testi (brauzersiz, soxta DOM bilan): `node ombor/test_kassa_qadam.js`.
   Asosiy qoida: tovar qo'shish jimgina yo'qolmaydi va ikki marta yuborilmaydi. */
"use strict";
var fs = require("fs"), path = require("path"), vm = require("vm"), assert = require("assert");
var JS = process.env.JS_PAPKA || path.join(__dirname, "..", "static", "js");

function tikla() { return new Promise(function (r) { setImmediate(r); }); }

// `hujjat` — sahifadagi data-hujjat (qaysi chek)
function element() {
  var d = { textContent: "", bolalar: [], ota: null };
  d.appendChild = function (c) {
    c.ota = d;
    d.bolalar.push(c);
    d.textContent = d.bolalar.map(function (b) { return b.textContent; }).join(" ");
  };
  d.remove = function () { if (d.ota) d.ota.bolalar.splice(d.ota.bolalar.indexOf(d), 1); d.ota = null; };
  return d;
}

function sahifa(xotira, chek) {
  xotira = xotira || {};
  var s = { xabarlar: [], ketdi: [], sorovlar: [], taymerlar: [], yuklandi: 0, xotira: xotira };
  var oyna = [], hujjat = [], tayyor = [], bosildi = [];
  var tozala = { id: "tozala-tugma", click: function () {
    var e = { target: { closest: function (q) { return q === "#tozala-tugma" ? tozala : null; } } };
    bosildi.forEach(function (f) { f(e); });
  } };
  function Forma() {}
  var quti = { lastElementChild: null, appendChild: function (c) { this.lastElementChild = c; s.xabarlar.push(c.textContent); } };
  var ctx = {
    HTMLFormElement: Forma, Event: function () {}, Map: Map, BigInt: BigInt,
    FormData: function () { this.append = function () {}; },
    setTimeout: function (f, ms) { var t = { f: f, ms: ms || 0 }; s.taymerlar.push(t); return t; },
    clearTimeout: function (t) { s.taymerlar = s.taymerlar.filter(function (x) { return x !== t; }); },
    location: { reload: function () { s.yuklandi += 1; } },
    sessionStorage: { getItem: function (k) { return xotira[k] || null; }, setItem: function (k, v) { xotira[k] = v; },
                      removeItem: function (k) { delete xotira[k]; } },
    fetch: function () { return new Promise(function (ok, xato) { s.sorovlar.push({ ok: ok, xato: xato }); }); },
    window: { addEventListener: function (t, f) { if (t === "submit") oyna.push(f); if (t === "beforeunload") s.chiqish = f; } },
    document: {
      addEventListener: function (t, f) {
        if (t === "submit") hujjat.push(f);
        if (t === "DOMContentLoaded") tayyor.push(f);
        if (t === "click") bosildi.push(f);
      },
      getElementById: function (i) { return i === "xabarlar" ? quti : i === "tozala-tugma" ? tozala : null; },
      querySelector: function (q) {
        return q === "[data-hujjat]" && chek ? { getAttribute: function () { return chek; } } : null;
      },
      querySelectorAll: function () { return []; },
      createElement: element,
    },
  };
  vm.createContext(ctx);
  ["forma.js", "kassa_qadam.js"].forEach(function (f) { vm.runInContext(fs.readFileSync(path.join(JS, f), "utf8"), ctx); });

  tayyor.forEach(function (f) { f(); });

  s.forma = function (id, maydonlar, nom) {
    var f = new Forma(), atr = { "data-bir-marta": "" };
    var el = {};
    var panel = element();
    f.insertBefore = function (c) { panel.appendChild(c); };
    f.panel = function () { return panel.bolalar.map(function (b) { return b.textContent; }).join(" | "); };
    f.bekorTugma = function () { return panel.bolalar[0].bolalar[1]; };
    Object.keys(maydonlar || {}).forEach(function (k) { el[k] = { value: maydonlar[k] }; });
    f.id = id; f.el = el;
    f.classList = { contains: function () { return false; } };
    f.setAttribute = function (a, v) { atr[a] = v; };
    f.getAttribute = function (a) { return a in atr ? atr[a] : null; };
    f.hasAttribute = function (a) { return a in atr; };
    f.removeAttribute = function (a) { delete atr[a]; };
    f.querySelectorAll = function () { return []; };
    f.querySelector = function (q) {
      if (q.indexOf("tanlangan") > -1) return { textContent: nom };
      var m = /name=(\w+)/.exec(q);
      return m ? el[m[1]] || null : null;
    };
    var ichida = false;
    f.requestSubmit = function () {       // brauzerdagidek: capture, keyin forma.js
      if (ichida) return;                 // o'z submit hodisasi ichida — e'tiborsiz qoldiriladi
      ichida = true;
      var toxta = false;
      var e = { target: f, defaultPrevented: false, preventDefault: function () { e.defaultPrevented = true; },
                stopImmediatePropagation: function () { toxta = true; } };
      oyna.forEach(function (h) { h(e); });
      if (!toxta) hujjat.forEach(function (h) { h(e); });
      ichida = false;
      if (e.defaultPrevented) return;
      var q = { id: id };
      Object.keys(el).forEach(function (k) { q[k] = el[k].value; });
      s.ketdi.push(q);
    };
    return f;
  };

  s.qator = function () {                 // savat qatori va uning «+» tugmasi
    var f = new Forma();
    var el = { amal: { value: "oshir" }, eski_miqdor: { value: "1" }, csrfmiddlewaretoken: { value: "x" } };
    var td = { querySelector: function (q) { return q === ".miqdor-qadam-forma" ? f : null; },
               querySelectorAll: function () { return []; }, closest: function () { return null; } };
    f.classList = { contains: function (c) { return c === "miqdor-qadam-forma"; } };
    f.closest = function () { return td; };
    f.querySelector = function (q) { return el[/name=(\w+)/.exec(q)[1]]; };
    f.getAttribute = function (a) { return a === "data-qoldiq" ? "100" : "/u"; };
    function bos(amal) {
      el.amal.value = amal;
      var e = { target: f, preventDefault: function () {}, stopImmediatePropagation: function () {} };
      oyna.forEach(function (h) { h(e); });
    }
    var plyus = function () { bos("oshir"); };
    plyus.minus = function () { bos("kamaytir"); };
    return plyus;
  };

  s.yur = async function (ms) {           // ms dan oshmagan taymerlarni ishlatadi
    var navbat = s.taymerlar.filter(function (t) { return t.ms <= ms; });
    s.taymerlar = s.taymerlar.filter(function (t) { return t.ms > ms; });
    navbat.forEach(function (t) { t.f(); });
    await tikla();
  };
  s.javob = async function (tana, ok) {
    s.sorovlar.shift().ok({ ok: ok !== false, json: function () {
      return tana ? Promise.resolve(tana) : Promise.reject(new Error("html"));
    } });
    await tikla();
  };
  s.uzil = async function () { s.sorovlar.shift().xato(new Error("net")); await tikla(); };
  s.matn = function () { return s.xabarlar.join(" | "); };
  s.tozala = tozala;
  return s;
}

// Aloqa uzuq, «+» saqlanmagan, «Sement» skanerlangan — navbatda
async function uzuqNavbat(xotira, chek) {
  var s = sahifa(xotira, chek);
  s.plyus = s.qator();
  s.plyus();
  await s.yur(350);
  await s.uzil();
  s.qosh = s.forma("qator-forma", { mahsulot: "7", miqdor: "1" }, "Sement");
  s.qosh.requestSubmit();
  await s.uzil();                       // darrov qayta urinish ham uzildi
  return s;
}

// «+» bosilgan va saqlash yo'lda
async function boshla(xotira, chek) {
  var s = sahifa(xotira, chek);
  s.plyus = s.qator();
  s.plyus();
  await s.yur(350);
  s.qosh = s.forma("qator-forma", { mahsulot: "7", miqdor: "1" }, "Sement");
  s.yakun = s.forma("jami-forma", {});
  return s;
}

// kassa.js: tovar tanlash. Har bir element soxta, faqat `forma` ning navbat belgisi muhim.
function kassa(navbatda) {
  var el = {}, xabarlar = [], tayyor, topildi;
  function yangi() {
    var e = { value: "", textContent: "", dataset: {}, classList: { add: function () {}, remove: function () {}, toggle: function () {}, contains: function () { return false; } },
              addEventListener: function () {}, setAttribute: function () {}, focus: function () {},
              hasAttribute: function () { return false; }, querySelector: function (q) { return ol(q); } };
    return e;
  }
  function ol(k) { return el[k] || (el[k] = yangi()); }
  ol(".chek-royxat tr.yangi").scrollIntoView = function () {};
  var karta = yangi();
  karta.dataset = { id: "9", nom: "Mix", qoldiq: "5", birlik: "kg" };
  var ctx = {
    document: { body: yangi(), getElementById: ol, querySelector: ol, querySelectorAll: function () { return []; },
                addEventListener: function (t, f) { if (t === "DOMContentLoaded") tayyor = f; } },
    window: { addEventListener: function () {}, xabarBer: function (m) { xabarlar.push(m); }, Pul: { son: Number },
              TovarOyna: { izla: function () {}, koddanKarta: function () { return karta; } },
              Skaner: { ulash: function (s) { topildi = s.topilganda; } } },
  };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(path.join(JS, "kassa.js"), "utf8"), ctx);
  tayyor();
  ol("qator-forma").hasAttribute = function (a) { return navbatda && a === "data-navbatda"; };
  topildi({ faol: true, nom: "Mix", miqdor: "2", miqdor_matni: "2", birlik: "kg" }, false);
  return { tanlandi: ol("mahsulot-id").value, matn: xabarlar.join(" | ") };
}

var testlar = {
  "kassa.js: navbat yo'q — tovar tanlanadi": async function () {
    assert.strictEqual(kassa(false).tanlandi, "9");
  },
  "kassa.js: tovar navbatda — yangisi tanlanmaydi, aytiladi": async function () {
    var k = kassa(true);
    assert.strictEqual(k.tanlandi, "");
    assert.match(k.matn, /^Oldingi tovar hali yuborilmadi — Mix/);
    assert.strictEqual(k.matn.indexOf("|"), -1);
  },
  "«Jami» so'rovi uzilsa: navbatdagi tovar yo'qolmaydi, tiklangach bir marta ketadi": async function () {
    var s = sahifa();
    s.qator()();
    s.qator()();
    await s.yur(350);
    await s.javob({ miqdor: "2" });
    await s.javob({ miqdor: "2" });       // endi «Jami» bir marta qayta so'raladi
    var qosh = s.forma("qator-forma", { mahsulot: "7", miqdor: "1" }, "Sement");
    qosh.requestSubmit();
    await s.uzil();
    qosh.requestSubmit();                 // qayta bosildi
    await s.yur(0);
    var ogoh = false;
    s.chiqish({ preventDefault: function () { ogoh = true; } });
    assert.strictEqual(ogoh, true);
    assert.strictEqual(s.ketdi.length, 0);
    await s.yur(3000);
    assert.strictEqual(s.sorovlar.length, 1);   // avval aloqa tekshiriladi
    await s.javob({ miqdor: "2" });
    assert.strictEqual(s.ketdi.length, 1);
  },
  "oddiy yo'l: saqlash tugagach bir marta yuboriladi": async function () {
    var s = await boshla();
    s.qosh.requestSubmit();
    assert.strictEqual(s.ketdi.length, 0);
    await s.javob({ miqdor: "2" });
    assert.deepStrictEqual(s.ketdi, [{ id: "qator-forma", mahsulot: "7", miqdor: "1" }]);
    assert.strictEqual(s.matn(), "");
  },
  "kutishsiz forma to'g'ridan-to'g'ri ketadi": async function () {
    var s = sahifa(), f = s.forma("qator-forma", { mahsulot: "7", miqdor: "1" });
    f.requestSubmit();
    f.requestSubmit();
    assert.strictEqual(s.ketdi.length, 1);
  },
  "aloqa uzilib tiklansa tovar yo'qolmaydi": async function () {
    var s = await boshla();
    s.qosh.requestSubmit();
    await s.uzil();
    assert.strictEqual(s.ketdi.length, 0);
    assert.match(s.matn(), /aloqa tiklanganda qo'shiladi/);
    await s.yur(3000);
    await s.javob({ miqdor: "2" });
    assert.strictEqual(s.ketdi.length, 1);
    assert.strictEqual(s.ketdi[0].mahsulot, "7");
  },
  "aloqa uzuq paytda yangi qo'shish: xabar chiqadi, keyin yuboriladi": async function () {
    var s = await boshla();
    await s.uzil();
    s.xabarlar.length = 0;
    s.qosh.requestSubmit();
    assert.match(s.matn(), /aloqa tiklanganda qo'shiladi/);
    await s.javob({ miqdor: "2" });       // qo'shish darrov qayta urinishni boshlaydi
    assert.strictEqual(s.ketdi.length, 1);
  },
  "yo'qolgan javob (qayta so'rov rad etildi, miqdor saqlangan): bir marta qo'shiladi": async function () {
    var s = await boshla();
    s.qosh.requestSubmit();
    await s.uzil();
    await s.yur(3000);
    await s.javob({ miqdor: "2", xato: "eskirgan" }, false);
    await s.yur(60000);
    assert.strictEqual(s.ketdi.length, 1);
  },
  "kutayotgan forma o'zgarsa ham birinchi tovar ketadi, ikkinchisi rad etiladi": async function () {
    var s = await boshla();
    s.qosh.requestSubmit();
    s.qosh.el.mahsulot.value = "9";
    s.qosh.el.miqdor.value = "5";
    s.qosh.requestSubmit();
    assert.match(s.matn(), /navbatda/);
    await s.javob({ miqdor: "2" });
    assert.deepStrictEqual(s.ketdi, [{ id: "qator-forma", mahsulot: "7", miqdor: "1" }]);
  },
  "kutayotgan «Yakunlash» aloqa uzilsa bekor bo'ladi": async function () {
    var s = await boshla();
    s.yakun.requestSubmit();
    await s.uzil();
    assert.match(s.matn(), /Yakunlash to'xtatildi/);
    await s.yur(3000);
    await s.javob({ miqdor: "2" });
    assert.strictEqual(s.ketdi.length, 0);
    assert.strictEqual(s.yakun.hasAttribute("data-navbatda"), false);
  },
  "tovar navbatda: «Yakunlash» qabul qilinmaydi": async function () {
    var s = await boshla();
    s.qosh.requestSubmit();
    s.yakun.requestSubmit();
    assert.match(s.matn(), /Tovar hali qo'shilmadi/);
    await s.javob({ miqdor: "2" });
    assert.deepStrictEqual(s.ketdi.map(function (q) { return q.id; }), ["qator-forma"]);
  },
  "«Yakunlash» navbatda: tovar qo'shish uni bekor qiladi": async function () {
    var s = await boshla();
    s.yakun.requestSubmit();
    s.qosh.requestSubmit();
    assert.match(s.matn(), /Yakunlash to'xtatildi/);
    await s.javob({ miqdor: "2" });
    assert.deepStrictEqual(s.ketdi.map(function (q) { return q.id; }), ["qator-forma"]);
  },
  "JSON bo'lmagan javob: xabar qayta yuklashdan keyin ham chiqadi": async function () {
    var s = await boshla();
    s.qosh.requestSubmit();
    await s.javob(null, false);
    assert.match(s.matn(), /«Sement» qo'shilMADI/);
    await s.yur(1500);
    assert.strictEqual(s.yuklandi, 1);
    assert.match(sahifa(s.xotira).matn(), /«Sement» qo'shilMADI/);
    assert.strictEqual(sahifa(s.xotira).matn(), "");     // bir marta ko'rsatiladi
    assert.strictEqual(s.ketdi.length, 0);
  },
  "qayta yuklanish kutilayotganda skanerlangan tovar haqida ham aytiladi": async function () {
    var s = await boshla();
    await s.javob(null, false);
    s.qosh.requestSubmit();
    assert.strictEqual(s.ketdi.length, 0);
    assert.match(sahifa(s.xotira).matn(), /«Sement» qo'shilMADI/);
  },
  "qayta_yukla: xabar yangi sahifada chiqadi": async function () {
    var s = await boshla();
    s.qosh.requestSubmit();
    await s.javob({ qayta_yukla: true });
    assert.strictEqual(s.yuklandi, 1);
    assert.strictEqual(s.ketdi.length, 0);
    assert.match(sahifa(s.xotira).matn(), /«Sement» qo'shilMADI/);
  },
  "aloqa uzuq: «−» miqdorni qaytarsa ham tovar so'rovsiz yuborilmaydi": async function () {
    var s = await uzuqNavbat();
    s.plyus.minus();                    // miqdor yana serverdagidek
    await s.yur(350);
    assert.strictEqual(s.ketdi.length, 0);
    assert.strictEqual(s.sorovlar.length, 1);   // avval «Jami» so'rovi
    await s.uzil();
    assert.strictEqual(s.ketdi.length, 0);
    await s.yur(3000);
    await s.javob({ miqdor: "1" });
    await s.yur(60000);
    assert.strictEqual(s.ketdi.length, 1);
  },
  "aloqa uzuq, saqlanmagan miqdor yo'q: skaner ham avval aloqani tekshiradi": async function () {
    var s = sahifa(), plyus = s.qator();
    plyus();
    await s.yur(350);
    await s.uzil();
    plyus.minus();
    await s.yur(350);
    var qosh = s.forma("qator-forma", { mahsulot: "7", miqdor: "1" }, "Sement");
    qosh.requestSubmit();
    assert.strictEqual(s.ketdi.length, 0);
    await s.javob({ miqdor: "1" });
    assert.strictEqual(s.ketdi.length, 1);
  },
  "panelda «Navbatda: Sement» turadi, yuborilganda yo'qoladi": async function () {
    var s = await uzuqNavbat();
    assert.match(s.qosh.panel(), /Navbatda: Sement/);
    await s.yur(3000);
    await s.javob({ miqdor: "2" });
    assert.strictEqual(s.qosh.panel(), "");
    assert.strictEqual(s.ketdi.length, 1);
  },
  "«C» navbatdagi tovarni bekor qiladi": async function () {
    var s = await uzuqNavbat();
    s.tozala.click();
    assert.strictEqual(s.qosh.panel(), "");
    assert.strictEqual(s.qosh.hasAttribute("data-navbatda"), false);
    assert.match(s.matn(), /«Sement» bekor qilindi/);
    await s.yur(3000);
    await s.javob({ miqdor: "2" });
    await s.yur(60000);
    assert.strictEqual(s.ketdi.length, 0);
  },
  "paneldagi «Bekor qilish» ham bekor qiladi": async function () {
    var s = await uzuqNavbat();
    s.qosh.bekorTugma().onclick();
    assert.strictEqual(s.qosh.panel(), "");
    await s.yur(3000);
    await s.javob({ miqdor: "2" });
    assert.strictEqual(s.ketdi.length, 0);
  },
  "yuborilgan tovarni «C» bekor qildim demaydi": async function () {
    var s = await boshla();
    s.qosh.requestSubmit();
    await s.javob({ miqdor: "2" });
    s.tozala.click();
    assert.strictEqual(s.ketdi.length, 1);
    assert.strictEqual(s.matn().indexOf("bekor qilindi"), -1);
  },
  "«C» navbatdagi «Yakunlash» ga tegmaydi": async function () {
    var s = await boshla();
    s.yakun.requestSubmit();
    s.tozala.click();
    await s.javob({ miqdor: "2" });
    assert.deepStrictEqual(s.ketdi.map(function (q) { return q.id; }), ["jami-forma"]);
  },
  "qayta yuklangach boshqa chek ochilsa, qaysi chek ekani aytiladi": async function () {
    var s = await boshla(null, "chek #12");
    s.qosh.requestSubmit();
    await s.javob({ qayta_yukla: true });
    var boshqa = sahifa(s.xotira, "chek #13");
    assert.match(boshqa.matn(), /^Boshqa hujjat — chek #12: «Sement» qo'shilMADI.*Bu yerga emas/);
    assert.strictEqual(sahifa(s.xotira, "chek #12").matn(), "");
  },
  "o'sha chek qayta ochilsa oddiy xabar": async function () {
    var s = await boshla(null, "chek #12");
    s.qosh.requestSubmit();
    await s.javob({ qayta_yukla: true });
    assert.match(sahifa(s.xotira, "chek #12").matn(), /^«Sement» qo'shilMADI/);
  },
  "bir necha soatdan eski xabar ko'rsatilmaydi": async function () {
    var x = { kassa_qadam_yoqoldi: JSON.stringify([{ gap: "eski", hujjat: "chek #1", vaqt: Date.now() - 13 * 3600e3 }]) };
    assert.strictEqual(sahifa(x, "chek #2").matn(), "");
  },
  "ikkala kassa sahifasi qaysi hujjat ekanini beradi": async function () {
    ["sotuv/tahrir.html", "qarz/qarz_tahrir.html"].forEach(function (f) {
      var t = fs.readFileSync(path.join(__dirname, "..", "templates", f), "utf8");
      assert.match(t, /data-hujjat="[^"]*#\{\{ (sotuv|qarz)\.pk \}\}"/);
    });
  },
};

(async function () {
  var yiqildi = 0;
  for (var nom in testlar) {
    try { await testlar[nom](); console.log("OK   " + nom); }
    catch (e) { yiqildi += 1; console.log("FAIL " + nom + " — " + e.message.split("\n")[0]); }
  }
  console.log(Object.keys(testlar).length + " ta test, yiqildi: " + yiqildi);
  process.exitCode = yiqildi ? 1 : 0;
})();
