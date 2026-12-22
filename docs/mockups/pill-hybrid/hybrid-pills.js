/* Unified Pill Family Renderer:
   One Pill component with shared hue tokens, 12 o'clock lighting, and 1.72:1 proportions:
   - mode "flat"  : BEFORE (current approved baseline look)
   - mode "gel"   : AFTER — Liquid Gel (identity, mascot, bottle, Working chip, Dock/menu-bar, composer strip)
   - mode "matte" : AFTER — Soft-Touch Ceramic (roster presence, tickets, history/delivery badges, usage segments, CLI/table dots, alerts)
*/
(function () {
  var uid = 0;

  var CLI = {
    claude: { top: "#f5a587", mid: "#d97757", bot: "#9f4328", bounce: "#ffb89e", name: "Claude" },
    codex:  { top: "#c9b5ff", mid: "#9670ff", bot: "#5d39c7", bounce: "#d7c7ff", name: "Codex" },
    agy:    { top: "#8be0ff", mid: "#38bdf8", bot: "#0b74b8", bounce: "#b3ecff", name: "AGY" },
    grok:   { top: "#7bf0c4", mid: "#2ec990", bot: "#117a55", bounce: "#a8fae0", name: "Grok" }
  };

  var STATE = {
    idle:    { top: "#79f298", mid: "#30d158", bot: "#158034", bounce: "#a5ffbe", label: "Idle" },
    working: { top: "#7ac6ff", mid: "#0a84ff", bot: "#004db3", bounce: "#a8d8ff", label: "Working" },
    done:    { top: "#72f5bc", mid: "#22c55e", bot: "#0f7a38", bounce: "#b3ffd9", label: "Done" },
    failed:  { top: "#ff8c85", mid: "#ff453a", bot: "#a61b14", bounce: "#ffb8b3", label: "Failed" },
    stalled: { top: "#ffd073", mid: "#ff9f0a", bot: "#ad5d00", bounce: "#ffe2a6", label: "Stalled" }
  };

  var HNET_SVG = '<svg class="hnet-logo-svg" viewBox="14 31 841 139" aria-label="H-Network"><rect x="20" y="37" width="829" height="127" rx="63.5" ry="63.5" fill="none" stroke="currentColor" stroke-width="8"/><g fill="currentColor" fill-rule="evenodd"><path d="M73 65 H84 V95 H135.5 V65 H146.5 V136.5 H135.5 V106.5 H84 V136.5 H73 Z"/><path d="M158 101.5 H198.5 V112.5 H158 Z"/><path d="M210 65 H223.5 L270.5 121.5 V65 H281.5 V136.5 H267.5 L220.5 80 V136.5 H210 Z"/><path d="M293 65 H359.5 V76 H304.5 V95 H348.5 V106.5 H304.5 V125.5 H359.5 V136.5 H293 Z"/><path d="M366 65 H438.5 V76 H408 V136.5 H396.5 V76 H366 Z"/><path d="M444 65 H455.5 L474 115.5 L493 65 H504.5 L523.5 115.5 L542.5 65 H554.5 L528.5 136.5 H519 L498.8 82.5 L478.5 136.5 H469 Z"/><path d="M573.5 65 H624 A10.5 10.5 0 0 1 634.5 75.5 V126 A10.5 10.5 0 0 1 624 136.5 H573.5 A10.5 10.5 0 0 1 563 126 V75.5 A10.5 10.5 0 0 1 573.5 65 Z M576 76 A2 2 0 0 0 574 78 V123.5 A2 2 0 0 0 576 125.5 H621.5 A2 2 0 0 0 623.5 123.5 V78 A2 2 0 0 0 621.5 76 Z"/><path d="M646 65 H707 A10.5 10.5 0 0 1 717.5 75.5 V100.5 A10.5 10.5 0 0 1 707 111 H697.5 L717.5 136.5 H704 L683.5 111 H657 V136.5 H646 Z M657 76 V100 H704.5 A2 2 0 0 0 706.5 98 V78 A2 2 0 0 0 704.5 76 Z"/><path d="M728 65 H739.5 V95 H759.5 L784 65 H797.5 L769.5 100.8 L797.5 136.5 H784 L759.5 106.5 H739.5 V136.5 H728 Z"/></g></svg>';

  function face(state, hideFace) {
    if (hideFace) return "";
    var ink = "#13161e";
    var hi = '<circle cx="40.5" cy="30.2" r="1.3" fill="#fff" opacity="0.9"/><circle cx="76.5" cy="30.2" r="1.3" fill="#fff" opacity="0.9"/>';
    if (state === "done") {
      return '<path d="M36 33 Q42 26 48 33" fill="none" stroke="' + ink + '" stroke-width="3.2" stroke-linecap="round"/><path d="M72 33 Q78 26 84 33" fill="none" stroke="' + ink + '" stroke-width="3.2" stroke-linecap="round"/><path d="M52 40 Q60 48 68 40" fill="none" stroke="' + ink + '" stroke-width="2.8" stroke-linecap="round"/>';
    }
    if (state === "failed") {
      return '<path d="M37 28 L46 37 M46 28 L37 37" stroke="' + ink + '" stroke-width="2.9" stroke-linecap="round"/><path d="M74 28 L83 37 M83 28 L74 37" stroke="' + ink + '" stroke-width="2.9" stroke-linecap="round"/><path d="M53 45 Q60 39 67 45" fill="none" stroke="' + ink + '" stroke-width="2.6" stroke-linecap="round"/><path d="M60 10 L56 23 L64 35 L57 47 L61 59" fill="none" stroke="rgba(22,4,4,0.68)" stroke-width="2.2" stroke-linejoin="round"/>';
    }
    if (state === "stalled") {
      return '<line x1="36" y1="31" x2="47" y2="31" stroke="' + ink + '" stroke-width="3" stroke-linecap="round"/><line x1="73" y1="31" x2="84" y2="31" stroke="' + ink + '" stroke-width="3" stroke-linecap="round"/><circle cx="60" cy="42" r="2.6" fill="' + ink + '"/><g transform="translate(97, 8)"><circle cx="0" cy="0" r="9.5" fill="#ff9f0a" stroke="#fff" stroke-width="1.4"/><text x="0" y="3.8" text-anchor="middle" fill="#18120a" font-size="12" font-weight="800" font-family="-apple-system,Inter,sans-serif">?</text></g>';
    }
    return '<circle cx="42" cy="32" r="4" fill="' + ink + '"/><circle cx="78" cy="32" r="4" fill="' + ink + '"/>' + hi + '<path d="M53.5 40.5 Q60 46 66.5 40.5" fill="none" stroke="' + ink + '" stroke-width="2.6" stroke-linecap="round"/>';
  }

  function pill(opts) {
    var mode = opts.mode || "gel"; // "flat" | "gel" | "matte"
    var cli = CLI[opts.cli || "claude"] || CLI.claude;
    var st = STATE[opts.state || "idle"] || STATE.idle;
    var width = opts.width || 60;
    var height = Math.round(width * 0.583);
    var isTiny = width <= 34;
    var hideFace = opts.face === false || isTiny;
    var isLight = document.body.classList.contains("theme-light");
    var id = "hp" + (++uid);
    var tilt = opts.state === "stalled" && !isTiny ? ' transform="rotate(-5 60 35)"' : "";
    var defs = "";
    var body = "";

    if (mode === "flat") {
      // BEFORE: current approved simple pill (2-stop soft linear, simple flat top bar, no seam depth or colored shadow)
      defs =
        '<linearGradient id="' + id + 'L" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="' + cli.top + '"/><stop offset="100%" stop-color="' + cli.mid + '"/></linearGradient>' +
        '<linearGradient id="' + id + 'R" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="' + st.top + '"/><stop offset="100%" stop-color="' + st.mid + '"/></linearGradient>' +
        '<clipPath id="' + id + 'C"><rect x="6" y="8" width="108" height="52" rx="26"/></clipPath>';
      body =
        '<g' + tilt + '>' +
          '<g clip-path="url(#' + id + 'C)">' +
            '<rect x="6" y="8" width="54" height="52" fill="url(#' + id + 'L)"/>' +
            '<rect x="60" y="8" width="54" height="52" fill="url(#' + id + 'R)"/>' +
            '<rect x="14" y="13" width="92" height="14" rx="7" fill="#ffffff" opacity="0.22"/>' +
          '</g>' +
          face(opts.state, hideFace) +
        '</g>';
    } else if (mode === "gel") {
      // AFTER (GEL): Cylindrical 4-stop gradient, fitted 2-shell seam, curved specular gloss, subsurface bottom bounce, dual matched contact shadow
      var damp = opts.dampedShadow ? 0.18 : (isLight ? 0.25 : 0.30);
      defs =
        '<linearGradient id="' + id + 'L" x1="0" y1="0" x2="0" y2="1">' +
          '<stop offset="0%" stop-color="' + cli.top + '"/><stop offset="46%" stop-color="' + cli.mid + '"/>' +
          '<stop offset="84%" stop-color="' + cli.bot + '"/><stop offset="100%" stop-color="' + cli.bounce + '"/>' +
        '</linearGradient>' +
        '<linearGradient id="' + id + 'R" x1="0" y1="0" x2="0" y2="1">' +
          '<stop offset="0%" stop-color="' + st.top + '"/><stop offset="46%" stop-color="' + st.mid + '"/>' +
          '<stop offset="84%" stop-color="' + st.bot + '"/><stop offset="100%" stop-color="' + st.bounce + '"/>' +
        '</linearGradient>' +
        '<linearGradient id="' + id + 'G" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#ffffff" stop-opacity="0.72"/><stop offset="56%" stop-color="#ffffff" stop-opacity="0.16"/><stop offset="100%" stop-color="#ffffff" stop-opacity="0"/></linearGradient>' +
        '<linearGradient id="' + id + 'B" x1="0" y1="1" x2="0" y2="0"><stop offset="0%" stop-color="#ffffff" stop-opacity="0.40"/><stop offset="100%" stop-color="#ffffff" stop-opacity="0"/></linearGradient>' +
        '<clipPath id="' + id + 'C"><rect x="6" y="8" width="108" height="52" rx="26"/></clipPath>' +
        '<filter id="' + id + 'S" x="-20%" y="-22%" width="140%" height="165%">' +
          '<feDropShadow dx="0" dy="4.5" stdDeviation="4" flood-color="' + st.mid + '" flood-opacity="' + damp + '"/>' +
          '<feDropShadow dx="0" dy="1.8" stdDeviation="1.8" flood-color="#000000" flood-opacity="' + (isLight ? "0.20" : "0.42") + '"/>' +
        '</filter>';
      body =
        '<g' + tilt + (isTiny ? '' : ' filter="url(#' + id + 'S)"') + '>' +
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
      // AFTER (MATTE): Same hue tokens, 12 o'clock satin light, embossed parting collar, ZERO blur/filter for 60fps dense lists!
      defs =
        '<linearGradient id="' + id + 'ML" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="' + cli.top + '"/><stop offset="28%" stop-color="' + cli.mid + '"/><stop offset="100%" stop-color="' + cli.bot + '"/></linearGradient>' +
        '<linearGradient id="' + id + 'MR" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="' + st.top + '"/><stop offset="28%" stop-color="' + st.mid + '"/><stop offset="100%" stop-color="' + st.bot + '"/></linearGradient>' +
        '<clipPath id="' + id + 'C"><rect x="6" y="8" width="108" height="52" rx="26"/></clipPath>';
      var tightShadow = isTiny ? "" : ' style="filter:drop-shadow(0 2px 3px rgba(0,0,0,' + (isLight ? '0.16' : '0.36') + '))"';
      body =
        '<g' + tilt + tightShadow + '>' +
          '<g clip-path="url(#' + id + 'C)">' +
            '<rect x="6" y="8" width="54" height="52" fill="url(#' + id + 'ML)"/>' +
            '<rect x="60" y="8" width="54" height="52" fill="url(#' + id + 'MR)"/>' +
            '<rect x="6" y="8" width="108" height="5" fill="#ffffff" opacity="0.22"/>' +
            '<rect x="6" y="55" width="108" height="5" fill="#000000" opacity="0.22"/>' +
            '<rect x="57.4" y="8" width="5.2" height="52" fill="rgba(0,0,0,0.20)"/>' +
            '<line x1="57.4" y1="8" x2="57.4" y2="60" stroke="rgba(255,255,255,0.26)" stroke-width="1"/>' +
            '<line x1="60" y1="8" x2="60" y2="60" stroke="rgba(0,0,0,0.42)" stroke-width="1.6"/>' +
            '<line x1="62.6" y1="8" x2="62.6" y2="60" stroke="rgba(255,255,255,0.34)" stroke-width="1.2"/>' +
          '</g>' +
          '<rect x="6.6" y="8.6" width="106.8" height="50.8" rx="25.4" fill="none" stroke="rgba(0,0,0,0.22)" stroke-width="' + (isTiny ? "2.4" : "1.2") + '"/>' +
          face(opts.state, hideFace) +
        '</g>';
    }

    return '<svg width="' + width + '" height="' + height + '" viewBox="0 0 120 70" style="display:block;overflow:visible;flex-shrink:0" aria-hidden="true"><defs>' + defs + '</defs>' + body + '</svg>';
  }

  window.HybridPill = {
    CLI: CLI,
    STATE: STATE,
    HNET_SVG: HNET_SVG,
    pill: pill
  };
})();
