/* Web Office Mode Mockup — Hybrid Pill (.gel / .matte) & Official H-Network Brand Marks */
(function () {
  var uid = 0;

  var CLI = {
    claude: { top: "#f5a587", mid: "#d97757", bot: "#9f4328", bounce: "#ffb89e", label: "Claude" },
    codex:  { top: "#c9b5ff", mid: "#9670ff", bot: "#5d39c7", bounce: "#d7c7ff", label: "Codex" },
    agy:    { top: "#8be0ff", mid: "#38bdf8", bot: "#0b74b8", bounce: "#b3ecff", label: "AGY" },
    grok:   { top: "#7bf0c4", mid: "#2ec990", bot: "#117a55", bounce: "#a8fae0", label: "Grok" }
  };

  var STATE = {
    idle:    { top: "#79f298", mid: "#30d158", bot: "#158034", bounce: "#a5ffbe", label: "Idle" },
    working: { top: "#7ac6ff", mid: "#0a84ff", bot: "#004db3", bounce: "#a8d8ff", label: "Working" },
    done:    { top: "#72f5bc", mid: "#22c55e", bot: "#0f7a38", bounce: "#b3ffd9", label: "Done" },
    stalled: { top: "#ffd073", mid: "#ff9f0a", bot: "#ad5d00", bounce: "#ffe2a6", label: "Stalled" },
    paused:  { top: "#ffd073", mid: "#ff9f0a", bot: "#ad5d00", bounce: "#ffe2a6", label: "Paused" },
    failed:  { top: "#ff8c85", mid: "#ff453a", bot: "#a61b14", bounce: "#ffb8b3", label: "Failed" },
    offline: { top: "#b0b4be", mid: "#7c808c", bot: "#4d505a", bounce: "#cfd2da", label: "Offline" }
  };

  var HNET_PILL_LOGO =
    '<svg class="hnet-pill-logo" viewBox="14 31 841 139" aria-label="H-Network">' +
      '<rect x="20" y="37" width="829" height="127" rx="63.5" ry="63.5" fill="none" stroke="currentColor" stroke-width="8"/>' +
      '<g fill="currentColor" fill-rule="evenodd">' +
        '<path d="M73 65 H84 V95 H135.5 V65 H146.5 V136.5 H135.5 V106.5 H84 V136.5 H73 Z"/>' +
        '<path d="M158 101.5 H198.5 V112.5 H158 Z"/>' +
        '<path d="M210 65 H223.5 L270.5 121.5 V65 H281.5 V136.5 H267.5 L220.5 80 V136.5 H210 Z"/>' +
        '<path d="M293 65 H359.5 V76 H304.5 V95 H348.5 V106.5 H304.5 V125.5 H359.5 V136.5 H293 Z"/>' +
        '<path d="M366 65 H438.5 V76 H408 V136.5 H396.5 V76 H366 Z"/>' +
        '<path d="M444 65 H455.5 L474 115.5 L493 65 H504.5 L523.5 115.5 L542.5 65 H554.5 L528.5 136.5 H519 L498.8 82.5 L478.5 136.5 H469 Z"/>' +
        '<path d="M573.5 65 H624 A10.5 10.5 0 0 1 634.5 75.5 V126 A10.5 10.5 0 0 1 624 136.5 H573.5 A10.5 10.5 0 0 1 563 126 V75.5 A10.5 10.5 0 0 1 573.5 65 Z M576 76 A2 2 0 0 0 574 78 V123.5 A2 2 0 0 0 576 125.5 H621.5 A2 2 0 0 0 623.5 123.5 V78 A2 2 0 0 0 621.5 76 Z"/>' +
        '<path d="M646 65 H707 A10.5 10.5 0 0 1 717.5 75.5 V100.5 A10.5 10.5 0 0 1 707 111 H697.5 L717.5 136.5 H704 L683.5 111 H657 V136.5 H646 Z M657 76 V100 H704.5 A2 2 0 0 0 706.5 98 V78 A2 2 0 0 0 704.5 76 Z"/>' +
        '<path d="M728 65 H739.5 V95 H759.5 L784 65 H797.5 L769.5 100.8 L797.5 136.5 H784 L759.5 106.5 H739.5 V136.5 H728 Z"/>' +
      '</g>' +
    '</svg>';

  var HNET_DOCK_GLYPH =
    '<svg class="dock-h-svg" viewBox="0 0 32 32" aria-label="H">' +
      '<rect width="32" height="32" rx="9" fill="#0a0e1a" stroke="var(--hnet-dock-border)" stroke-width="1.2"/>' +
      '<path d="M9.5 8.5v15M9.5 16h13M22.5 16v7.5" fill="none" stroke="#f8fafc" stroke-width="2.8" stroke-linecap="round"/>' +
    '</svg>';

  function face(state, hideFace) {
    if (hideFace) return "";
    var ink = "#13161e";
    var hi = '<circle cx="40.5" cy="30.2" r="1.3" fill="#fff" opacity="0.9"/><circle cx="76.5" cy="30.2" r="1.3" fill="#fff" opacity="0.9"/>';
    if (state === "done") {
      return '<path d="M36 33 Q42 26 48 33" fill="none" stroke="' + ink + '" stroke-width="3.2" stroke-linecap="round"/>' +
             '<path d="M72 33 Q78 26 84 33" fill="none" stroke="' + ink + '" stroke-width="3.2" stroke-linecap="round"/>' +
             '<path d="M52 40 Q60 48 68 40" fill="none" stroke="' + ink + '" stroke-width="2.8" stroke-linecap="round"/>';
    }
    if (state === "failed") {
      return '<path d="M37 28 L46 37 M46 28 L37 37" stroke="' + ink + '" stroke-width="2.9" stroke-linecap="round"/>' +
             '<path d="M74 28 L83 37 M83 28 L74 37" stroke="' + ink + '" stroke-width="2.9" stroke-linecap="round"/>' +
             '<path d="M53 45 Q60 39 67 45" fill="none" stroke="' + ink + '" stroke-width="2.6" stroke-linecap="round"/>';
    }
    if (state === "stalled" || state === "paused") {
      return '<line x1="36" y1="31" x2="47" y2="31" stroke="' + ink + '" stroke-width="3" stroke-linecap="round"/>' +
             '<line x1="73" y1="31" x2="84" y2="31" stroke="' + ink + '" stroke-width="3" stroke-linecap="round"/>' +
             '<circle cx="60" cy="42" r="2.6" fill="' + ink + '"/>';
    }
    if (state === "offline") {
      return '<line x1="37" y1="32" x2="46" y2="32" stroke="' + ink + '" stroke-width="2.6" stroke-linecap="round" opacity="0.65"/>' +
             '<line x1="74" y1="32" x2="83" y2="32" stroke="' + ink + '" stroke-width="2.6" stroke-linecap="round" opacity="0.65"/>';
    }
    return '<circle cx="42" cy="32" r="4" fill="' + ink + '"/><circle cx="78" cy="32" r="4" fill="' + ink + '"/>' + hi +
           '<path d="M53.5 40.5 Q60 46 66.5 40.5" fill="none" stroke="' + ink + '" stroke-width="2.6" stroke-linecap="round"/>';
  }

  function renderPill(opts) {
    var mode = opts.mode || "matte"; // "gel" (focal live) | "matte" (dense lists)
    var cli = CLI[opts.cli || "claude"] || CLI.claude;
    var st = STATE[opts.state || "idle"] || STATE.idle;
    var w = opts.w || 32;
    var h = Math.round(w * 0.58);
    var hideFace = opts.hideFace || w < 28;
    var id = "p" + (++uid);
    var isLight = document.documentElement.getAttribute("data-theme") === "light";
    var isTiny = w <= 26;
    var defs = "";
    var body = "";

    if (mode === "gel") {
      defs =
        '<linearGradient id="' + id + 'L" x1="0" y1="0" x2="0" y2="1">' +
          '<stop offset="0%" stop-color="' + cli.top + '"/><stop offset="48%" stop-color="' + cli.mid + '"/><stop offset="100%" stop-color="' + cli.bot + '"/>' +
        '</linearGradient>' +
        '<linearGradient id="' + id + 'R" x1="0" y1="0" x2="0" y2="1">' +
          '<stop offset="0%" stop-color="' + st.top + '"/><stop offset="48%" stop-color="' + st.mid + '"/><stop offset="100%" stop-color="' + st.bot + '"/>' +
        '</linearGradient>' +
        '<linearGradient id="' + id + 'G" x1="0" y1="0" x2="0" y2="1">' +
          '<stop offset="0%" stop-color="#ffffff" stop-opacity="0.72"/><stop offset="62%" stop-color="#ffffff" stop-opacity="0.12"/><stop offset="100%" stop-color="#ffffff" stop-opacity="0"/>' +
        '</linearGradient>' +
        '<linearGradient id="' + id + 'B" x1="0" y1="0" x2="1" y2="0">' +
          '<stop offset="0%" stop-color="' + cli.bounce + '" stop-opacity="0.58"/><stop offset="50%" stop-color="' + cli.bounce + '" stop-opacity="0.22"/><stop offset="100%" stop-color="' + st.bounce + '" stop-opacity="0.62"/>' +
        '</linearGradient>' +
        '<clipPath id="' + id + 'C"><rect x="6" y="8" width="108" height="52" rx="26"/></clipPath>' +
        (isTiny ? "" :
          '<filter id="' + id + 'S" x="-16%" y="-18%" width="132%" height="156%">' +
            '<feDropShadow dx="0" dy="3.5" stdDeviation="3.5" flood-color="' + (isLight ? "#0a0e1a" : "#000000") + '" flood-opacity="' + (isLight ? "0.24" : "0.52") + '"/>' +
          '</filter>');
      body =
        '<g' + (isTiny ? '' : ' filter="url(#' + id + 'S)"') + '>' +
          '<g clip-path="url(#' + id + 'C)">' +
            '<rect x="6" y="8" width="54" height="52" fill="url(#' + id + 'L)"/>' +
            '<rect x="60" y="8" width="54" height="52" fill="url(#' + id + 'R)"/>' +
            '<line x1="59.4" y1="8" x2="59.4" y2="60" stroke="rgba(0,0,0,0.34)" stroke-width="2"/>' +
            '<line x1="61.2" y1="8" x2="61.2" y2="60" stroke="rgba(255,255,255,0.44)" stroke-width="1.3"/>' +
            '<rect x="13" y="11" width="94" height="21" rx="10.5" fill="url(#' + id + 'G)"/>' +
            (isTiny ? '' : '<ellipse cx="33" cy="17.5" rx="13" ry="3.5" fill="#ffffff" opacity="0.50"/>') +
            '<rect x="16" y="51" width="88" height="6" rx="3" fill="url(#' + id + 'B)"/>' +
          '</g>' +
          '<rect x="6.6" y="8.6" width="106.8" height="50.8" rx="25.4" fill="none" stroke="rgba(255,255,255,0.38)" stroke-width="' + (isTiny ? "2.4" : "1.2") + '"/>' +
          face(opts.state, hideFace) +
        '</g>';
    } else {
      defs =
        '<linearGradient id="' + id + 'ML" x1="0" y1="0" x2="0" y2="1">' +
          '<stop offset="0%" stop-color="' + cli.top + '"/><stop offset="28%" stop-color="' + cli.mid + '"/><stop offset="100%" stop-color="' + cli.bot + '"/>' +
        '</linearGradient>' +
        '<linearGradient id="' + id + 'MR" x1="0" y1="0" x2="0" y2="1">' +
          '<stop offset="0%" stop-color="' + st.top + '"/><stop offset="28%" stop-color="' + st.mid + '"/><stop offset="100%" stop-color="' + st.bot + '"/>' +
        '</linearGradient>' +
        '<clipPath id="' + id + 'C"><rect x="6" y="8" width="108" height="52" rx="26"/></clipPath>';
      var shadow = isTiny ? "" : ' style="filter:drop-shadow(0 1.5px 2.5px rgba(0,0,0,' + (isLight ? '0.16' : '0.36') + '))"';
      body =
        '<g' + shadow + '>' +
          '<g clip-path="url(#' + id + 'C)">' +
            '<rect x="6" y="8" width="54" height="52" fill="url(#' + id + 'ML)"/>' +
            '<rect x="60" y="8" width="54" height="52" fill="url(#' + id + 'MR)"/>' +
            '<rect x="6" y="8" width="108" height="5" fill="#ffffff" opacity="0.22"/>' +
            '<rect x="6" y="55" width="108" height="5" fill="#000000" opacity="0.22"/>' +
            '<rect x="57.4" y="8" width="5.2" height="52" fill="rgba(0,0,0,0.20)"/>' +
            '<line x1="57.4" y1="8" x2="57.4" y2="60" stroke="rgba(255,255,255,0.26)" stroke-width="1"/>' +
            '<line x1="62.6" y1="8" x2="62.6" y2="60" stroke="rgba(0,0,0,0.34)" stroke-width="1"/>' +
          '</g>' +
          '<rect x="6.7" y="8.7" width="106.6" height="50.6" rx="25.3" fill="none" stroke="rgba(255,255,255,0.24)" stroke-width="' + (isTiny ? "2.6" : "1.2") + '"/>' +
          face(opts.state, hideFace) +
        '</g>';
    }

    return '<svg class="pill-svg pill-' + mode + '" width="' + w + '" height="' + h + '" viewBox="0 0 120 70" aria-hidden="true">' +
      '<defs>' + defs + '</defs>' + body + '</svg>';
  }

  function hydrate() {
    document.querySelectorAll("[data-brand='hnet-pill']").forEach(function (el) {
      el.innerHTML = HNET_PILL_LOGO;
    });
    document.querySelectorAll("[data-brand='hnet-glyph']").forEach(function (el) {
      el.innerHTML = HNET_DOCK_GLYPH;
    });
    document.querySelectorAll("[data-pill]").forEach(function (el) {
      var cli = el.getAttribute("data-cli") || "claude";
      var state = el.getAttribute("data-state") || "idle";
      var mode = el.getAttribute("data-mode") || "matte";
      var w = parseInt(el.getAttribute("data-w") || "30", 10);
      var hideFace = el.getAttribute("data-face") === "0";
      el.innerHTML = renderPill({ cli: cli, state: state, mode: mode, w: w, hideFace: hideFace });
    });
  }

  window.OfficePills = { renderPill: renderPill, hydrate: hydrate, HNET_PILL_LOGO: HNET_PILL_LOGO, HNET_DOCK_GLYPH: HNET_DOCK_GLYPH };
})();
