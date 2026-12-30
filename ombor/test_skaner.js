/* Kassada ketma-ket skanerlash testi (brauzersiz, soxta DOM va soat bilan): `node ombor/test_skaner.js`.
   Asosiy qoida: skanerlangan tovar jimgina yo'qolmaydi, ikki marta qo'shilmaydi va boshqa
   tovarga aylanmaydi. */
"use strict";
var fs = require("fs"), path = require("path"), vm = require("vm"), assert = require("assert");
var JS = process.env.JS_PAPKA || path.join(__dirname, "..", "static", "js");
var SHABLON = path.join(__dirname, "..", "templates");
var soat = 1e12;

function tikla() { return new Promise(function (r) { setImmediate(r); }); }

// ---------- Soxta DOM ----------
function El(id) {
  this.id = id || ""; this.value = ""; this.textContent = ""; this.dataset = {}; this.hidden = false;
  this.atr = {}; this.bolalar = []; this.ota = null; this.tinglovchi = {}; this.ichki = {}; this.sinflar = {};
  var s = this.sinflar;
  this.classList = {
    add: function (c) { s[c] = true; }, remove: function (c) { delete s[c]; },
    contains: function (c) { return !!s[c]; }, toggle: function (c, h) { if (h) s[c] = true; else delete s[c]; },
  };
}
El.prototype = {
  setAttribute: function (a, v) { this.atr[a] = v; },
  getAttribute: function (a) { return a in this.atr ? this.atr[a] : null; },
  hasAttribute: function (a) { return a in this.atr; },
  removeAttribute: function (a) { delete this.atr[a]; },
  addEventListener: function (t, f) { (this.tinglovchi[t] = this.tinglovchi[t] || []).push(f); },
  dispatchEvent: function (e) { this.chiqar(e.type, e); },
  chiqar: function (t, e) { (this.tinglovchi[t] || []).forEach(function (f) { f(e); }); },
  click: function () { this.chiqar("click", { target: this, preventDefault: function () {} }); },
  appendChild: function (c) { c.ota = this; this.bolalar.push(c); return c; },
  insertBefore: function (c) { return this.appendChild(c); },
  remove: function () { if (this.ota) this.ota.bolalar.splice(this.ota.bolalar.indexOf(this), 1); this.ota = null; },
  querySelector: function (q) { return this.ichki[q] || (this.ichki[q] = new El(q)); },
  querySelectorAll: function () { return []; },
  closest: function () { return this; },
  focus: function () {}, select: function () {}, scrollIntoView: function () {},
};
function matni(el) { return [el.textContent].concat(el.bolalar.map(matni)).join(" ").trim(); }

/* sozlama: chek, yangi (sahifa hozirgina ochilgan), tayyorsiz (DOMContentLoaded hali yo'q),
   xatolar (serverdan kelgan qizil xabarlar), qarz (oynacha), qarzdorlar (kartasi bor id lar) */
function sahifa(xotira, sozlama) {
  sozlama = sozlama || {};
  xotira = xotira || {};
  var boshi = soat;
  var s = { xotira: xotira, xabar: [], ketdi: [], sorov: [], taymer: [], otdi: "" };
  var el = {}, hujjat = {}, oyna = {};
  function ol(id) { return el[id] || (el[id] = new El(id)); }
  function Forma(id) { El.call(this, id); }
  Forma.prototype = Object.create(El.prototype);
  Forma.prototype.requestSubmit = function () {
    var f = this, toxta = false;
    var e = { target: f, defaultPrevented: false, preventDefault: function () { e.defaultPrevented = true; },
              stopImmediatePropagation: function () { toxta = true; } };
    [oyna["submit+"], f.tinglovchi.submit, hujjat.submit, oyna.submit].forEach(function (r) {
      (r || []).forEach(function (h) { if (!toxta) h(e); });
    });
    if (e.defaultPrevented) return;
    var q = { id: f.id };
    if (f.id === "qator-forma") {
      q.mahsulot = ol("mahsulot-id").value;
      q.miqdor = ol("miqdor").value;
      q.saqlangan = JSON.parse(xotira.kassa_skan_navbat || "{}").tovarlar;
    }
    s.ketdi.push(q);
  };
  var forma = el["qator-forma"] = new Forma("qator-forma");
  forma.setAttribute("data-bir-marta", "");
  forma.ichki["[name=mahsulot]"] = ol("mahsulot-id");
  forma.ichki["[name=miqdor]"] = ol("miqdor");
  forma.ichki[".tanlangan-tovar .nom"] = ol("tanlangan").querySelector(".nom");
  forma.ichki[".qosh-qator"] = null;
  forma.querySelector = function (q) { return this.ichki[q] || null; };
  el["jami-forma"] = new Forma("jami-forma");
  el["jami-forma"].setAttribute("data-bir-marta", "");
  ol("jami").value = "1000";
  if (!sozlama.qarz) el["qarzga-tugma"] = null;
  var panel = new El("panel");
  panel.dataset.kodManzil = "/kod/";
  var chek = sozlama.chek || "chek #12";

  function tingla(joy) { return function (t, f, capture) {
    var k = capture && t === "submit" ? "submit+" : t;
    (joy[k] = joy[k] || []).push(f);
  }; }
  var document = {
    body: new El(), activeElement: { tagName: "BODY", closest: function () { return null; } }, addEventListener: tingla(hujjat),
    getElementById: function (i) { return i in el ? el[i] : ol(i); },
    createElement: function () { return new El(); },
    querySelector: function (q) {
      if (q === "[data-hujjat]") { var h = new El(); h.setAttribute("data-hujjat", chek); return h; }
      if (q === ".ong-panel") return panel;
      if (q === ".chek-royxat tbody tr") return new El();
      return null;
    },
    querySelectorAll: function (q) {
      return q !== "#xabarlar .xabar.error span" ? [] : (sozlama.xatolar || []).map(function (m) {
        return { textContent: m };
      });
    },
  };
  ol("xabarlar").appendChild = function (c) { this.lastElementChild = c; s.xabar.push(matni(c)); };
  var window = {
    addEventListener: tingla(oyna), performance: { now: function () { return soat - boshi; } },
    location: { assign: function (m) { s.otdi = m; }, reload: function () {} },
    xabarBer: function (m) { s.xabar.push(m); },
    TovarOyna: { izla: function () {}, koddanKarta: function (j) {
      var k = new El();
      k.dataset = { id: String(j.id), nom: j.nom, qoldiq: "5", birlik: "dona" };
      if (!j.bormi) k.classList.add("yoq");
      return k;
    } },
  };
  var ctx = {
    window: window, document: document, location: window.location, HTMLFormElement: El, Map: Map, BigInt: BigInt,
    Date: { now: function () { return soat; } },
    Event: function (t) { this.type = t; },
    FormData: function () { this.append = function () {}; },
    setTimeout: function (f, ms) { var t = { f: f, vaqt: soat + (ms || 0) }; s.taymer.push(t); return t; },
    clearTimeout: function (t) { s.taymer = s.taymer.filter(function (x) { return x !== t; }); },
    sessionStorage: { getItem: function (k) { return k in xotira ? xotira[k] : null; },
                      setItem: function (k, v) { xotira[k] = String(v); }, removeItem: function (k) { delete xotira[k]; } },
    fetch: function (url) {
      return new Promise(function (ok, xato) { s.sorov.push({ url: url, ok: ok, xato: xato }); });
    },
  };
  Forma.prototype.constructor = Forma;
  vm.createContext(ctx);
  var fayllar = ["skaner.js", "forma.js", "kassa.js", "kassa_qadam.js"];
  if (sozlama.qarz) {
    (sozlama.qarzdorlar || []).forEach(function (id) {
      var k = new El();
      k.dataset = { id: id, nom: "Aliyev Vali", hudud: "" };
      ol("qarzdor-setka").ichki['.qarzdor-karta[data-id="' + id + '"]'] = k;
    });
    ol("qarzdor-setka").querySelector = function (q) { return this.ichki[q] || null; };
    fayllar.push("sotuv_qarz.js");
  }
  fayllar.forEach(function (f) { vm.runInContext(fs.readFileSync(path.join(JS, f), "utf8"), ctx); });

  s.el = ol;
  s.tayyor = function () { (hujjat.DOMContentLoaded || []).forEach(function (f) { f(); }); };
  // `t` — hodisa vaqti (brauzer band bo'lsa ishlovchi ishlagan vaqtdan orqada qoladi)
  s.bos = function (key, t) {
    var toxta = false;
    var e = { key: key, target: {}, timeStamp: t === undefined ? soat - boshi : t,
              preventDefault: function () { e.defaultPrevented = true; },
              stopPropagation: function () {}, stopImmediatePropagation: function () { toxta = true; } };
    (hujjat.keydown || []).forEach(function (h) { if (!toxta) h(e); });
    return e;
  };
  s.harflar = function (kod) { kod.split("").forEach(function (c) { soat += 5; s.bos(c); }); };
  s.skan = function (kod) { s.harflar(kod); soat += 5; s.bos("Enter"); soat += 100; };
  s.ket = function () { (oyna.pagehide || []).forEach(function (f) { f({}); }); };
  s.yur = async function (ms) {
    var oxiri = soat + ms;
    await tikla();
    for (;;) {
      var t = s.taymer.filter(function (x) { return x.vaqt <= oxiri; }).sort(function (a, b) { return a.vaqt - b.vaqt; })[0];
      if (!t) break;
      s.taymer.splice(s.taymer.indexOf(t), 1);
      soat = Math.max(soat, t.vaqt);
      t.f();
      await tikla();
    }
    soat = oxiri;
  };
  // Navbatdagi kod qidiruviga javob: standart — «T<kod>» topildi
  s.javob = async function (qoshimcha) {
    await tikla();
    var q = s.sorov.shift();
    assert.ok(q, "kutilayotgan so'rov yo'q");
    var kod = decodeURIComponent((/k=([^&]*)/.exec(q.url) || [])[1] || "0");
    var d = Object.assign({ topildi: true, faol: true, bormi: true, id: Number(kod), nom: "T" + Number(kod),
                            miqdor: "" }, qoshimcha);
    q.ok({ ok: true, json: function () { return Promise.resolve(d); } });
    await tikla();
  };
  s.uzil = async function () { await tikla(); s.sorov.shift().xato(new Error("net")); await tikla(); };
  s.kodlar = function () {
    return s.sorov.map(function (q) { return decodeURIComponent((/k=([^&]*)/.exec(q.url) || [])[1] || ""); });
  };
  s.qoshildi = function () { return s.ketdi.filter(function (q) { return q.id === "qator-forma"; }); };
  s.matn = function () { return s.xabar.join(" | "); };
  s.panel = function () { return matni(forma); };
  s.yakunla = function () { el["jami-forma"].requestSubmit(); };

  if (!sozlama.tayyorsiz) {
    s.tayyor();
    if (!sozlama.yangi) soat += 2000;
  }
  return s;
}

// Sahifalarni navbat tugaguncha «yangilab», qo'shilganlarni yig'adi
async function davomi(xotira, sozlama) {
  var hamma = [];
  for (var i = 0; i < 10; i += 1) {
    var s = sahifa(xotira, sozlama);
    await s.yur(0);
    if (!s.sorov.length) return { qoshildi: hamma, oxirgi: s };
    await s.javob();
    hamma = hamma.concat(s.qoshildi());
  }
  throw new Error("navbat tugamadi");
}
function idlar(r) { return r.map(function (q) { return q.mahsulot; }); }
function kodlari(n) { return Array.from({ length: n }, function (_, i) { return "00000" + (i + 1); }); }

var testlar = {
  "bitta aylanishda 5 ta skaner: hammasi tartib bilan, har biri bir marta": async function () {
    var x = {}, s = sahifa(x);
    kodlari(5).forEach(s.skan);
    await s.yur(0);
    assert.deepStrictEqual(s.kodlar(), ["000001"]);          // bir vaqtda bitta qidiruv
    await s.javob();
    assert.deepStrictEqual(idlar(s.qoshildi()), ["1"]);
    assert.match(s.panel(), /Navbatda: 000002 \+3/);
    var d = await davomi(x);
    assert.deepStrictEqual(idlar(d.qoshildi), ["2", "3", "4", "5"]);
    assert.strictEqual(d.oxirgi.panel(), "");
  },
  "bir tovar uch marta — uch dona": async function () {
    var x = {}, s = sahifa(x);
    ["000007", "000007", "000007"].forEach(s.skan);
    await s.javob();
    var d = await davomi(x), hamma = s.qoshildi().concat(d.qoshildi);
    assert.deepStrictEqual(hamma.map(function (q) { return q.mahsulot + "x" + q.miqdor; }), ["7x1", "7x1", "7x1"]);
  },
  "sekin qidiruv: keyingilari kutadi, tartib buzilmaydi": async function () {
    var x = {}, s = sahifa(x);
    s.skan("000001");
    await s.yur(30000);
    s.skan("000002");
    s.skan("000003");
    await s.yur(0);
    assert.deepStrictEqual(s.kodlar(), ["000001"]);
    await s.javob();
    await s.yur(5000);
    assert.strictEqual(s.qoshildi().length, 1);              // sahifa yangilanguncha yuborilmaydi
    assert.deepStrictEqual(idlar((await davomi(x)).qoshildi), ["2", "3"]);
  },
  "yuborilayotganda (sahifa yangilanyapti) skanerlangan tovar yo'qolmaydi": async function () {
    var x = {}, s = sahifa(x);
    s.skan("000001");
    await s.javob();
    s.skan("000002");
    assert.strictEqual(s.qoshildi().length, 1);
    assert.deepStrictEqual(idlar((await davomi(x)).qoshildi), ["2"]);
  },
  "ikki marta qo'shilmaydi: forma ketishidan oldin navbatdan o'chadi": async function () {
    var x = {}, s = sahifa(x);
    s.skan("000001");
    s.skan("000002");
    await s.javob();
    assert.deepStrictEqual(s.qoshildi()[0].saqlangan.map(function (y) { return y.kod; }), ["000002"]);
    var s2 = sahifa(x);
    await s2.javob();
    assert.strictEqual(s2.qoshildi().length, 1);
    var s3 = sahifa(x);                                      // natijasi noma'lum — qayta yubormaydi
    await s3.yur(10000);
    assert.strictEqual(s3.sorov.length + s3.qoshildi().length, 0);
  },
  "brauzer 60 ms band bo'lsa ham kod to'liq o'qiladi": async function () {
    var s = sahifa(), t = 5000;
    "4780000008999".split("").forEach(function (c, i) {
      soat += i === 8 ? 60 : 1;
      s.bos(c, t + i * 10);
    });
    soat += 60;
    s.bos("Enter", t + 140);
    await s.yur(0);
    assert.deepStrictEqual(s.kodlar(), ["4780000008999"]);
  },
  "sahifa tayyor bo'lmasidan kelgan skaner saqlanadi": async function () {
    var s = sahifa({}, { tayyorsiz: true });
    soat += 300;
    s.skan("000009");
    assert.strictEqual(s.sorov.length, 0);
    s.tayyor();
    await s.yur(0);
    assert.deepStrictEqual(s.kodlar(), ["000009"]);
  },
  "kod o'rtasida sahifa yangilansa dumi izlanmaydi": async function () {
    var x = {}, eski = sahifa(x);
    eski.harflar("478000000");
    eski.ket();
    var s = sahifa(x, { yangi: true });
    soat += 300;
    s.skan("8999");
    await s.yur(1000);
    assert.strictEqual(s.sorov.length, 0);
    assert.match(s.matn(), /qayta skanerlang/);
  },
  "eski sahifa faqat boshini ko'rib, yangisiga faqat Enter kelsa ham aytiladi": async function () {
    var x = {}, eski = sahifa(x);
    eski.harflar("000007");
    eski.ket();
    var s = sahifa(x, { yangi: true });
    s.bos("Enter");
    assert.match(s.matn(), /qayta skanerlang/);
  },
  "skript ulanishi bilan boshlangan o'qish dum hisoblanadi": async function () {
    var s = sahifa({}, { yangi: true });
    s.skan("008999");
    await s.yur(1000);
    assert.strictEqual(s.sorov.length, 0);
    assert.match(s.matn(), /qayta skanerlang/);
  },
  "yangi sahifada qisqa dum (hatto 2 belgi) izlanmaydi, Enter sahifaga o'tmaydi": async function () {
    for (var dum of ["8999", "99"]) {
      var s = sahifa({}, { yangi: true });
      soat += 300;
      s.harflar(dum);
      soat += 5;
      assert.strictEqual(s.bos("Enter").defaultPrevented, true);
      await s.yur(1000);
      assert.strictEqual(s.sorov.length, 0);
      assert.match(s.matn(), /qayta skanerlang/);
    }
  },
  "yangi sahifada to'liq etiketka kodi qabul qilinadi": async function () {
    var s = sahifa({}, { yangi: true });
    soat += 300;
    s.skan("000027");
    await s.yur(0);
    assert.deepStrictEqual(s.kodlar(), ["000027"]);
  },
  "oddiy holatda qisqa (4 xonali) do'kon kodi ishlaydi": async function () {
    var s = sahifa();
    s.skan("0027");
    await s.yur(0);
    assert.deepStrictEqual(s.kodlar(), ["0027"]);
  },
  "navbat o'rtasida aloqa uzilsa: tiklanganda davom etadi": async function () {
    var x = {}, s = sahifa(x);
    ["000001", "000002", "000003"].forEach(s.skan);
    await s.javob();
    var s2 = sahifa(x);
    await s2.uzil();
    assert.match(s2.matn(), /Aloqa yo'q/);
    for (var i = 0; i < 4; i += 1) { await s2.yur(3000); await s2.uzil(); }
    await s2.yur(3000);
    await s2.javob();
    assert.deepStrictEqual(idlar(s2.qoshildi()), ["2"]);
    assert.deepStrictEqual(idlar((await davomi(x)).qoshildi), ["3"]);
  },
  "miqdor saqlanmay aloqa uzilgan: tovar ushlab turiladi, qolganlari navbatda": async function () {
    var x = {}, s = sahifa(x);
    var f = s.el("qadam"), td = s.el("td");
    f.classList.add("miqdor-qadam-forma");
    f.closest = function () { return td; };
    td.querySelector = function () { return f; };
    td.closest = function () { return null; };
    f.querySelector("[name=amal]").value = "oshir";
    f.querySelector("[name=eski_miqdor]").value = "1";
    f.atr = { "data-qoldiq": "100", action: "/u" };
    f.requestSubmit = s.el("qator-forma").requestSubmit;
    f.requestSubmit();
    await s.yur(350);
    await s.uzil();
    s.skan("000001");
    s.skan("000002");
    await s.javob();                                         // kod qidiruvi (miqdor so'rovi yo'q)
    assert.strictEqual(s.qoshildi().length, 0);
    assert.match(s.panel(), /Navbatda: T1 \+1/);
    await s.yur(3000);
    assert.strictEqual(s.sorov.length, 1);
    s.sorov.shift().ok({ ok: true, json: function () { return Promise.resolve({ miqdor: "2" }); } });
    await s.yur(5000);
    assert.deepStrictEqual(idlar(s.qoshildi()), ["1"]);
    assert.deepStrictEqual(idlar((await davomi(x)).qoshildi), ["2"]);
  },
  "boshqa hujjat ochilsa navbat tashlanadi va nomlari aytiladi": async function () {
    var x = {}, s = sahifa(x);
    s.skan("000001");
    s.skan("000002");
    var s2 = sahifa(x, { chek: "chek #13" });
    await s2.yur(5000);
    assert.strictEqual(s2.sorov.length + s2.qoshildi().length, 0);
    assert.match(s2.matn(), /chek #12.*«000001», «000002» qo'shilMADI/);
    assert.match(s2.panel(), /qo'shilMADI/);
    assert.strictEqual((await davomi(x)).qoshildi.length, 0);
  },
  "2 daqiqadan eski skaner qo'shilmaydi": async function () {
    var x = {}, s = sahifa(x);
    s.skan("000001");
    soat += 121000;
    var s2 = sahifa(x);
    await s2.yur(5000);
    assert.strictEqual(s2.sorov.length, 0);
    assert.match(s2.matn(), /Vaqt o'tib ketdi: «000001»/);
  },
  "bittasining xatosi (yo'q, tugagan, yashirilgan) qolganlarini to'xtatmaydi": async function () {
    var x = {}, s = sahifa(x);
    ["000001", "000002", "000003", "000004"].forEach(s.skan);
    await s.javob({ topildi: false, xato: "bunday kod yo'q" });
    await s.javob({ bormi: false });
    await s.javob({ faol: false });
    await s.javob();
    assert.deepStrictEqual(idlar(s.qoshildi()), ["4"]);
    assert.match(s.matn(), /«000001»: bunday kod yo'q/);
    var keyingi = sahifa(x);                                 // yangilangandan keyin ham ko'rinadi
    assert.match(keyingi.panel(), /bunday kod yo'q.*T2 omborda tugagan.*T3 ombordan yashirilgan/);
    assert.strictEqual(sahifa(x).panel(), "");
  },
  "server bittasini rad etsa: xabar qoladi, keyingisi qo'shiladi": async function () {
    var x = {}, s = sahifa(x);
    s.skan("000001");
    s.skan("000002");
    s.skan("000003");
    await s.javob();
    var s2 = sahifa(x, { xatolar: ["Omborda yetarli emas. T1"] });
    await s2.javob();
    assert.deepStrictEqual(idlar(s2.qoshildi()), ["2"]);
    var s3 = sahifa(x);
    assert.match(s3.panel(), /Omborda yetarli emas\. T1/);
    await s3.javob();
    assert.deepStrictEqual(idlar(s3.qoshildi()), ["3"]);
  },
  "«C» kutayotganlarning hammasini bekor qiladi": async function () {
    var x = {}, s = sahifa(x);
    ["000001", "000002", "000003"].forEach(s.skan);
    s.el("tozala-tugma").click();
    await s.javob();                                         // kechikkan javob e'tiborsiz
    await s.yur(5000);
    assert.strictEqual(s.qoshildi().length, 0);
    assert.match(s.matn(), /Navbat bekor qilindi: «000001», «000002», «000003»/);
    assert.strictEqual(s.panel(), "");
    assert.strictEqual((await davomi(x)).qoshildi.length, 0);
  },
  "paneldagi «Bekor qilish» ham navbatni bekor qiladi": async function () {
    var x = {}, s = sahifa(x);
    s.skan("000001");
    s.skan("000002");
    s.el("qator-forma").bolalar[0].bolalar[1].onclick();
    assert.strictEqual(s.panel(), "");
    assert.strictEqual((await davomi(x)).qoshildi.length, 0);
  },
  "skanerlar kutayotganda «Yakunlash» o'tmaydi": async function () {
    var x = {}, s = sahifa(x);
    s.skan("000001");
    s.skan("000002");
    s.yakunla();
    await s.javob();
    s.yakunla();
    assert.deepStrictEqual(s.ketdi.map(function (q) { return q.id; }), ["qator-forma"]);
    assert.match(s.matn(), /hali qo'shilmadi/);
    var d = await davomi(x);
    d.oxirgi.yakunla();
    assert.deepStrictEqual(d.oxirgi.ketdi.map(function (q) { return q.id; }), ["jami-forma"]);
  },
  "skanerdan oldin yozilgan miqdor faqat shu skanerga": async function () {
    var x = {}, s = sahifa(x);
    s.el("miqdor").value = "20";
    s.skan("000001");
    s.skan("000002");
    await s.javob();
    var hamma = s.qoshildi().concat((await davomi(x)).qoshildi);
    assert.deepStrictEqual(hamma.map(function (q) { return q.miqdor; }), ["20", "1"]);
  },
  "qarz oynasi ochiq: qo'shilmaydi, Enter oynaga o'tmaydi": async function () {
    var s = sahifa({}, { qarz: true });
    s.el("qarz-oyna").classList.add("ochiq");
    var tasdiqlandi = 0;
    s.el("qarz-tasdiq").addEventListener("click", function () { tasdiqlandi += 1; });
    s.el("qarz-tasdiq").disabled = false;
    s.skan("000001");
    await s.yur(5000);
    assert.strictEqual(s.sorov.length + s.qoshildi().length, 0);
    assert.strictEqual(tasdiqlandi, 0);
    assert.strictEqual(s.el("qarz-oyna").classList.contains("ochiq"), true);
    assert.match(s.matn(), /Qarz oynasi ochiq/);
  },
  "tovar qo'shilayotganda «Qarzga» oynasi ochilmaydi": async function () {
    var s = sahifa({}, { qarz: true });
    s.skan("000001");
    s.el("qarzga-tugma").click();
    assert.strictEqual(s.el("qarz-oyna").classList.contains("ochiq"), false);
    assert.match(s.matn(), /Tovar qo'shilyapti/);
  },
  "tasdiqlangan qarzdor tovar qo'shilgandan keyin ham qoladi": async function () {
    var x = {}, s = tasdiqlangan(x);
    var s2 = sahifa(x, { qarz: true, qarzdorlar: ["5"] });
    assert.strictEqual(s2.el("qarz-qarzdor").value, "5");
    assert.strictEqual(s2.el("qarz-tolandi").value, s.el("qarz-tolandi").value);
    assert.strictEqual(s2.el("qarzga-tugma").classList.contains("tanlangan"), true);
    assert.match(s2.matn(), /Qarz tanlovi saqlandi: Aliyev Vali/);
    assert.strictEqual(sahifa(x, { qarz: true, qarzdorlar: ["5"], chek: "chek #13" }).el("qarz-qarzdor").value, "");
  },
  "qarzdor kartasi yo'q bo'lsa tiklanmaydi va ogohlantiriladi": async function () {
    var x = {};
    tasdiqlangan(x);
    var s = sahifa(x, { qarz: true });
    assert.strictEqual(s.el("qarz-qarzdor").value, "");
    assert.match(s.matn(), /Qarz tanlovi saqlanmadi \(Aliyev Vali\)/);
  },
  "«Olib tashlash» saqlangan tanlovni ham o'chiradi": async function () {
    var x = {}, s = tasdiqlangan(x);
    s.el("qarz-olib-tashla").click();
    assert.strictEqual(sahifa(x, { qarz: true, qarzdorlar: ["5"] }).el("qarz-qarzdor").value, "");
  },
  "kassa sahifalari skaner.js ni <head> da, bir marta yuklaydi": async function () {
    ["sotuv/tahrir.html", "qarz/qarz_tahrir.html"].forEach(function (f) {
      var t = fs.readFileSync(path.join(SHABLON, f), "utf8");
      assert.strictEqual(t.split("js/skaner.js").length, 2);
      assert.ok(t.indexOf("js/skaner.js") < t.indexOf("{% block tana %}"), f);
    });
  },
};

// Qarzdor tanlanib tasdiqlangan sahifa
function tasdiqlangan(x) {
  var s = sahifa(x, { qarz: true, qarzdorlar: ["5"] });
  s.el("qarzga-tugma").click();
  var karta = s.el("qarzdor-setka").querySelector('.qarzdor-karta[data-id="5"]');
  s.el("qarz-oyna").chiqar("click", { target: { closest: function (q) {
    return q === ".qarzdor-karta" ? karta : null;
  } } });
  s.el("qarz-tasdiq").click();
  return s;
}

(async function () {
  var yiqildi = 0;
  for (var nom in testlar) {
    try { await testlar[nom](); console.log("OK   " + nom); }
    catch (e) { yiqildi += 1; console.log("FAIL " + nom + " — " + e.message.split("\n")[0]); }
  }
  console.log(Object.keys(testlar).length + " ta test, yiqildi: " + yiqildi);
  process.exitCode = yiqildi ? 1 : 0;
})();
