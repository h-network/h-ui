/* Self-contained Hybrid Pill SVG helper (Gel + Matte) for happier-review Top-3 mockups */
(function () {
  var uid = 0;
  var CLI = {
    claude: { top: "#f5a587", mid: "#d97757", bot: "#9f4328", bounce: "#ffb89e" },
    codex:  { top: "#c9b5ff", mid: "#9670ff", bot: "#5d39c7", bounce: "#d7c7ff" },
    agy:    { top: "#8be0ff", mid: "#38bdf8", bot: "#0b74b8", bounce: "#b3ecff" },
    grok:   { top: "#7bf0c4", mid: "#2ec990", bot: "#117a55", bounce: "#a8fae0" }
  };
  var STATE = {
    idle:    { top: "#79f298", mid: "#30d158", bot: "#158034", bounce: "#a5ffbe" },
    working: { top: "#7ac6ff", mid: "#0a84ff", bot: "#004db3", bounce: "#a8d8ff" },
    done:    { top: "#72f5bc", mid: "#22c55e", bot: "#0f7a38", bounce: "#b3ffd9" },
    failed:  { top: "#ff8c85", mid: "#ff453a", bot: "#a61b14", bounce: "#ffb8b3" },
    stalled: { top: "#ffd073", mid: "#ff9f0a", bot: "#ad5d00", bounce: "#ffe2a6" }
  };
  window.ReviewPill = function (opts) {
    var cli = CLI[opts.cli || "claude"] || CLI.claude;
    var st = STATE[opts.state || "idle"] || STATE.idle;
    var w = opts.width || 26;
    var h = Math.round(w * 0.583);
    var tiny = w <= 34;
    var id = "rp" + (++uid);
    var face = (!tiny && opts.face !== false)
      ? '<circle cx="42" cy="32" r="4" fill="#13161e"/><circle cx="78" cy="32" r="4" fill="#13161e"/><circle cx="40.5" cy="30.2" r="1.3" fill="#fff" opacity="0.9"/><circle cx="76.5" cy="30.2" r="1.3" fill="#fff" opacity="0.9"/><path d="M53.5 40.5 Q60 46 66.5 40.5" fill="none" stroke="#13161e" stroke-width="2.6" stroke-linecap="round"/>'
      : "";
    return (
      '<svg width="' + w + '" height="' + h + '" viewBox="0 0 120 70" style="display:block;overflow:visible;flex-shrink:0" aria-hidden="true">' +
        '<defs>' +
          '<linearGradient id="' + id + 'L" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="' + cli.top + '"/><stop offset="48%" stop-color="' + cli.mid + '"/><stop offset="86%" stop-color="' + cli.bot + '"/><stop offset="100%" stop-color="' + cli.bounce + '"/></linearGradient>' +
          '<linearGradient id="' + id + 'R" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="' + st.top + '"/><stop offset="48%" stop-color="' + st.mid + '"/><stop offset="86%" stop-color="' + st.bot + '"/><stop offset="100%" stop-color="' + st.bounce + '"/></linearGradient>' +
          '<linearGradient id="' + id + 'G" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#fff" stop-opacity="0.72"/><stop offset="58%" stop-color="#fff" stop-opacity="0.16"/><stop offset="100%" stop-color="#fff" stop-opacity="0"/></linearGradient>' +
          '<clipPath id="' + id + 'C"><rect x="6" y="8" width="108" height="52" rx="26"/></clipPath>' +
        '</defs>' +
        '<g clip-path="url(#' + id + 'C)">' +
          '<rect x="6" y="8" width="54" height="52" fill="url(#' + id + 'L)"/>' +
          '<rect x="60" y="8" width="54" height="52" fill="url(#' + id + 'R)"/>' +
          '<line x1="59.4" y1="8" x2="59.4" y2="60" stroke="rgba(0,0,0,0.34)" stroke-width="2"/>' +
          '<line x1="61.2" y1="8" x2="61.2" y2="60" stroke="rgba(255,255,255,0.44)" stroke-width="1.3"/>' +
          '<rect x="13" y="11" width="94" height="21" rx="10.5" fill="url(#' + id + 'G)"/>' +
        '</g>' +
        '<rect x="6.6" y="8.6" width="106.8" height="50.8" rx="25.4" fill="none" stroke="rgba(255,255,255,0.38)" stroke-width="' + (tiny ? "2.4" : "1.2") + '"/>' +
        face +
      '</svg>'
    );
  };
})();
