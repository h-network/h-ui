(function () {
  var params = new URLSearchParams(window.location.search);
  var theme = params.get("theme") || "dark";
  var view = params.get("view") || "main";

  document.body.classList.remove("theme-dark", "theme-light");
  document.body.classList.add(theme === "light" ? "theme-light" : "theme-dark");
  document.body.dataset.view = view;

  document.querySelectorAll("[data-show-views]").forEach(function (el) {
    var allowed = (el.getAttribute("data-show-views") || "").split(/\s+/);
    if (allowed.indexOf(view) === -1) {
      el.classList.add("hidden");
    } else {
      el.classList.remove("hidden");
    }
  });

  document.querySelectorAll("[data-active-views]").forEach(function (el) {
    var activeOn = (el.getAttribute("data-active-views") || "").split(/\s+/);
    if (activeOn.indexOf(view) !== -1) {
      el.classList.add("is-open", "is-active");
    }
  });
})();
