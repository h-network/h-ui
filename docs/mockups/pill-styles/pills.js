/* Pure inline-SVG native-equivalent Pill Renderer for all 4 Material Directions:
   - gel   : Liquid Gel Capsule (cylindrical shading + curved specular gloss + subsurface bounce + colored contact shadow)
   - glass : Frosted Glass / Vibrancy Rim (translucent core + radial color pools + prismatic rim stroke + diagonal sheen)
   - matte : Matte Soft-Touch Ceramic (velvet satin gradient + machined embossed center split + crisp bevel shadow)
   - neon  : H-Network Neon Core (midnight shell + glowing plasma filament + luminous rim + outer bloom)
   Every visual effect uses only linear/radial gradients, strokes, and drop shadows — 100% reproducible in SwiftUI & CSS.
*/
(function () {
  var uidCounter = 0;

  var CLI_PAL = {
    claude: { top: "#f5a587", mid: "#d97757", bot: "#9f4328", bounce: "#ffb89e", neon: "#ff7e57", name: "Claude" },
    codex:  { top: "#c9b5ff", mid: "#9670ff", bot: "#5d39c7", bounce: "#d7c7ff", neon: "#b48cff", name: "Codex" },
    agy:    { top: "#8be0ff", mid: "#38bdf8", bot: "#0b74b8", bounce: "#b3ecff", neon: "#38d9ff", name: "AGY" },
    grok:   { top: "#7bf0c4", mid: "#2ec990", bot: "#117a55", bounce: "#a8fae0", neon: "#34f5b2", name: "Grok" }
  };

  var STATE_PAL = {
    idle:    { top: "#79f298", mid: "#30d158", bot: "#158034", bounce: "#a5ffbe", neon: "#39ff6a", label: "Idle",    note: "Calm blink · soft breath" },
    working: { top: "#7ac6ff", mid: "#0a84ff", bot: "#004db3", bounce: "#a8d8ff", neon: "#38b6ff", label: "Working", note: "Active pulse · subtle float" },
    done:    { top: "#72f5bc", mid: "#22c55e", bot: "#0f7a38", bounce: "#b3ffd9", neon: "#2eff92", label: "Done",    note: "Happy settle · checkmark" },
    failed:  { top: "#ff8c85", mid: "#ff453a", bot: "#a61b14", bounce: "#ffb8b3", neon: "#ff4d4d", label: "Failed",  note: "Cracked seam · red alert" },
    stalled: { top: "#ffd073", mid: "#ff9f0a", bot: "#ad5d00", bounce: "#ffe2a6", neon: "#ffb72b", label: "Stalled", note: "Tilted amber · ? badge" }
  };

  var HNET_LOGO = '<svg class="hnet-mark" viewBox="14 31 841 139" aria-label="H-Network"><rect x="20" y="37" width="829" height="127" rx="63.5" ry="63.5" fill="none" stroke="currentColor" stroke-width="8"/><g fill="currentColor" fill-rule="evenodd"><path d="M73 65 H84 V95 H135.5 V65 H146.5 V136.5 H135.5 V106.5 H84 V136.5 H73 Z"/><path d="M158 101.5 H198.5 V112.5 H158 Z"/><path d="M210 65 H223.5 L270.5 121.5 V65 H281.5 V136.5 H267.5 L220.5 80 V136.5 H210 Z"/><path d="M293 65 H359.5 V76 H304.5 V95 H348.5 V106.5 H304.5 V125.5 H359.5 V136.5 H293 Z"/><path d="M366 65 H438.5 V76 H408 V136.5 H396.5 V76 H366 Z"/><path d="M444 65 H455.5 L474 115.5 L493 65 H504.5 L523.5 115.5 L542.5 65 H554.5 L528.5 136.5 H519 L498.8 82.5 L478.5 136.5 H469 Z"/><path d="M573.5 65 H624 A10.5 10.5 0 0 1 634.5 75.5 V126 A10.5 10.5 0 0 1 624 136.5 H573.5 A10.5 10.5 0 0 1 563 126 V75.5 A10.5 10.5 0 0 1 573.5 65 Z M576 76 A2 2 0 0 0 574 78 V123.5 A2 2 0 0 0 576 125.5 H621.5 A2 2 0 0 0 623.5 123.5 V78 A2 2 0 0 0 621.5 76 Z"/><path d="M646 65 H707 A10.5 10.5 0 0 1 717.5 75.5 V100.5 A10.5 10.5 0 0 1 707 111 H697.5 L717.5 136.5 H704 L683.5 111 H657 V136.5 H646 Z M657 76 V100 H704.5 A2 2 0 0 0 706.5 98 V78 A2 2 0 0 0 704.5 76 Z"/><path d="M728 65 H739.5 V95 H759.5 L784 65 H797.5 L769.5 100.8 L797.5 136.5 H784 L759.5 106.5 H739.5 V136.5 H728 Z"/></g></svg>';

  function faceSvg(state, dir, isTiny) {
    if (isTiny) return "";
    var ink = dir === "neon" ? "#ffffff" : (dir === "glass" ? "rgba(255,255,255,0.92)" : "#12151c");
    var isLight = document.body.classList.contains("theme-light");
    if (dir === "glass" && isLight) ink = "#0f172a";
    var eyeHi = dir === "neon" ? "" : '<circle cx="40.5" cy="30.2" r="1.3" fill="#fff" opacity="0.9"/><circle cx="76.5" cy="30.2" r="1.3" fill="#fff" opacity="0.9"/>';

    if (state === "done") {
      return (
        '<path d="M36 33 Q42 26 48 33" fill="none" stroke="' + ink + '" stroke-width="3.2" stroke-linecap="round"/>' +
        '<path d="M72 33 Q78 26 84 33" fill="none" stroke="' + ink + '" stroke-width="3.2" stroke-linecap="round"/>' +
        '<path d="M52 40 Q60 48 68 40" fill="none" stroke="' + ink + '" stroke-width="2.8" stroke-linecap="round"/>'
      );
    }
    if (state === "failed") {
      return (
        '<path d="M37 28 L46 37 M46 28 L37 37" stroke="' + ink + '" stroke-width="2.9" stroke-linecap="round"/>' +
        '<path d="M74 28 L83 37 M83 28 L74 37" stroke="' + ink + '" stroke-width="2.9" stroke-linecap="round"/>' +
        '<path d="M53 45 Q60 39 67 45" fill="none" stroke="' + ink + '" stroke-width="2.6" stroke-linecap="round"/>' +
        '<path d="M60 11 L56 24 L64 35 L57 47 L61 59" fill="none" stroke="' + (dir === "neon" ? "#ff9999" : "rgba(20,5,5,0.68)") + '" stroke-width="2.2" stroke-linejoin="round"/>'
      );
    }
    if (state === "stalled") {
      return (
        '<line x1="36" y1="31" x2="47" y2="31" stroke="' + ink + '" stroke-width="3" stroke-linecap="round"/>' +
        '<line x1="73" y1="31" x2="84" y2="31" stroke="' + ink + '" stroke-width="3" stroke-linecap="round"/>' +
        '<circle cx="60" cy="42" r="2.6" fill="' + ink + '"/>' +
        '<g transform="translate(96, 8)"><circle cx="0" cy="0" r="9.5" fill="#ff9f0a" stroke="#fff" stroke-width="1.4"/><text x="0" y="3.8" text-anchor="middle" fill="#18120a" font-size="12" font-weight="800" font-family="-apple-system,Inter,sans-serif">?</text></g>'
      );
    }
    if (state === "working") {
      return (
        '<circle cx="42" cy="32" r="4.2" fill="' + ink + '"/>' +
        '<circle cx="78" cy="32" r="4.2" fill="' + ink + '"/>' +
        eyeHi +
        '<path d="M54 41 Q60 46 66 41" fill="none" stroke="' + ink + '" stroke-width="2.6" stroke-linecap="round"/>'
      );
    }
    return (
      '<circle cx="42" cy="32" r="3.9" fill="' + ink + '"/>' +
      '<circle cx="78" cy="32" r="3.9" fill="' + ink + '"/>' +
      eyeHi +
      '<path d="M53 40.5 Q60 46 67 40.5" fill="none" stroke="' + ink + '" stroke-width="2.5" stroke-linecap="round"/>'
    );
  }

  function renderPillSvg(opts) {
    var dir = opts.dir || "gel";
    var cli = CLI_PAL[opts.cli || "claude"] || CLI_PAL.claude;
    var st = STATE_PAL[opts.state || "idle"] || STATE_PAL.idle;
    var width = opts.width || 120;
    var height = Math.round(width * 0.583);
    var isTiny = width <= 34;
    var id = "p" + (++uidCounter);
    var isLight = document.body.classList.contains("theme-light");
    var tilt = opts.state === "stalled" && !isTiny ? ' transform="rotate(-5 60 35)"' : "";

    var defs = "";
    var body = "";

    if (dir === "gel") {
      defs =
        '<linearGradient id="' + id + 'L" x1="0" y1="0" x2="0" y2="1">' +
          '<stop offset="0%" stop-color="' + cli.top + '"/>' +
          '<stop offset="46%" stop-color="' + cli.mid + '"/>' +
          '<stop offset="84%" stop-color="' + cli.bot + '"/>' +
          '<stop offset="100%" stop-color="' + cli.bounce + '"/>' +
        '</linearGradient>' +
        '<linearGradient id="' + id + 'R" x1="0" y1="0" x2="0" y2="1">' +
          '<stop offset="0%" stop-color="' + st.top + '"/>' +
          '<stop offset="46%" stop-color="' + st.mid + '"/>' +
          '<stop offset="84%" stop-color="' + st.bot + '"/>' +
          '<stop offset="100%" stop-color="' + st.bounce + '"/>' +
        '</linearGradient>' +
        '<linearGradient id="' + id + 'G" x1="0" y1="0" x2="0" y2="1">' +
          '<stop offset="0%" stop-color="#ffffff" stop-opacity="0.72"/>' +
          '<stop offset="55%" stop-color="#ffffff" stop-opacity="0.16"/>' +
          '<stop offset="100%" stop-color="#ffffff" stop-opacity="0"/>' +
        '</linearGradient>' +
        '<linearGradient id="' + id + 'B" x1="0" y1="1" x2="0" y2="0">' +
          '<stop offset="0%" stop-color="#ffffff" stop-opacity="0.42"/>' +
          '<stop offset="100%" stop-color="#ffffff" stop-opacity="0"/>' +
        '</linearGradient>' +
        '<clipPath id="' + id + 'C"><rect x="6" y="8" width="108" height="52" rx="26"/></clipPath>' +
        '<filter id="' + id + 'S" x="-22%" y="-24%" width="144%" height="170%">' +
          '<feDropShadow dx="0" dy="5" stdDeviation="4.5" flood-color="' + st.mid + '" flood-opacity="' + (isLight ? "0.28" : "0.34") + '"/>' +
          '<feDropShadow dx="0" dy="2" stdDeviation="2" flood-color="#000000" flood-opacity="' + (isLight ? "0.22" : "0.46") + '"/>' +
        '</filter>';

      body =
        '<g' + tilt + (isTiny ? '' : ' filter="url(#' + id + 'S)"') + '>' +
          '<g clip-path="url(#' + id + 'C)">' +
            '<rect x="6" y="8" width="54" height="52" fill="url(#' + id + 'L)"/>' +
            '<rect x="60" y="8" width="54" height="52" fill="url(#' + id + 'R)"/>' +
            /* Recessed center seam + bright lip */
            '<line x1="59.4" y1="8" x2="59.4" y2="60" stroke="rgba(0,0,0,0.34)" stroke-width="2"/>' +
            '<line x1="61.2" y1="8" x2="61.2" y2="60" stroke="rgba(255,255,255,0.44)" stroke-width="1.3"/>' +
            /* Curved top liquid specular gloss */
            '<rect x="13" y="11" width="94" height="21" rx="10.5" fill="url(#' + id + 'G)"/>' +
            (isTiny ? '' : '<ellipse cx="33" cy="17.5" rx="14" ry="3.8" fill="#ffffff" opacity="0.52"/>') +
            /* Subsurface bounce rim at bottom curvature */
            '<rect x="16" y="51" width="88" height="6" rx="3" fill="url(#' + id + 'B)"/>' +
          '</g>' +
          '<rect x="6.6" y="8.6" width="106.8" height="50.8" rx="25.4" fill="none" stroke="rgba(255,255,255,0.36)" stroke-width="' + (isTiny ? "2.4" : "1.2") + '"/>' +
          faceSvg(opts.state, dir, isTiny) +
        '</g>';
    } else if (dir === "glass") {
      defs =
        '<radialGradient id="' + id + 'GL" cx="30%" cy="46%" r="54%">' +
          '<stop offset="0%" stop-color="' + cli.top + '" stop-opacity="' + (isLight ? "0.78" : "0.86") + '"/>' +
          '<stop offset="68%" stop-color="' + cli.mid + '" stop-opacity="' + (isLight ? "0.42" : "0.44") + '"/>' +
          '<stop offset="100%" stop-color="' + cli.bot + '" stop-opacity="0.14"/>' +
        '</radialGradient>' +
        '<radialGradient id="' + id + 'GR" cx="72%" cy="46%" r="54%">' +
          '<stop offset="0%" stop-color="' + st.top + '" stop-opacity="' + (isLight ? "0.78" : "0.86") + '"/>' +
          '<stop offset="68%" stop-color="' + st.mid + '" stop-opacity="' + (isLight ? "0.42" : "0.44") + '"/>' +
          '<stop offset="100%" stop-color="' + st.bot + '" stop-opacity="0.14"/>' +
        '</radialGradient>' +
        '<linearGradient id="' + id + 'RIM" x1="0" y1="0" x2="1" y2="1">' +
          '<stop offset="0%" stop-color="' + cli.top + '" stop-opacity="0.95"/>' +
          '<stop offset="48%" stop-color="#ffffff" stop-opacity="' + (isLight ? "0.95" : "0.85") + '"/>' +
          '<stop offset="100%" stop-color="' + st.top + '" stop-opacity="0.95"/>' +
        '</linearGradient>' +
        '<linearGradient id="' + id + 'SH" x1="0" y1="0" x2="1" y2="0.8">' +
          '<stop offset="22%" stop-color="#ffffff" stop-opacity="0"/>' +
          '<stop offset="46%" stop-color="#ffffff" stop-opacity="0.34"/>' +
          '<stop offset="60%" stop-color="#ffffff" stop-opacity="0"/>' +
        '</linearGradient>' +
        '<clipPath id="' + id + 'C"><rect x="6" y="8" width="108" height="52" rx="26"/></clipPath>' +
        '<filter id="' + id + 'S" x="-22%" y="-24%" width="144%" height="170%">' +
          '<feDropShadow dx="0" dy="5" stdDeviation="5" flood-color="#000000" flood-opacity="' + (isLight ? "0.14" : "0.38") + '"/>' +
        '</filter>';

      body =
        '<g' + tilt + (isTiny ? '' : ' filter="url(#' + id + 'S)"') + '>' +
          '<g clip-path="url(#' + id + 'C)">' +
            '<rect x="6" y="8" width="108" height="52" fill="' + (isLight ? "rgba(255,255,255,0.74)" : "rgba(26,31,42,0.72)") + '"/>' +
            '<rect x="6" y="8" width="54" height="52" fill="url(#' + id + 'GL)"/>' +
            '<rect x="60" y="8" width="54" height="52" fill="url(#' + id + 'GR)"/>' +
            '<rect x="6" y="8" width="108" height="52" fill="url(#' + id + 'SH)"/>' +
            '<line x1="60" y1="9" x2="60" y2="59" stroke="rgba(255,255,255,0.52)" stroke-width="1.4"/>' +
            '<rect x="11" y="10" width="98" height="12" rx="6" fill="#ffffff" opacity="' + (isLight ? "0.45" : "0.18") + '"/>' +
          '</g>' +
          '<rect x="6.9" y="8.9" width="106.2" height="50.2" rx="25.1" fill="none" stroke="url(#' + id + 'RIM)" stroke-width="' + (isTiny ? "3.2" : "1.8") + '"/>' +
          faceSvg(opts.state, dir, isTiny) +
        '</g>';
    } else if (dir === "matte") {
      defs =
        '<linearGradient id="' + id + 'ML" x1="0" y1="0" x2="0" y2="1">' +
          '<stop offset="0%" stop-color="' + cli.top + '"/>' +
          '<stop offset="28%" stop-color="' + cli.mid + '"/>' +
          '<stop offset="100%" stop-color="' + cli.bot + '"/>' +
        '</linearGradient>' +
        '<linearGradient id="' + id + 'MR" x1="0" y1="0" x2="0" y2="1">' +
          '<stop offset="0%" stop-color="' + st.top + '"/>' +
          '<stop offset="28%" stop-color="' + st.mid + '"/>' +
          '<stop offset="100%" stop-color="' + st.bot + '"/>' +
        '</linearGradient>' +
        '<clipPath id="' + id + 'C"><rect x="6" y="8" width="108" height="52" rx="26"/></clipPath>' +
        '<filter id="' + id + 'S" x="-22%" y="-24%" width="144%" height="170%">' +
          '<feDropShadow dx="0" dy="5" stdDeviation="3.5" flood-color="#000000" flood-opacity="' + (isLight ? "0.22" : "0.48") + '"/>' +
          '<feDropShadow dx="0" dy="1" stdDeviation="1" flood-color="#000000" flood-opacity="0.24"/>' +
        '</filter>';

      body =
        '<g' + tilt + (isTiny ? '' : ' filter="url(#' + id + 'S)"') + '>' +
          '<g clip-path="url(#' + id + 'C)">' +
            '<rect x="6" y="8" width="54" height="52" fill="url(#' + id + 'ML)"/>' +
            '<rect x="60" y="8" width="54" height="52" fill="url(#' + id + 'MR)"/>' +
            /* Soft-touch chamfered top bevel & bottom occlusion */
            '<rect x="6" y="8" width="108" height="5.5" fill="#ffffff" opacity="0.22"/>' +
            '<rect x="6" y="54.5" width="108" height="5.5" fill="#000000" opacity="0.24"/>' +
            /* Signature embossed split collar */
            '<rect x="57.2" y="8" width="5.6" height="52" fill="rgba(0,0,0,0.22)"/>' +
            '<line x1="57.2" y1="8" x2="57.2" y2="60" stroke="rgba(255,255,255,0.26)" stroke-width="1"/>' +
            '<line x1="60" y1="8" x2="60" y2="60" stroke="rgba(0,0,0,0.44)" stroke-width="1.6"/>' +
            '<line x1="62.8" y1="8" x2="62.8" y2="60" stroke="rgba(255,255,255,0.34)" stroke-width="1.2"/>' +
          '</g>' +
          '<rect x="6.6" y="8.6" width="106.8" height="50.8" rx="25.4" fill="none" stroke="rgba(0,0,0,0.24)" stroke-width="1.2"/>' +
          faceSvg(opts.state, dir, isTiny) +
        '</g>';
    } else {
      /* Direction D: H-Network Neon Core */
      var shellFill = isLight ? "#0b162a" : "#07101f";
      defs =
        '<linearGradient id="' + id + 'NL" x1="0" y1="0" x2="1" y2="1">' +
          '<stop offset="0%" stop-color="' + cli.neon + '" stop-opacity="0.95"/>' +
          '<stop offset="100%" stop-color="' + cli.bot + '" stop-opacity="0.72"/>' +
        '</linearGradient>' +
        '<linearGradient id="' + id + 'NR" x1="0" y1="0" x2="1" y2="1">' +
          '<stop offset="0%" stop-color="' + st.neon + '" stop-opacity="0.95"/>' +
          '<stop offset="100%" stop-color="' + st.bot + '" stop-opacity="0.72"/>' +
        '</linearGradient>' +
        '<linearGradient id="' + id + 'NRIM" x1="0" y1="0" x2="1" y2="0">' +
          '<stop offset="0%" stop-color="' + cli.neon + '"/>' +
          '<stop offset="50%" stop-color="#ffffff"/>' +
          '<stop offset="100%" stop-color="' + st.neon + '"/>' +
        '</linearGradient>' +
        '<clipPath id="' + id + 'C"><rect x="6" y="8" width="108" height="52" rx="26"/></clipPath>' +
        '<filter id="' + id + 'S" x="-30%" y="-34%" width="160%" height="190%">' +
          '<feDropShadow dx="-4" dy="3" stdDeviation="6" flood-color="' + cli.neon + '" flood-opacity="' + (isLight ? "0.34" : "0.52") + '"/>' +
          '<feDropShadow dx="4" dy="3" stdDeviation="6" flood-color="' + st.neon + '" flood-opacity="' + (isLight ? "0.38" : "0.56") + '"/>' +
        '</filter>';

      body =
        '<g' + tilt + (isTiny ? '' : ' filter="url(#' + id + 'S)"') + '>' +
          '<g clip-path="url(#' + id + 'C)">' +
            '<rect x="6" y="8" width="108" height="52" fill="' + shellFill + '"/>' +
            '<rect x="9" y="11" width="49.5" height="46" rx="23" fill="url(#' + id + 'NL)" opacity="0.88"/>' +
            '<rect x="61.5" y="11" width="49.5" height="46" rx="23" fill="url(#' + id + 'NR)" opacity="0.88"/>' +
            /* Internal plasma filament line */
            '<rect x="16" y="15" width="88" height="5" rx="2.5" fill="#ffffff" opacity="0.58"/>' +
            /* Electric center bridge */
            '<line x1="60" y1="9" x2="60" y2="59" stroke="#ffffff" stroke-width="2" opacity="0.85"/>' +
          '</g>' +
          '<rect x="6.9" y="8.9" width="106.2" height="50.2" rx="25.1" fill="none" stroke="url(#' + id + 'NRIM)" stroke-width="' + (isTiny ? "3.4" : "2.1") + '"/>' +
          faceSvg(opts.state, dir, isTiny) +
        '</g>';
    }

    return '<svg width="' + width + '" height="' + height + '" viewBox="0 0 120 70" style="display:block;overflow:visible" aria-hidden="true"><defs>' + defs + '</defs>' + body + '</svg>';
  }

  window.PillExplore = {
    CLI_PAL: CLI_PAL,
    STATE_PAL: STATE_PAL,
    HNET_LOGO: HNET_LOGO,
    renderPillSvg: renderPillSvg
  };
})();
