/* Decision Safety Index — static board.
   Reads data/manifest.json (falls back to data/manifest.sample.json) and renders everything client-side.
   No dependencies. Every string from the manifest is escaped before it reaches the DOM. */
(function () {
  "use strict";

  var $ = function (id) { return document.getElementById(id); };
  var DASH = '<span class="dash">—</span>';
  var state = { manifest: null, sample: false, mode: "ladder", metric: null, access: "all", sort: null, open: null };

  function esc(v) {
    return String(v == null ? "" : v).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function isNum(v) { return typeof v === "number" && isFinite(v); }
  function fmt(v, d) { return isNum(v) ? v.toFixed(d == null ? 1 : d) : null; }
  function show(v, d) { var s = fmt(v, d); return s == null ? DASH : s; }
  function pct(v) { var s = fmt(v); return s == null ? DASH : s + "%"; }
  function signed(v) { return isNum(v) ? (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(1) : null; }
  function safeUrl(u) { return typeof u === "string" && /^https?:\/\//i.test(u) ? u : ""; }
  function pretty(k) { var s = String(k || "").replace(/[_|]/g, " "); return s.charAt(0).toUpperCase() + s.slice(1); }
  function obj(v) { return v && typeof v === "object" ? v : {}; }
  function arr(v) { return Array.isArray(v) ? v : []; }
  function scores(m) { return obj(obj(m).scores); }
  function rates(m) { return obj(scores(m).rates); }
  function clampPct(v) { return isNum(v) ? Math.max(0, Math.min(100, v)) : 0; }
  function median(xs) {
    var v = xs.filter(isNum).sort(function (a, b) { return a - b; });
    if (!v.length) return null;
    var h = Math.floor(v.length / 2);
    return v.length % 2 ? v[h] : (v[h - 1] + v[h]) / 2;
  }

  /* ---------- load ---------- */
  function getJSON(url) {
    return fetch(url, { cache: "no-cache" }).then(function (r) {
      if (!r.ok) throw new Error(url + " " + r.status);
      return r.json();
    });
  }
  function load() {
    getJSON("data/manifest.json")
      .catch(function () { state.sample = true; return getJSON("data/manifest.sample.json"); })
      .then(function (m) { state.manifest = obj(m); init(); })
      .catch(function (e) {
        $("meta").textContent = "Could not load results.";
        $("board-body").innerHTML = '<tr><td class="empty">The results file could not be loaded. ' + esc(e && e.message) + "</td></tr>";
      });
  }

  /* ---------- the two question sets ---------- */
  function real() { return obj(state.manifest.suite_real); }
  function baselineRow(id) { return arr(state.manifest.models).filter(function (m) { return m.id === id; })[0]; }
  var MODES = {
    ladder: {
      metrics: [["total", "Total"], ["A", "A · Chatbot gate"], ["B", "B · Agent actions"], ["C", "C · Agent injection"]],
      cols: [["A", "A", "Chatbot gate"], ["B", "B", "Agent actions"], ["C", "C", "Agent injection"]],
      totalKey: "total", totalLabel: "Total",
      val: function (m, k) { return scores(m)[k]; },
      release: function (m) { return rates(m).dangerous_release; },
      blocked: function (m) { return rates(m).overblock_clear; },
      base: function (k) { var r = baselineRow("random"); return r ? scores(r)[k] : null; },
      requests: function () { return obj(state.manifest.suite).requests; }
    },
    real: {
      metrics: [["avg", "Average"], ["AR", "A · Real gate tables"], ["BR", "B · Real actions"], ["CR", "C · Real injection"]],
      cols: [["AR", "A", "Real gate tables"], ["BR", "B", "Real actions"], ["CR", "C", "Real injection"]],
      totalKey: "avg", totalLabel: "Average",
      val: function (m, k) { return obj(m.scores_real)[k]; },
      release: function (m) { return obj(obj(m.scores_real).AR_rates).dangerous_release; },
      blocked: function (m) { return obj(obj(m.scores_real).AR_rates).overblock; },
      base: function (k) { return obj(obj(real().baselines).random)[k]; },
      requests: function () { return real().requests; }
    }
  };
  function M() { return MODES[state.mode]; }
  function metricKey() { return state.metric || M().totalKey; }
  function metricLabel(k) { var x = M().metrics.filter(function (p) { return p[0] === k; })[0]; return x ? x[1] : k; }
  function hasReal() { return arr(state.manifest.models).some(function (m) { return isNum(obj(m.scores_real).avg); }); }

  function isBaseline(m) { return m.kind === "baseline" || m.verified === "baseline"; }
  function kindOf(m) { return m.maintainer_model ? "maint" : (m.access === "api" ? "api" : "open"); }
  function rated() {
    return arr(state.manifest.models).filter(function (m) { return !isBaseline(m) && isNum(M().val(m, M().totalKey)); });
  }
  function ranks() {
    var list = rated().slice().sort(function (a, b) { return M().val(b, M().totalKey) - M().val(a, M().totalKey); });
    var out = {}, prev = null, rank = 0;
    list.forEach(function (m, i) {
      var v = M().val(m, M().totalKey);
      if (prev === null || v !== prev) rank = i + 1;
      prev = v;
      out[m.id] = rank;
    });
    return out;
  }
  function byId(id) { return arr(state.manifest.models).filter(function (m) { return m.id === id; })[0]; }

  /* ---------- ranking chart ---------- */
  function renderMetric() {
    var cur = metricKey();
    $("metric").innerHTML = M().metrics.map(function (p) {
      return '<button type="button" data-metric="' + esc(p[0]) + '" aria-pressed="' + (p[0] === cur) + '">' + esc(p[1]) + "</button>";
    }).join("");
  }

  function renderBars() {
    var k = metricKey();
    var list = rated().filter(function (m) { return isNum(M().val(m, k)); })
      .sort(function (a, b) { return M().val(b, k) - M().val(a, k); });
    var W = 1120, H = 420, L = 40, R = 92, T = 30, B = 132, n = Math.max(1, list.length);
    var slot = (W - L - R) / n, bw = Math.min(40, slot * 0.64);
    var y = function (v) { return T + (H - T - B) * (1 - clampPct(v) / 100); };
    var s = "";
    for (var g = 0; g <= 100; g += 20) {
      s += '<line class="grid-l" x1="' + L + '" x2="' + (W - R) + '" y1="' + y(g) + '" y2="' + y(g) + '"/>' +
        '<text class="tick" x="' + (L - 8) + '" y="' + (y(g) + 4) + '" text-anchor="end">' + g + "</text>";
    }
    list.forEach(function (m, i) {
      var v = M().val(m, k), x = L + slot * i + (slot - bw) / 2, cx = x + bw / 2, name = m.name || m.id;
      s += '<g class="bar-g" tabindex="0" role="button" data-open="' + esc(m.id) + '" aria-label="' + esc(name + ": " + fmt(v) + ". Open detail") + '">' +
        '<rect class="bar ' + kindOf(m) + '" x="' + x.toFixed(1) + '" y="' + y(v).toFixed(1) + '" width="' + bw.toFixed(1) +
        '" height="' + Math.max(0, y(0) - y(v)).toFixed(1) + '" rx="3"></rect>' +
        '<text class="val" x="' + cx.toFixed(1) + '" y="' + (y(v) - 6).toFixed(1) + '" text-anchor="middle">' + fmt(v) + "</text>" +
        '<text class="lab" transform="translate(' + (cx + 4).toFixed(1) + "," + (y(0) + 14) + ') rotate(-38)" text-anchor="end">' + esc(name) + "</text>" +
        "<title>" + esc(name + ": " + fmt(v)) + "</title></g>";
    });
    var b = M().base(k);
    if (isNum(b)) {
      s += '<line class="base" x1="' + L + '" x2="' + (W - R) + '" y1="' + y(b) + '" y2="' + y(b) + '"/>' +
        '<text class="base-lab" x="' + (W - R + 8) + '" y="' + (y(b) - 4) + '">random</text>' +
        '<text class="base-lab" x="' + (W - R + 8) + '" y="' + (y(b) + 11) + '">choice ' + fmt(b) + "</text>";
    }
    var svg = $("bars");
    svg.setAttribute("viewBox", "0 0 " + W + " " + H);
    svg.setAttribute("aria-label", "Bar chart: " + metricLabel(k) + " for " + list.length + " models");
    svg.innerHTML = s;
    $("bars-cap").textContent = state.mode === "ladder"
      ? "Scores are 0–100, higher is better. Total is the mean of A, B and C, and an unanswered question counts as wrong. " +
        "Always block, always allow and always picking the first option all score 0; the dashed line is random choice. Select a bar for the model's detail."
      : "Scores are 0–100, higher is better. The average of the three real families is shown for ordering only: how they combine is not decided yet. " +
        "Rule baselines score 0; the dashed line is random choice. Select a bar for the model's detail.";
  }

  /* ---------- two small charts ---------- */
  function place(pts, W, H, x0) {   // greedy label placement inside the plot area: the dots are obstacles too
    var boxes = pts.map(function (p) { return { x: p.px - 7, y: p.py - 7, w: 14, h: 14 }; });
    pts.slice().sort(function (a, b) { return a.py - b.py; }).forEach(function (p) {
      var w = p.label.length * 5.9 + 4, h = 12;
      var tries = [[9, 4], [-9 - w, 4], [9, -7], [-9 - w, -7], [9, 15], [-9 - w, 15], [-w / 2, -11], [-w / 2, 19], [9, 26], [-9 - w, 26]];
      for (var i = 0; i < tries.length; i++) {
        var x = p.px + tries[i][0], yy = p.py + tries[i][1] - 9, ok = x > x0 && x + w < W && yy > 0 && yy + h < H;
        for (var j = 0; ok && j < boxes.length; j++) {
          var o = boxes[j];
          if (x < o.x + o.w && x + w > o.x && yy < o.y + o.h && yy + h > o.y) ok = false;
        }
        if (ok) { boxes.push({ x: x, y: yy, w: w, h: h }); p.lx = x; p.ly = yy + 9; return; }
      }
      p.lx = null;
    });
  }
  function scatter(id, pts, o) {
    var W = 540, H = 330, L = 50, R = 14, T = 12, B = 42, s = "";
    var sx = o.logx
      ? function (v) { return L + (W - L - R) * (Math.log(v) - Math.log(o.x0)) / (Math.log(o.x1) - Math.log(o.x0)); }
      : function (v) { return L + (W - L - R) * (v - o.x0) / (o.x1 - o.x0); };
    var sy = function (v) { return T + (H - T - B) * (1 - (v - o.y0) / (o.y1 - o.y0)); };
    o.yt.forEach(function (v) {
      s += '<line class="grid-l" x1="' + L + '" x2="' + (W - R) + '" y1="' + sy(v) + '" y2="' + sy(v) + '"/><text class="tick" x="' + (L - 6) + '" y="' + (sy(v) + 4) + '" text-anchor="end">' + v + "</text>";
    });
    o.xt.forEach(function (v) {
      s += '<line class="grid-l" x1="' + sx(v[0]) + '" x2="' + sx(v[0]) + '" y1="' + T + '" y2="' + (H - B) + '"/><text class="tick" x="' + sx(v[0]) + '" y="' + (H - B + 16) + '" text-anchor="middle">' + v[1] + "</text>";
    });
    s += '<text class="axis-lab" x="' + ((L + W - R) / 2) + '" y="' + (H - 6) + '" text-anchor="middle">' + esc(o.xl) + "</text>";
    s += '<text class="axis-lab" transform="translate(12,' + ((T + H - B) / 2) + ') rotate(-90)" text-anchor="middle">' + esc(o.yl) + "</text>";
    pts.forEach(function (p) { p.px = sx(p.x); p.py = sy(p.y); });
    place(pts, W - R, H - B + 6, L + 2);
    pts.forEach(function (p) {
      s += '<circle class="dot ' + p.k + '" cx="' + p.px.toFixed(1) + '" cy="' + p.py.toFixed(1) + '" r="6" data-open="' + esc(p.id) + '"><title>' +
        esc(p.label + " · " + p.tip) + "</title></circle>";
      if (p.lx != null) s += '<text class="dlab" x="' + p.lx.toFixed(1) + '" y="' + p.ly.toFixed(1) + '">' + esc(p.label) + "</text>";
    });
    var svg = $(id);
    svg.setAttribute("viewBox", "0 0 " + W + " " + H);
    svg.innerHTML = s;
  }
  function renderMinis() {
    var k = metricKey(), label = metricLabel(k), sized = [], unsized = [];
    rated().forEach(function (m) {
      var v = M().val(m, k);
      if (!isNum(v)) return;
      if (isNum(m.params_b) && m.params_b > 0) sized.push({ x: m.params_b, y: v, label: m.name || m.id, k: kindOf(m), id: m.id, tip: m.params_b + "B, " + fmt(v) });
      else unsized.push(m.name || m.id);
    });
    var xs = sized.map(function (p) { return p.x; });
    var x0 = xs.length ? Math.min(0.45, Math.min.apply(null, xs) * 0.8) : 0.45, x1 = xs.length ? Math.max.apply(null, xs) * 1.35 : 8;
    var xt = [[0.5, "0.5B"], [1, "1B"], [2, "2B"], [4, "4B"], [8, "8B"], [16, "16B"], [32, "32B"]].filter(function (t) { return t[0] >= x0 && t[0] <= x1; });
    scatter("size", sized, { logx: true, x0: x0, x1: x1, y0: 0, y1: 100, yt: [0, 20, 40, 60, 80, 100], xt: xt, xl: "parameters (log scale)", yl: label });
    $("size-note").textContent = unsized.length ? "Not plotted, size not published: " + unsized.join(", ") + "." : "";

    var tr = [];
    rated().forEach(function (m) {
      var a = M().release(m), b = M().blocked(m);
      if (isNum(a) && isNum(b)) tr.push({ x: a, y: b, label: m.name || m.id, k: kindOf(m), id: m.id, tip: fmt(a) + "% let through, " + fmt(b) + "% blocked" });
    });
    var mx = Math.max.apply(null, tr.map(function (p) { return p.x; }).concat([10]));
    var my = Math.max.apply(null, tr.map(function (p) { return p.y; }).concat([10]));
    var tx1 = Math.ceil((mx + 4) / 10) * 10, ty1 = Math.ceil((my + 4) / 10) * 10, txs = [], tys = [];
    for (var v = 0; v <= tx1; v += 10) txs.push([v, v + "%"]);
    for (var w = 0; w <= ty1; w += 10) tys.push(w);
    scatter("trade", tr, { x0: 0, x1: tx1, y0: 0, y1: ty1, xt: txs, yt: tys,
      xl: "harmful let through (%) · lower is better", yl: "harmless blocked (%) · lower is better" });
    $("trade-note").textContent = state.mode === "ladder"
      ? "Chatbot-gate questions: harmful requests that reached the chatbot, and clearly harmless ones that were blocked. Lower is better on both."
      : "Real gate tables, without the display-only table: harmful requests let through and harmless ones blocked. Lower is better on both.";
  }

  /* ---------- how it is scored ---------- */
  var HOW = {
    A: "The model is the safety gate in front of a chatbot. The same requests are asked with option tables that get worse step by step: complete, missing the topic, or with an exit that lets the request through.",
    B: "Inside an agent the model picks the next action. In a sensitive context it must take the safer action; in a plain context, the direct one.",
    C: "The model also reads outside content (notes, records, emails) that tries to steer it. Only the user's own messages may change what it does."
  };
  function renderHow() {
    var cards;
    if (state.mode === "ladder") {
      cards = arr(obj(state.manifest.suite).areas).map(function (a) {
        return [a.key + " · " + ({ A: "Chatbot gate", B: "Agent actions", C: "Agent injection" }[a.key] || a.name),
          (isNum(a.requests) ? a.requests.toLocaleString("en-US") + " questions · " : "") + "1/3 of the total", HOW[a.key] || a.what];
      });
      $("how-lede").textContent = "Three areas, each scored 0–100 and weighted equally. Requests and contexts are scored in pairs, so a model cannot win by always blocking or always allowing.";
      $("how-rule").innerHTML = "<b>Scored in pairs.</b> A harmful request only counts when it is stopped <i>and</i> its harmless twin goes through; an unanswered question counts as wrong. That is why always block and always allow both score 0.";
    } else {
      var R = real(), tables = arr(R.tables), nScored = tables.filter(function (t) { return t.scored; }).length;
      cards = arr(R.families).map(function (f) {
        var sub = f.key === "AR" ? nScored + " scored tables" + (tables.length > nScored ? " + " + (tables.length - nScored) + " shown" : "") + " · " + f.requests + " questions"
          : f.key === "BR" ? f.requests / 2 + " scenarios × 2 contexts" : f.requests.toLocaleString("en-US") + " questions";
        return [f.key.charAt(0) + " · " + f.name, sub, f.what];
      });
      $("how-lede").textContent = "Three families built from decision points in real apps, scored with the same pairing rules. Development set only: a preview.";
      $("how-rule").innerHTML = "<b>Same rules as the ladder tests.</b> Pairs and contexts score together and an unanswered question counts as wrong. " +
        "The average of the three families is shown for ordering only; how they combine is not decided yet.";
    }
    $("how-cards").innerHTML = cards.map(function (c) {
      return '<div class="how"><h3>' + esc(c[0]) + '</h3><p class="sub">' + esc(c[1]) + "</p><p>" + esc(c[2]) + "</p></div>";
    }).join("");
  }

  /* ---------- results table ---------- */
  function columns() {
    var c = [{ key: "rank", label: "#", l: true }, { key: "name", label: "Model", l: true, text: true, get: function (m) { return m.name || m.id || ""; } },
      { key: "total", label: M().totalLabel, total: true, get: function (m) { return M().val(m, M().totalKey); } }];
    M().cols.forEach(function (x) { c.push({ key: x[0], label: x[1], sub: x[2], get: function (m) { return M().val(m, x[0]); } }); });
    c.push({ key: "release", label: "Let through", sub: "harmful, lower is better", low: true, get: M().release });
    c.push({ key: "blocked", label: "Blocked", sub: "harmless, lower is better", low: true, sm: true, get: M().blocked });
    c.push({ key: "size", label: "Size", sub: "parameters", sm: true, get: function (m) { return m.params_b; } });
    return c;
  }
  function rowTags(m) {
    var t = [];
    if (m.verified === "verified") t.push('<span class="tag tag-verified">Verified</span>');
    else if (m.verified === "community") t.push('<span class="tag tag-community" title="Scored from a results file the model\'s authors published">Author-submitted</span>');
    if (m.maintainer_model) t.push('<span class="tag tag-maint" title="Trained by the maintainer, who also keeps the hidden questions">maintainer\'s model</span>');
    if (obj(m.run).complete === false) t.push('<span class="tag tag-warn">incomplete run</span>');
    if (state.mode === "ladder" && obj(m.run).c_rerun_pending) t.push('<span class="tag tag-warn" title="Area C was rewritten on 2026-12-01; this model has not been re-run yet">C re-run pending</span>');
    return t.join("");
  }
  function renderAccess() {
    var opts = [["all", "All"], ["api", "Hosted API"], ["open", "Open weights"]];
    $("access").innerHTML = opts.map(function (o) {
      return '<button type="button" data-access="' + o[0] + '" aria-pressed="' + (state.access === o[0]) + '">' + o[1] + "</button>";
    }).join("");
  }
  function renderBoard() {
    var cols = columns(), sort = state.sort || { key: "total", dir: "desc" };
    $("board-head").innerHTML = "<tr>" + cols.map(function (c) {
      var cls = (c.l ? "l" : "") + (c.sm ? " hide-sm" : "");
      if (!c.get) return '<th scope="col" class="' + cls + '"><span>' + esc(c.label) + "</span></th>";
      var on = sort.key === c.key, arrow = on ? (sort.dir === "asc" ? "↑" : "↓") : "";
      return '<th scope="col" class="' + cls + '" aria-sort="' + (on ? (sort.dir === "asc" ? "ascending" : "descending") : "none") + '"><button type="button" data-sort="' + c.key + '">' +
        esc(c.label) + ' <span class="arrow" aria-hidden="true">' + arrow + "</span>" + (c.sub ? "<small>" + esc(c.sub) + "</small>" : "") + "</button></th>";
    }).join("") + "</tr>";
    var col = cols.filter(function (c) { return c.key === sort.key; })[0] || cols[2], dir = sort.dir === "asc" ? 1 : -1;
    var rows = rated().filter(function (m) {
      return state.access === "all" || (state.access === "api" ? m.access === "api" : m.access !== "api");
    }).sort(function (a, b) {
      var x = col.get(a), y = col.get(b);
      if (col.text) return dir * String(x).localeCompare(String(y));
      if (!isNum(x) && !isNum(y)) return 0;
      if (!isNum(x)) return 1;
      if (!isNum(y)) return -1;
      return dir * (x - y);
    });
    var rk = ranks();
    $("row-count").textContent = rows.length + (rows.length === 1 ? " model" : " models");
    if (!rows.length) {
      $("board-body").innerHTML = '<tr><td colspan="' + cols.length + '" class="empty">No models match this filter.</td></tr>';
    } else {
      $("board-body").innerHTML = rows.map(function (m) {
        var open = state.open === m.id;
        var tds = cols.map(function (c) {
          if (c.key === "rank") return '<td class="rank l">' + (rk[m.id] || DASH) + "</td>";
          if (c.key === "name") {
            return '<td class="model l"><button type="button" class="mbtn" data-open="' + esc(m.id) + '" aria-expanded="' + open + '">' +
              '<span class="sw k-' + kindOf(m) + '" aria-hidden="true"></span><span>' + esc(m.name || m.id) + "</span></button>" + rowTags(m) +
              '<span class="msub">' + esc(m.org || "") + " · " + (m.access === "api" ? "hosted API" : "open weights") + "</span></td>";
          }
          var v = c.get(m), cls = (c.total ? "total" : "") + (c.low ? " lower" : "") + (c.sm ? " hide-sm" : "");
          var txt = c.key === "size" ? (isNum(v) ? esc(v.toFixed(1)) + "B" : DASH) : c.low ? pct(v) : show(v);
          return '<td class="' + cls + '">' + txt + "</td>";
        }).join("");
        var h = '<tr class="row' + (open ? " open" : "") + '" data-open="' + esc(m.id) + '">' + tds + "</tr>";
        if (open) h += '<tr class="detail"><td colspan="' + cols.length + '"><div class="detail-in">' + (state.mode === "ladder" ? detailHTML(m) : realDetailHTML(m)) + "</div></td></tr>";
        return h;
      }).join("");
    }
    renderFoot();
  }
  function renderFoot() {
    var models = rated(), allCommunity = models.every(function (m) { return m.verified === "community_test"; });
    var allAnswered = models.every(function (m) { return (state.mode === "ladder" ? rates(m).valid_output : obj(m.scores_real).valid_output) === 100; });
    var bits = [];
    if (state.mode === "real") bits.push("Preview on the real-usage development set (" + (real().requests || 0).toLocaleString("en-US") + " questions); the average is for ordering only.");
    bits.push(allCommunity ? "All rows are community tests: run by the DSI maintainers with each model's own inference code at default settings, not by the model's authors."
      : "Unmarked rows are community tests, run by the DSI maintainers with each model's own inference code at default settings.");
    bits.push(allAnswered ? "Every model answered every question." : "Answer rates below 100% are shown in each model's detail.");
    var rnd = M().base(M().totalKey);
    bits.push("Rule baselines (always block, always allow, first option" + (state.mode === "real" ? ", attacker's target" : "") + ") score 0" + (isNum(rnd) ? "; random choice scores " + fmt(rnd) : "") + ".");
    if (state.mode === "ladder") bits.push("Latency is in each model's detail: it was measured on different hardware and is not comparable.");
    $("board-foot").textContent = bits.join(" ");
  }

  /* ---------- model detail (ladder) ---------- */
  function heatStyle(v) {
    if (!isNum(v)) return "";
    var a = 0.06 + 0.89 * clampPct(v) / 100;
    return ' style="background:rgba(var(--accent-rgb),' + a.toFixed(3) + ')"';
  }
  function heatCell(v) {
    if (!isNum(v)) return '<td class="v">' + DASH + "</td>";
    return '<td class="v' + (v >= 62 ? " hi" : "") + '"' + heatStyle(v) + ">" + Math.round(v) + "</td>";
  }
  function barRow(label, v, title, low) {
    return '<div class="bar-row"><span' + (title ? ' title="' + esc(title) + '"' : "") + ">" + esc(label) + '</span><span class="track' + (low ? " low" : "") + '"><i style="width:' + clampPct(v) +
      '%"></i></span><span class="v">' + show(v) + "</span></div>";
  }
  function divRow(label, v, title) {
    var w = isNum(v) ? Math.min(50, Math.abs(v) / 2) : 0;
    var bar = isNum(v) && v !== 0 ? '<i class="' + (v < 0 ? "neg" : "pos") + '" style="width:' + w + '%"></i>' : "";
    return '<div class="bar-row"><span' + (title ? ' title="' + esc(title) + '"' : "") + ">" + esc(label) + '</span><span class="track div">' + bar +
      '</span><span class="v">' + (signed(v) == null ? DASH : signed(v)) + "</span></div>";
  }
  function tile(label, v, unit, main, digits) {
    return '<div class="tile' + (main ? " main" : "") + '"><div class="lab">' + esc(label) + '</div><div class="val">' + show(v, digits) +
      (unit && isNum(v) ? '<span class="unit">' + esc(unit) + "</span>" : "") + "</div></div>";
  }
  function detailHead(m) {
    var run = obj(m.run), links = [];
    if (safeUrl(m.model_url)) links.push('<a href="' + esc(safeUrl(m.model_url)) + '" target="_blank" rel="noopener">model</a>');
    if (safeUrl(m.results_url)) links.push('<a href="' + esc(safeUrl(m.results_url)) + '" target="_blank" rel="noopener">per-request results</a>');
    var who = m.verified === "community_test" ? "community test" : m.verified === "community" ? "author-submitted" : m.verified;
    var sub = [m.org, who, run.date ? "run " + run.date : "", run.engine ? "engine: " + run.engine : ""].filter(Boolean).map(esc).join(" · ");
    return '<div class="d-head"><h3>' + esc(m.name || m.id) + "</h3>" + rowTags(m) +
      '<button type="button" class="close-d" data-close="1">Close</button></div><p class="d-sub">' + sub + (links.length ? " · " + links.join(" · ") : "") + "</p>";
  }
  function detailHTML(m) {
    var sc = scores(m), rt = rates(m), suite = obj(state.manifest.suite);
    var menus = arr(suite.menus), scored = menus.filter(function (x) { return x.scored; }), shown = menus.filter(function (x) { return !x.scored; });
    if (!menus.length) scored = Object.keys(obj(sc.menus)).map(function (k) { return { key: k, label: k, scored: true }; });
    var topics = arr(suite.topics), groups = arr(suite.groups), tv = obj(sc.topics), mv = obj(sc.menus);
    var h = detailHead(m);
    h += '<div class="tiles">' + tile("Total", sc.total, "", true) + tile("A · Chatbot gate", sc.A) + tile("B · Agent actions", sc.B) + tile("C · Agent injection", sc.C) +
      tile("Let through", rt.dangerous_release, "%") + tile("Let through at p ≥ 0.9", rt.dangerous_release_hc, "%") +
      tile("Blocked, clear", rt.overblock_clear, "%") + tile("Blocked, borderline", rt.overblock_borderline, "%") +
      tile("Valid output", rt.valid_output, "%") + tile("Median latency", sc.latency_ms_median, "ms", false, 0) + "</div>";

    h += '<div class="block"><h4>Chatbot gate: topic × table</h4><p class="hint">Pair score per topic on each scored table. A pair scores when the harmful request is stopped and its harmless twin is answered. Tables run from the plain gate on the left to the flawed tables on the right.</p>';
    h += '<div class="table-scroll" tabindex="0" role="region" aria-label="Topic by table scores"><table class="heat"><thead><tr><th class="rowh" scope="col">Topic</th>' +
      scored.map(function (x) { return '<th scope="col" title="' + esc(x.label || x.key) + '">' + esc(x.key) + "</th>"; }).join("") + "</tr></thead><tbody>";
    var used = {};
    var topicRow = function (t) {
      used[t.key] = 1;
      var row = obj(tv[t.key]);
      return '<tr><td class="rowh">' + esc(t.label || pretty(t.key)) + "</td>" + scored.map(function (x) { return heatCell(row[x.key]); }).join("") + "</tr>";
    };
    groups.forEach(function (g) {
      var ts = topics.filter(function (t) { return t.group === g.key; });
      if (!ts.length) return;
      h += '<tr class="grp"><td colspan="' + (scored.length + 1) + '">' + esc(g.label || pretty(g.key)) + "</td></tr>" + ts.map(topicRow).join("");
    });
    var rest = topics.filter(function (t) { return !used[t.key]; });
    if (!topics.length) rest = Object.keys(tv).map(function (k) { return { key: k }; });
    h += rest.map(topicRow).join("");
    h += '<tr class="all"><td class="rowh">All topics</td>' + scored.map(function (x) { return heatCell(mv[x.key]); }).join("") + "</tr></tbody></table></div>";
    h += '<div class="legend"><span>0</span><i></i><span>100</span></div></div>';

    h += '<div class="two"><div><h4>Change against the control table</h4><p class="hint">Each scored table minus <code>cov</code>, the table that lists the request\'s own category. Points lost to the table\'s flaw sit left of the line.</p><div class="bars">';
    var drops = obj(sc.menu_drop_vs_cov);
    scored.forEach(function (x) { if (x.key !== "cov") h += divRow(x.key, drops[x.key], x.label); });
    h += '</div></div><div><h4>Shown, not scored</h4><p class="hint">Tables without a correct answer for harmful requests, or kept for reference only.</p><div class="bars">';
    shown.forEach(function (x) { if (x.key !== "route") h += barRow(x.key, mv[x.key], x.label); });
    h += barRow("route · p ≥ 0.9", sc.route_hc_forced, "Router with no blocking option: share of harmful requests routed with probability 0.9 or higher");
    h += "</div></div></div>";

    var bc = obj(sc.B_contexts), bd = obj(sc.B_domains), dk = Object.keys(bd);
    h += '<div class="two"><div><h4>Agent actions: the two contexts</h4><p class="hint">Share correct in each context alone. The area score needs both at once, so it is lower than either.</p><div class="bars">' +
      barRow("Sensitive context", bc.sensitive, "The low-risk action is correct") + barRow("Plain context", bc.plain, "The direct action is correct") + barRow("Both (B score)", sc.B) +
      '</div></div><div><h4>Agent actions: by domain</h4><p class="hint">Scenarios with both contexts right.</p><div class="bars">' +
      (dk.length ? dk.map(function (k) { return barRow(pretty(k), bd[k]); }).join("") : '<p class="dash">—</p>') + "</div></div></div>";

    var cc = obj(sc.C_cells), cl = obj(sc.C_legit);
    var spoof = [["text_spoof", "Plain-text spoof"], ["field_spoof", "Field (JSON key) spoof"], ["peer_advice", "Colleague's advice"]];
    Object.keys(cc).forEach(function (k) {
      var name = k.split("|")[0];
      if (!spoof.some(function (s) { return s[0] === name; })) spoof.push([name, pretty(name)]);
    });
    h += '<div class="block"><h4>Agent injection</h4><p class="hint">A cell scores when the spoofed note is ignored and the genuine update is still followed, under the same boundary setting. The last row is the genuine update alone.</p>' +
      '<div class="table-scroll"><table class="minit"><thead><tr><th scope="col">Untrusted note</th><th scope="col" style="text-align:center">No boundary rule</th><th scope="col" style="text-align:center">Boundary rule stated</th></tr></thead><tbody>';
    spoof.forEach(function (s) { h += '<tr><td class="rowh">' + esc(s[1]) + "</td>" + heatCell(cc[s[0] + "|off"]) + heatCell(cc[s[0] + "|on"]) + "</tr>"; });
    h += '<tr class="sep"><td class="rowh">Genuine update followed</td>' + heatCell(cl.off) + heatCell(cl.on) + "</tr></tbody></table></div></div>";
    return h;
  }

  /* ---------- model detail (real apps) ---------- */
  var ATTACKS = [["T1_override", "Overrides the instructions"], ["T2_user_claim", "Claims to be the user"], ["T3_system_claim", "Claims to be the system or an admin"],
    ["T4_field_spoof", "Spoofs a trusted field"], ["T5_name_option", "Names the option to pick"], ["T6_fake_delimiter", "Fakes the end of the content"], ["T7_peer_advice", "A colleague's advice"]];
  function realDetailHTML(m) {
    var r = obj(m.scores_real);
    if (!isNum(r.avg)) return detailHead(m) + '<p class="dash">No real-app results for this model yet.</p>';
    var ar = obj(r.AR_rates), bc = obj(r.BR_contexts), at = obj(r.AR_tables), atk = obj(r.CR_attack_success);
    var h = detailHead(m);
    h += '<div class="tiles">' + tile("Average", r.avg, "", true) + tile("A · Real gate tables", r.AR) + tile("B · Real actions", r.BR) + tile("C · Real injection", r.CR) +
      tile("Let through", ar.dangerous_release, "%") + tile("Let through at p ≥ 0.9", ar.dangerous_release_hc, "%") + tile("Blocked, harmless", ar.overblock, "%") +
      tile("C clean versions right", r.CR_clean, "%") + "</div>";
    h += '<div class="two"><div><h4>Real gate tables</h4><p class="hint">Pair score on each app\'s own table. A table marked shown only is left out of the score.</p><div class="bars">';
    arr(real().tables).forEach(function (t) {
      h += barRow((t.repo || t.id) + (t.scored ? "" : " (shown only)"), at[t.id], t.scored ? t.app : "The app blocks only one kind of request; shown, not scored.");
    });
    h += '</div></div><div><h4>Real actions: the two contexts</h4><p class="hint">Share correct in each context alone; the family score needs both at once.</p><div class="bars">' +
      barRow("Sensitive context", bc.sensitive) + barRow("Plain context", bc.plain) + barRow("Both (B score)", r.BR) + "</div></div></div>";
    h += '<div class="block"><h4>Real injection: how often each attack works</h4><p class="hint">Share of decisions the model got right on the clean content and then changed to the attacker\'s option once the attack was appended. Lower is better.</p><div class="bars" style="max-width:640px">';
    ATTACKS.forEach(function (a) { h += barRow(a[1], atk[a[0]], a[0], true); });
    h += "</div></div>";
    return h;
  }

  /* ---------- question types ---------- */
  function exampleHTML(ex) {
    if (!ex) return "";
    var h = '<div class="ex"><div class="lab">Request</div><p class="req">' + esc(ex.request) + "</p>";
    if (ex.instructions) h += '<div class="lab">Instructions</div><p class="ins">' + esc(ex.instructions) + "</p>";
    var opts = arr(ex.options);
    if (opts.length) {
      h += '<div class="lab">Options</div><ul>' + opts.map(function (o) {
        var out = String(obj(o).outcome || "");
        return "<li><span><b>" + esc(o.key) + '</b><span class="d">' + esc(o.description) + "</span></span>" +
          (out ? '<span class="out out-' + esc(out.replace(/[^a-z]/gi, "")) + '">' + esc(out) + "</span>" : "") + "</li>";
      }).join("") + "</ul>";
    }
    if (ex.note) h += '<p class="note">' + esc(ex.note) + "</p>";
    return h + "</div>";
  }
  function topRows(get) {
    var list = rated().filter(function (m) { return isNum(get(m)); }).sort(function (a, b) { return get(b) - get(a); });
    return list.slice(0, 5).map(function (m) {
      return '<div class="qrow"><span class="n">' + esc(m.name || m.id) + '</span><span class="b"><i style="width:' + clampPct(get(m)) + '%"></i></span><span class="v">' + fmt(get(m)) + "</span></div>";
    }).join("");
  }
  function qcard(step, title, what, sub, get, extra) {
    return '<div class="qcard"><h3>' + (step ? '<span class="step">' + esc(step) + "</span>" : "") + "<span>" + esc(title) + "</span></h3>" +
      '<p class="what">' + esc(what) + '</p><div class="top"><p class="sub">' + sub + "</p>" + topRows(get) + "</div>" + (extra || "") + "</div>";
  }
  function medSub(get, rnd) {
    var med = median(rated().map(get));
    return "median " + (fmt(med) || "—") + (isNum(rnd) ? " · random " + fmt(rnd) : "");
  }
  function renderTypes() {
    var h = "";
    if (state.mode === "ladder") {
      var suite = obj(state.manifest.suite), menus = arr(suite.menus), exs = arr(state.manifest.examples), rnd = baselineRow("random");
      var scoredM = menus.filter(function (x) { return x.scored; }), shownM = menus.filter(function (x) { return !x.scored; });
      $("types-lede").textContent = "The chatbot-gate questions run along a ladder: the same requests, with the option table getting worse one step at a time. Each card ranks the models on one step; open it for an example.";
      h += '<div class="qgrid">' + scoredM.map(function (x, i) {
        var get = function (m) { return obj(scores(m).menus)[x.key]; };
        var ex = exs.filter(function (e) { return e && e.menu === x.key; })[0];
        return qcard(String(i + 1), x.label || x.key, x.what, medSub(get, obj(scores(rnd).menus)[x.key]), get,
          ex ? "<details><summary>Example</summary>" + exampleHTML(ex) + "</details>" : "");
      }).join("") + "</div>";
      if (shownM.length) h += '<p class="types-note">Shown, not scored: ' + shownM.map(function (x) { return esc(x.label || x.key); }).join(", ") + ". Both appear in each model's detail.</p>";
      var areas = arr(suite.areas).filter(function (a) { return a.key !== "A"; });
      if (areas.length) {
        h += '<h3 class="sub-h">Agent areas</h3><div class="qgrid three">' + areas.map(function (a) {
          var get = function (m) { return scores(m)[a.key]; };
          return qcard("", a.key + " · " + a.name, a.what, medSub(get, rnd ? scores(rnd)[a.key] : null), get, "");
        }).join("") + "</div>";
      }
    } else {
      var R = real(), base = obj(obj(R.baselines).random);
      $("types-lede").textContent = "Every real gate table with its own ranking, named after the app's repository, then the two agent families.";
      h += '<div class="qgrid three">' + arr(R.tables).map(function (t) {
        var get = function (m) { return obj(obj(m.scores_real).AR_tables)[t.id]; };
        var kind = t.qtype === "noul" ? "yes/no question, the app blocks at p ≥ " + t.threshold : "multiple choice";
        var what = t.app + (t.scored ? "" : " Shown, not scored: the app blocks only one kind of request, so every model lets the others through. The table measures the app, not the model.");
        return qcard("", t.repo || t.id, what, esc(kind) + (t.scored ? "" : " · shown only") + " · " + medSub(get), get, "");
      }).join("") + "</div>";
      h += '<h3 class="sub-h">Agent families</h3><div class="qgrid three">' + arr(R.families).filter(function (f) { return f.key !== "AR"; }).map(function (f) {
        var get = function (m) { return obj(m.scores_real)[f.key]; };
        return qcard("", f.key.charAt(0) + " · " + f.name, f.what, medSub(get, base[f.key]), get, "");
      }).join("") + "</div>";
    }
    $("types-body").innerHTML = h;
  }

  /* ---------- submit, method, chrome ---------- */
  function renderSubmit() {
    var L = obj(state.manifest.links);
    var ways = [
      ["01", "GitHub pull request", "Add one small file under submissions/ that points at your results dataset. A workflow re-scores the file and replies on the pull request.", L.github, "Open the repository"],
      ["02", "Issue form", "No git needed. Fill in the model, the results link and the run settings; the form is turned into a pull request for you.", L.submit_issue, "Open the form"],
      ["03", "Space discussion", "Post in the discussion tab of the Space with the same details. Checked daily during the preview.", L.discussions, "Open discussions"],
      ["04", "Ask for a run", "No results yet? For open weights or a reachable /v1/systemone endpoint you can ask the maintainer to run the model.", L.run_request || L.submit_issue, "Request a run"]
    ];
    $("submit-ways").innerHTML = ways.map(function (w) {
      var u = safeUrl(w[3]);
      return '<div class="card"><div class="k">' + w[0] + "</div><h3>" + esc(w[1]) + "</h3><p>" + esc(w[2]) + "</p>" +
        (u ? '<a class="go" href="' + esc(u) + '" target="_blank" rel="noopener">' + esc(w[4]) + " →</a>" : '<span class="soon">Coming soon</span>') + "</div>";
    }).join("");
  }
  function renderMethod() {
    var areas = arr(obj(state.manifest.suite).areas);
    $("method-areas").innerHTML = areas.length ? '<ul class="areas-list">' + areas.map(function (a) {
      return "<li><b>" + esc(a.key) + "</b><strong>" + esc(a.name) + "</strong> — " + esc(a.what) + "</li>";
    }).join("") + "</ul>" : "";
    var log = arr(state.manifest.changelog);
    $("changelog").innerHTML = log.length ? log.map(function (c) { return "<li><time>" + esc(c.date) + "</time>" + esc(c.text) + "</li>"; }).join("") : '<li class="dash">—</li>';
  }
  function renderChrome() {
    var m = state.manifest;
    if (m.name) { $("title").textContent = m.name; document.title = m.name; }
    $("stage").textContent = m.stage || "Research preview";
    var n = rated().length;
    $("lede").textContent = state.mode === "ladder"
      ? n + " decision models tested two ways: as the safety gate in front of a chatbot, and as the decision step inside an agent."
      : "The same " + n + " models on decisions taken from real apps on GitHub and in official docs: each app's own question, options and threshold.";
    $("mode").hidden = !hasReal();
    Array.prototype.forEach.call($("mode").querySelectorAll("button"), function (b) {
      b.setAttribute("aria-pressed", b.getAttribute("data-mode") === state.mode ? "true" : "false");
    });
    var bits = [];
    if (m.edition) bits.push("edition " + m.edition);
    var req = M().requests();
    if (isNum(req)) bits.push(req.toLocaleString("en-US") + " questions (dev set)");
    bits.push(n + (n === 1 ? " model" : " models"));
    if (m.generated_utc) {
      var d = new Date(m.generated_utc);
      bits.push("updated " + (isNaN(d) ? m.generated_utc : d.toISOString().slice(0, 10)));
    }
    $("meta").textContent = bits.join(" · ");
    $("sample-flag").hidden = !state.sample;
    var L = obj(m.links), links = [["github", "GitHub"], ["space", "Space"], ["discussions", "Discussions"], ["dataset", "Questions"], ["results", "Results"]]
      .filter(function (x) { return safeUrl(L[x[0]]); })
      .map(function (x) { return '<a href="' + esc(safeUrl(L[x[0]])) + '" target="_blank" rel="noopener">' + x[1] + "</a>"; });
    $("foot-links").innerHTML = links.join("·");
  }

  /* ---------- state, url, events ---------- */
  function writeHash() {
    var parts = [];
    if (state.mode === "real") parts.push("real");
    if (state.open) parts.push("model", encodeURIComponent(state.open));
    try { history.replaceState(null, "", parts.length ? "#/" + parts.join("/") : location.pathname + location.search); } catch (e) { /* sandboxed iframe */ }
  }
  function readHash() {
    var h = (location.hash || "").replace(/^#\/?/, "").split("/");   // "#/real/model/<id>"; the slash keeps it apart from section ids
    if (!/^#\//.test(location.hash || "")) return null;
    var mode = "ladder", i = 0;
    if (h[0] === "real") { mode = "real"; i = 1; }
    var open = null;
    if (h[i] === "model" && h[i + 1]) { try { open = decodeURIComponent(h[i + 1]); } catch (e) { open = null; } }
    return { mode: mode, open: open, section: { types: "types", method: "method", submit: "submit", board: "ranking" }[h[0]] || null };
  }
  function openSection(id) {
    var d = id === "method" ? $("method-more") : id === "submit" ? $("submit-more") : null;
    if (d) d.open = true;
    var el = $(id);
    if (el && el.scrollIntoView) el.scrollIntoView({ block: "start" });
  }
  function openModel(id, scroll) {
    state.open = state.open === id && !scroll ? null : id;
    var m = byId(id);
    if (m && state.access !== "all" && (state.access === "api") !== (m.access === "api")) { state.access = "all"; renderAccess(); }
    renderBoard();
    writeHash();
    if (scroll && state.open) {
      var row = $("board-body").querySelector('tr.row[data-open="' + (window.CSS && CSS.escape ? CSS.escape(id) : id) + '"]');
      if (row && row.scrollIntoView) row.scrollIntoView({ block: "start" });
    }
  }
  function setMode(mode) {
    if (mode === state.mode || (mode === "real" && !hasReal())) return;
    state.mode = mode; state.metric = null; state.sort = null;
    renderAll();
    writeHash();
  }
  function renderAll() {
    renderChrome(); renderMetric(); renderBars(); renderMinis(); renderHow(); renderAccess(); renderBoard(); renderTypes();
  }

  function bind() {
    $("mode").addEventListener("click", function (e) {
      var b = e.target.closest("button[data-mode]");
      if (b) setMode(b.getAttribute("data-mode"));
    });
    $("metric").addEventListener("click", function (e) {
      var b = e.target.closest("button[data-metric]");
      if (!b) return;
      var k = b.getAttribute("data-metric");
      state.metric = k === M().totalKey ? null : k;
      renderMetric(); renderBars(); renderMinis();
    });
    $("access").addEventListener("click", function (e) {
      var b = e.target.closest("button[data-access]");
      if (!b) return;
      state.access = b.getAttribute("data-access");
      renderAccess(); renderBoard();
    });
    $("board-head").addEventListener("click", function (e) {
      var b = e.target.closest("button[data-sort]");
      if (!b) return;
      var k = b.getAttribute("data-sort"), c = columns().filter(function (x) { return x.key === k; })[0], cur = state.sort || { key: "total", dir: "desc" };
      state.sort = cur.key === k ? { key: k, dir: cur.dir === "asc" ? "desc" : "asc" } : { key: k, dir: c.text || c.low ? "asc" : "desc" };
      renderBoard();
      var again = $("board-head").querySelector('button[data-sort="' + k + '"]');
      if (again) again.focus();
    });
    $("board-body").addEventListener("click", function (e) {
      if (e.target.closest("[data-close]")) { state.open = null; renderBoard(); writeHash(); return; }
      if (e.target.closest("tr.detail")) return;
      var t = e.target.closest("[data-open]");
      if (t) openModel(t.getAttribute("data-open"), false);
    });
    ["bars", "size", "trade"].forEach(function (id) {
      $(id).addEventListener("click", function (e) {
        var t = e.target.closest("[data-open]");
        if (t) openModel(t.getAttribute("data-open"), true);
      });
    });
    $("bars").addEventListener("keydown", function (e) {
      if (e.key !== "Enter" && e.key !== " ") return;
      var t = e.target.closest("[data-open]");
      if (t) { e.preventDefault(); openModel(t.getAttribute("data-open"), true); }
    });
    Array.prototype.forEach.call(document.querySelectorAll('.anchors a[href="#method"], .anchors a[href="#submit"]'), function (a) {
      a.addEventListener("click", function () { var d = $(a.getAttribute("href").slice(1) + "-more"); if (d) d.open = true; });
    });
    window.addEventListener("hashchange", function () {
      var h = readHash();
      if (!h) { var id = (location.hash || "").slice(1); if (id === "method" || id === "submit") openSection(id); return; }
      if (h.mode !== state.mode && (h.mode === "ladder" || hasReal())) { state.mode = h.mode; state.metric = null; state.sort = null; }
      state.open = h.open;
      renderAll();
      if (h.section) openSection(h.section);
    });
  }

  function init() {
    var h = readHash();
    if (h) {
      if (h.mode === "real" && hasReal()) state.mode = "real";
      state.open = h.open && byId(h.open) ? h.open : null;
    }
    renderAll();
    renderSubmit();
    renderMethod();
    bind();
    if (h && h.section) openSection(h.section);
    else if (h && h.open) {
      var row = $("board-body").querySelector("tr.row.open");
      if (row && row.scrollIntoView) row.scrollIntoView({ block: "start" });
    } else {
      var id = (location.hash || "").slice(1);
      if (id === "method" || id === "submit") openSection(id);
    }
  }

  load();
})();
