"""Self-contained HTML viewer for an OKF bundle graph.

Cytoscape and marked load from a CDN. When that fails (offline, locked-down
network, CSP) the page degrades to a readable static outline of every concept
and its typed edges instead of rendering blank.
"""

from __future__ import annotations

import json
from typing import Any

_CSS = """
:root {
  --bg: #f8fafc; --panel: #ffffff; --ink: #0f172a; --muted: #64748b;
  --line: #e2e8f0; --accent: #2563eb; --chip: #f1f5f9;
}
:root:not([data-theme="light"]) { }
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: #0b1120; --panel: #111827; --ink: #e5e7eb; --muted: #94a3b8;
    --line: #1f2937; --accent: #60a5fa; --chip: #1f2937;
  }
}
:root[data-theme="dark"] {
  --bg: #0b1120; --panel: #111827; --ink: #e5e7eb; --muted: #94a3b8;
  --line: #1f2937; --accent: #60a5fa; --chip: #1f2937;
}
* { box-sizing: border-box; }
body {
  margin: 0; background: var(--bg); color: var(--ink);
  font: 14px/1.55 ui-sans-serif, -apple-system, "Segoe UI", Roboto, sans-serif;
  height: 100vh; display: flex; flex-direction: column;
}
header {
  display: flex; flex-wrap: wrap; gap: 10px; align-items: center;
  padding: 10px 14px; border-bottom: 1px solid var(--line); background: var(--panel);
}
header .title { display: flex; align-items: baseline; gap: 8px; margin-right: auto; }
header .title strong { font-size: 15px; }
.muted { color: var(--muted); font-size: 12px; }
input, select, button {
  font: inherit; font-size: 13px; padding: 5px 8px; border-radius: 6px;
  border: 1px solid var(--line); background: var(--panel); color: var(--ink);
}
button { cursor: pointer; }
button:hover { border-color: var(--accent); }
#search { min-width: 190px; }
main { flex: 1; display: grid; grid-template-columns: 1.35fr 1fr; min-height: 0; }
@media (max-width: 900px) { main { grid-template-columns: 1fr; } }
#graph { min-height: 0; border-right: 1px solid var(--line); position: relative; }
#legend {
  position: absolute; left: 10px; bottom: 10px; z-index: 5;
  background: var(--panel); border: 1px solid var(--line); border-radius: 8px;
  padding: 8px 10px; font-size: 11px; max-width: 260px;
}
#legend h4 { margin: 0 0 5px; font-size: 11px; text-transform: uppercase;
  letter-spacing: .06em; color: var(--muted); }
#legend label { display: flex; align-items: center; gap: 6px; cursor: pointer;
  padding: 1px 0; }
#legend .swatch { width: 20px; height: 0; border-top-width: 2px; flex: none; }
#detail { overflow-y: auto; padding: 16px 18px; background: var(--panel); }
.detail-header h1 { font-size: 19px; margin: 6px 0 2px; }
.type-chip { display: inline-block; padding: 2px 9px; border-radius: 999px;
  color: #fff; font-size: 11px; font-weight: 600; }
.badges { display: flex; flex-wrap: wrap; gap: 6px; margin: 10px 0; }
.badge { padding: 2px 8px; border-radius: 999px; font-size: 11px;
  border: 1px solid var(--line); background: var(--chip); }
.badge.trust-human-reviewed { background: #dcfce7; border-color: #86efac; color: #14532d; }
.badge.trust-machine-confirmed { background: #dbeafe; border-color: #93c5fd; color: #1e3a8a; }
.badge.trust-unverified { background: #fef3c7; border-color: #fcd34d; color: #713f12; }
.badge.stale { background: #fee2e2; border-color: #fca5a5; color: #7f1d1d; }
.badge.status-deprecated { background: #f3e8ff; border-color: #d8b4fe; color: #581c87; }
dl.frontmatter { display: grid; grid-template-columns: 92px 1fr; gap: 4px 12px;
  margin: 12px 0; font-size: 13px; }
dl.frontmatter dt { color: var(--muted); }
dl.frontmatter dd { margin: 0; overflow-wrap: anywhere; }
.tag { display: inline-block; background: var(--chip); border-radius: 4px;
  padding: 1px 6px; margin: 0 4px 4px 0; font-size: 11px; }
a { color: var(--accent); }
a.internal { cursor: pointer; text-decoration: underline dotted; }
#body { border-top: 1px solid var(--line); margin-top: 12px; padding-top: 12px; }
#body table { border-collapse: collapse; width: 100%; font-size: 13px; }
#body th, #body td { border: 1px solid var(--line); padding: 4px 7px; text-align: left; }
#body pre { background: var(--chip); padding: 10px; border-radius: 6px;
  overflow-x: auto; font-size: 12px; }
#body .mermaid { background: var(--chip); padding: 12px; border-radius: 6px;
  overflow-x: auto; margin: 10px 0; }
#body .mermaid svg { max-width: 100%; height: auto; }
#body code { background: var(--chip); padding: 1px 4px; border-radius: 3px; font-size: 12px; }
#body pre code { background: none; padding: 0; }
#body h1 { font-size: 16px; } #body h2 { font-size: 14px; }
.rel-group { margin-top: 10px; }
.rel-group h3 { font-size: 11px; text-transform: uppercase; letter-spacing: .06em;
  color: var(--muted); margin: 0 0 4px; }
.rel-group ul { margin: 0; padding-left: 18px; }
sup.fnref { color: var(--accent); font-weight: 600; cursor: help;
  padding: 0 1px; font-size: 10px; }
#fallback { padding: 18px; overflow-y: auto; }
#fallback li { margin-bottom: 4px; }
.warn { background: #fef3c7; border: 1px solid #fcd34d; color: #713f12;
  padding: 8px 10px; border-radius: 6px; font-size: 12px; margin-bottom: 12px; }
"""

_JS = r"""
(function () {
  var G = window.OKF_GRAPH, BODIES = window.OKF_BODIES;
  var KINDS = G.edge_kinds;
  document.title = G.bundle + " — OKF graph";
  document.getElementById("bundle-name").textContent = G.bundle;
  var s = G.stats;
  document.getElementById("stats").textContent =
    s.concepts + " concepts · " + s.edges + " edges · " +
    s.orphans + " orphans · " + s.stale + " stale";

  var byId = {};
  G.nodes.forEach(function (n) { byId[n.id] = n; });

  var inEdges = {}, outEdges = {};
  G.edges.forEach(function (e) {
    (outEdges[e.source] = outEdges[e.source] || []).push(e);
    (inEdges[e.target] = inEdges[e.target] || []).push(e);
  });

  var typeSel = document.getElementById("filter-type");
  G.types.forEach(function (t) {
    var o = document.createElement("option");
    o.value = t; o.textContent = t; typeSel.appendChild(o);
  });

  var legend = document.getElementById("legend-kinds");
  var kindOn = {};
  Object.keys(KINDS).forEach(function (k) {
    kindOn[k] = true;
    var lab = document.createElement("label");
    var cb = document.createElement("input");
    cb.type = "checkbox"; cb.checked = true;
    cb.addEventListener("change", function () { kindOn[k] = cb.checked; applyFilters(); });
    var sw = document.createElement("span");
    sw.className = "swatch";
    sw.style.borderTopStyle = KINDS[k].style;
    sw.style.borderTopColor = KINDS[k].color;
    var txt = document.createElement("span");
    var n = s.edges_by_kind[k] || 0;
    txt.textContent = KINDS[k].label + " (" + n + ")";
    lab.appendChild(cb); lab.appendChild(sw); lab.appendChild(txt);
    legend.appendChild(lab);
  });

  if (typeof cytoscape === "undefined") { renderFallback(); return; }

  var cy = cytoscape({
    container: document.getElementById("graph"),
    elements: G.nodes.map(function (n) {
      return { data: Object.assign({}, n, { parentDir: n.dir }) };
    }).concat(G.edges.map(function (e, i) {
      return { data: {
        id: "e" + i, source: e.source, target: e.target, kind: e.kind,
        lineColor: KINDS[e.kind].color, lineStyle: KINDS[e.kind].style
      } };
    })),
    style: [
      { selector: "node", style: {
          "background-color": "data(color)", "label": "data(label)",
          "font-size": 9, "color": "#64748b", "text-valign": "bottom",
          "text-margin-y": 3, "text-wrap": "wrap", "text-max-width": 96,
          "width": "data(size)", "height": "data(size)",
          "border-width": 1, "border-color": "#94a3b8" } },
      { selector: "node[?stale]", style: {
          "border-width": 3, "border-color": "#dc2626", "border-style": "dashed" } },
      { selector: 'node[status = "deprecated"]', style: { "opacity": 0.45 } },
      { selector: 'node[trust_tier = "human-reviewed"]', style: {
          "border-width": 3, "border-color": "#16a34a" } },
      { selector: ".orphan", style: {
          "border-width": 3, "border-color": "#f43f5e", "border-style": "double" } },
      { selector: "node:selected", style: {
          "border-width": 4, "border-color": "#f59e0b" } },
      { selector: "edge", style: {
          "width": 1.4, "line-color": "data(lineColor)",
          "line-style": "data(lineStyle)",
          "target-arrow-color": "data(lineColor)",
          "target-arrow-shape": "triangle", "curve-style": "bezier",
          "arrow-scale": 0.8 } },
      { selector: "edge:selected", style: { "width": 3 } },
      { selector: ".dim", style: { "opacity": 0.08 } },
      { selector: ".hidden", style: { "display": "none" } }
    ],
    // `preset` is a no-op: the real layout is run below so we can fit the
    // viewport only once it has finished placing nodes. Cytoscape schedules
    // its constructor layout asynchronously, so fitting straight after
    // construction measures pre-layout positions and lands on a wrong zoom.
    layout: { name: "preset" },
    // Without a ceiling, fitting a handful of nodes zooms until the labels
    // are larger than the nodes they name.
    maxZoom: 1.5,
    minZoom: 0.1
  });

  runLayout("cose");

  function runLayout(name) {
    var lay = cy.layout({ name: name, animate: false, padding: 40,
                          nodeRepulsion: 12000, componentSpacing: 140, gravity: 0.15 });
    lay.one("layoutstop", function () { cy.fit(null, 60); });
    lay.run();
  }

  G.orphans.forEach(function (id) { cy.getElementById(id).addClass("orphan"); });

  cy.on("tap", "node", function (e) { show(e.target.id()); });
  cy.on("tap", function (e) { if (e.target === cy) clear(); });

  document.getElementById("layout").addEventListener("change", function (e) {
    runLayout(e.target.value);
  });
  document.getElementById("reset").addEventListener("click", function () {
    cy.fit(null, 40); clear();
  });
  document.getElementById("search").addEventListener("input", applyFilters);
  document.getElementById("filter-type").addEventListener("change", applyFilters);
  document.getElementById("filter-trust").addEventListener("change", applyFilters);
  document.getElementById("only-orphans").addEventListener("change", applyFilters);

  function applyFilters() {
    var q = document.getElementById("search").value.trim().toLowerCase();
    var t = document.getElementById("filter-type").value;
    var tr = document.getElementById("filter-trust").value;
    var orphansOnly = document.getElementById("only-orphans").checked;

    cy.nodes().forEach(function (n) {
      var d = n.data();
      var hay = (d.label + " " + d.id + " " + d.description + " " +
                 (d.tags || []).join(" ")).toLowerCase();
      var ok = (!q || hay.indexOf(q) >= 0) &&
               (!t || d.type === t) &&
               (!tr || d.trust_tier === tr) &&
               (!orphansOnly || n.hasClass("orphan"));
      n.toggleClass("dim", !ok);
    });
    cy.edges().forEach(function (e) {
      var hide = !kindOn[e.data("kind")];
      e.toggleClass("hidden", hide);
      e.toggleClass("dim", e.source().hasClass("dim") || e.target().hasClass("dim"));
    });
  }

  function clear() {
    cy.elements().unselect();
    document.getElementById("empty").hidden = false;
    document.getElementById("content").hidden = true;
  }

  function badge(text, cls) {
    var b = document.createElement("span");
    b.className = "badge " + cls; b.textContent = text; return b;
  }

  function actor(e) {
    if (!e || !e.by) return "—";
    return e.at ? e.by + " · " + e.at : String(e.by);
  }

  function show(id) {
    var d = byId[id];
    if (!d) return;
    cy.elements().unselect();
    var node = cy.getElementById(id);
    if (node) { node.select(); cy.animate({ center: { eles: node } }, { duration: 180 }); }

    document.getElementById("empty").hidden = true;
    document.getElementById("content").hidden = false;

    var chip = document.getElementById("d-type");
    chip.textContent = d.type; chip.style.background = d.color;
    document.getElementById("d-title").textContent = d.label;
    document.getElementById("d-id").textContent = d.id + ".md";
    document.getElementById("d-desc").textContent = d.description || "—";

    var badges = document.getElementById("d-badges");
    badges.innerHTML = "";
    badges.appendChild(badge(d.status, "status-" + d.status));
    badges.appendChild(badge(d.trust_tier.replace(/-/g, " "), "trust-" + d.trust_tier));
    if (d.stale_state === "malformed") badges.appendChild(badge("malformed stale_after: " + d.stale_after, "stale"));
    else if (d.stale) badges.appendChild(badge("stale" + (d.stale_after ? " since " + d.stale_after : ""), "stale"));
    else if (d.stale_after) badges.appendChild(badge("fresh until " + d.stale_after, ""));
    if (d.superseded_by) {
      var supBadge = badge("superseded by " + d.superseded_by, "status-deprecated");
      if (byId[d.superseded_by]) {
        supBadge.style.cursor = "pointer";
        supBadge.addEventListener("click", function () { show(d.superseded_by); });
      }
      badges.appendChild(supBadge);
    }

    var res = document.getElementById("d-resource");
    res.innerHTML = "";
    if (d.resource) {
      if (/^https?:\/\//.test(d.resource)) {
        var a = document.createElement("a");
        a.href = d.resource; a.textContent = d.resource;
        a.target = "_blank"; a.rel = "noopener"; res.appendChild(a);
      } else { res.textContent = d.resource; }
    } else { res.textContent = "—"; }

    var tags = document.getElementById("d-tags");
    tags.innerHTML = "";
    if (d.tags && d.tags.length) {
      d.tags.forEach(function (t) {
        var s = document.createElement("span"); s.className = "tag";
        s.textContent = t; tags.appendChild(s);
      });
    } else { tags.textContent = "—"; }

    document.getElementById("d-generated").textContent = actor(d.generated);
    var curKeys = {};
    (d.verified_current || []).forEach(function (e) { curKeys[actor(e)] = true; });
    document.getElementById("d-verified").textContent =
      (d.verified && d.verified.length)
        ? d.verified.map(function (e) {
            var s = actor(e);
            return (d.verified_current && !curKeys[s]) ? s + " (before last change)" : s;
          }).join("; ")
        : "—";

    var srcEl = document.getElementById("d-sources");
    srcEl.innerHTML = "";
    if (d.sources && d.sources.length) {
      var ul = document.createElement("ul");
      ul.style.margin = "0"; ul.style.paddingLeft = "18px";
      d.sources.forEach(function (s) {
        var li = document.createElement("li");
        var label = s.title || s.resource || s.id || "source";
        if (s.resource && /^https?:\/\//.test(s.resource)) {
          var a = document.createElement("a");
          a.href = s.resource; a.textContent = label;
          a.target = "_blank"; a.rel = "noopener"; li.appendChild(a);
        } else {
          li.textContent = label + (s.resource ? " — " + s.resource : "");
        }
        ul.appendChild(li);
      });
      srcEl.appendChild(ul);
    } else { srcEl.textContent = "—"; }

    var bodyEl = document.getElementById("body");
    var md = footnotes(BODIES[id] || "", d.sources || []);
    if (typeof marked !== "undefined") {
      bodyEl.innerHTML = marked.parse(md, { gfm: true });
      bodyEl.querySelectorAll("a[href]").forEach(function (a) {
        var href = a.getAttribute("href") || "";
        var tgt = resolveLink(href, id);
        if (tgt) {
          a.className = "internal";
          a.removeAttribute("href");
          a.addEventListener("click", function () { show(tgt); });
        } else if (/^https?:\/\//.test(href)) {
          a.target = "_blank"; a.rel = "noopener";
        }
      });
      if (typeof mermaid !== "undefined") {
        var mNodes = [];
        bodyEl.querySelectorAll("pre > code.language-mermaid").forEach(function (code) {
          var div = document.createElement("div");
          div.className = "mermaid";
          div.textContent = code.textContent || "";
          code.parentNode.replaceWith(div);
          mNodes.push(div);
        });
        if (mNodes.length) {
          try {
            var isDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
            mermaid.initialize({ startOnLoad: false, securityLevel: "strict", theme: isDark ? "dark" : "neutral" });
            mermaid.run({ nodes: mNodes });
          } catch (e) {}
        }
      }
    } else {
      bodyEl.textContent = md;
    }

    var rel = document.getElementById("d-rel");
    rel.innerHTML = "";
    renderRel(rel, "Outgoing", outEdges[id] || [], "target");
    renderRel(rel, "Incoming", inEdges[id] || [], "source");
  }

  // OKF §5.1 attributes a claim with a markdown footnote whose label is a
  // sources[].id. marked has no footnote support, so the raw `[^id]` markers
  // would render as literal text and the definitions would pile up as a
  // trailing paragraph. Resolve them against `sources` instead.
  function footnotes(md, sources) {
    var byId = {};
    sources.forEach(function (s) { if (s.id) byId[s.id] = s; });

    var defs = {};
    md = md.replace(/^\[\^([^\]]+)\]:[ \t]*(.*)$/gm, function (_, id, text) {
      defs[id] = text.trim();
      return "";
    });

    var used = [], seen = {};
    md = md.replace(/\[\^([^\]]+)\]/g, function (_, id) {
      if (!seen[id]) { seen[id] = used.push(id); }
      var s = byId[id] || {};
      var tip = (s.title || defs[id] || id) + (s.resource ? " — " + s.resource : "");
      return '<sup class="fnref" title="' + esc(tip) + '">' + seen[id] + "</sup>";
    });

    if (!used.length) return md.replace(/\n{3,}/g, "\n\n");

    var lines = ["", "---", "", "**Attribution**", ""];
    used.forEach(function (id, i) {
      var s = byId[id] || {};
      var label = s.title || defs[id] || id;
      var res = s.resource || "";
      var link = /^https?:\/\//.test(res) ? "[" + res + "](" + res + ")" :
                 (res ? "`" + res + "`" : "");
      var signals = [];
      if (s.author) signals.push(s.author);
      if (s.last_modified) signals.push("modified " + s.last_modified);
      if (s.usage_count) signals.push(s.usage_count + " uses");
      lines.push((i + 1) + ". " + label + (link ? " — " + link : "") +
                 (signals.length ? "  _(" + signals.join(", ") + ")_" : ""));
    });
    return md.replace(/\n{3,}/g, "\n\n") + "\n" + lines.join("\n") + "\n";
  }

  function esc(s) {
    return String(s).replace(/&/g, "&amp;").replace(/"/g, "&quot;")
                    .replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }

  function renderRel(root, heading, edges, side) {
    if (!edges.length) return;
    var byKind = {};
    edges.forEach(function (e) { (byKind[e.kind] = byKind[e.kind] || []).push(e[side]); });
    var g = document.createElement("div");
    g.className = "rel-group";
    var h = document.createElement("h3");
    h.textContent = heading; g.appendChild(h);
    Object.keys(byKind).forEach(function (k) {
      var ul = document.createElement("ul");
      byKind[k].forEach(function (other) {
        var li = document.createElement("li");
        var a = document.createElement("a");
        a.className = "internal";
        a.textContent = (byId[other] ? byId[other].label : other);
        a.addEventListener("click", function () { show(other); });
        li.appendChild(a);
        var m = document.createElement("span");
        m.className = "muted";
        m.textContent = "  " + KINDS[k].label;
        li.appendChild(m);
        ul.appendChild(li);
      });
      g.appendChild(ul);
    });
    root.appendChild(g);
  }

  function resolveLink(href, fromId) {
    if (!href || href.indexOf("://") >= 0 || href.charAt(0) === "#") return null;
    var t = href.split("#")[0];
    if (!/\.md$/.test(t)) return null;
    var parts;
    if (t.charAt(0) === "/") { parts = t.replace(/^\/+/, "").split("/"); }
    else { parts = fromId.split("/").slice(0, -1).concat(t.split("/")); }
    var out = [];
    parts.forEach(function (p) {
      if (p === "" || p === ".") return;
      if (p === "..") { out.pop(); return; }
      out.push(p);
    });
    var id = out.join("/").replace(/\.md$/, "");
    return byId[id] ? id : null;
  }

  function renderFallback() {
    document.getElementById("graph").innerHTML = "";
    var f = document.createElement("div");
    f.id = "fallback";
    f.innerHTML = '<div class="warn">Graph libraries could not load (offline or ' +
      'blocked CDN). Showing a static outline. The full data is in ' +
      '<code>graph.json</code> next to this file.</div>';
    var ul = document.createElement("ul");
    G.nodes.forEach(function (n) {
      var li = document.createElement("li");
      var outs = (outEdges[n.id] || []).map(function (e) {
        return KINDS[e.kind].label + " → " + e.target;
      }).join("; ");
      li.innerHTML = "<strong>" + n.label + "</strong> <span class='muted'>(" +
        n.type + " · " + n.id + " · " + n.trust_tier + ")</span>" +
        (n.description ? "<br>" + n.description : "") +
        (outs ? "<br><span class='muted'>" + outs + "</span>" : "");
      ul.appendChild(li);
    });
    f.appendChild(ul);
    document.getElementById("graph").appendChild(f);
  }

  var first = G.nodes.filter(function (n) { return n.type === "Codebase" || n.type === "Architecture"; })[0] || G.nodes[0];
  if (first) show(first.id);
})();
"""

_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__ — OKF graph</title>
<!--
  AGENT NOTE: this file is the HUMAN view of an OKF bundle. If you are a
  model or a script, read `graph.json` in this directory instead — same data,
  no presentation markup, with an `adjacency` index for traversal.
-->
<script src="https://cdn.jsdelivr.net/npm/cytoscape@3.28.1/dist/cytoscape.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/marked@12.0.0/marked.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js"></script>
<style>__CSS__</style>
</head>
<body>
<header>
  <div class="title">
    <strong id="bundle-name"></strong>
    <span class="muted" id="stats"></span>
  </div>
  <input id="search" type="search" placeholder="Search title / id / tag / description">
  <select id="filter-type"><option value="">All types</option></select>
  <select id="filter-trust">
    <option value="">All trust</option>
    <option value="human-reviewed">human-reviewed</option>
    <option value="machine-confirmed">machine-confirmed</option>
    <option value="unverified">unverified</option>
  </select>
  <select id="layout">
    <option value="cose">force</option>
    <option value="breadthfirst">breadth-first</option>
    <option value="concentric">concentric</option>
    <option value="circle">circle</option>
    <option value="grid">grid</option>
  </select>
  <label class="muted"><input type="checkbox" id="only-orphans"> orphans only</label>
  <button id="reset">Reset</button>
</header>
<main>
  <section id="graph">
    <div id="legend">
      <h4>Edge kinds</h4>
      <div id="legend-kinds"></div>
    </div>
  </section>
  <section id="detail">
    <div id="empty" class="muted">Select a concept.</div>
    <article id="content" hidden>
      <div class="detail-header">
        <span class="type-chip" id="d-type"></span>
        <h1 id="d-title"></h1>
        <div class="muted" id="d-id"></div>
      </div>
      <div class="badges" id="d-badges"></div>
      <dl class="frontmatter">
        <dt>Description</dt><dd id="d-desc"></dd>
        <dt>Resource</dt><dd id="d-resource"></dd>
        <dt>Tags</dt><dd id="d-tags"></dd>
        <dt>Generated</dt><dd id="d-generated"></dd>
        <dt>Verified</dt><dd id="d-verified"></dd>
        <dt>Sources</dt><dd id="d-sources"></dd>
      </dl>
      <div id="d-rel"></div>
      <div id="body"></div>
    </article>
  </section>
</main>
<script>
window.OKF_GRAPH = __GRAPH__;
window.OKF_BODIES = __BODIES__;
</script>
<script>__JS__</script>
</body>
</html>
"""


def render_html(graph: dict[str, Any], bodies: dict[str, str]) -> str:
    return (
        _TEMPLATE
        .replace("__TITLE__", str(graph.get("bundle", "OKF")))
        .replace("__CSS__", _CSS)
        .replace("__JS__", _JS)
        .replace("__GRAPH__", json.dumps(graph, default=str))
        .replace("__BODIES__", json.dumps(bodies, default=str))
    )
