// Search and kind filters for the listing. Without this script the page shows
// everything and the controls stay hidden.
(function () {
  var find = document.querySelector(".find");
  if (!find) return;

  var input = find.querySelector("input");
  var chips = Array.prototype.slice.call(find.querySelectorAll(".chips button"));
  var count = find.querySelector(".count");
  var cards = Array.prototype.slice.call(document.querySelectorAll(".card"));
  var sections = Array.prototype.slice.call(document.querySelectorAll("main section")).filter(function (section) {
    return section.querySelector(".grid");
  });
  var kind = "";

  function apply() {
    var words = input.value.toLowerCase().split(/\s+/).filter(Boolean);
    var shown = 0;

    cards.forEach(function (card) {
      var text = card.getAttribute("data-text") || "";
      var hit = (!kind || card.getAttribute("data-kind") === kind) && words.every(function (word) {
        return text.indexOf(word) !== -1;
      });

      card.hidden = !hit;
      if (hit) shown += 1;
    });

    var filtering = Boolean(kind) || words.length > 0;

    // A kind's own section stays up with nothing in it. A search hides what it doesn't hit.
    sections.forEach(function (section) {
      var any = Boolean(section.querySelector(".card:not([hidden])"));
      var picked = section.id === kind && words.length === 0;
      section.hidden = filtering && !any && !picked;
    });

    count.textContent = words.length === 0 ? "" : shown === 0 ? "Nothing matches." : shown === 1 ? "1 package" : shown + " packages";
  }

  chips.forEach(function (chip) {
    chip.addEventListener("click", function () {
      kind = chip.getAttribute("data-kind");
      chips.forEach(function (other) {
        other.setAttribute("aria-pressed", String(other === chip));
      });
      apply();
    });
  });

  input.addEventListener("input", apply);

  // A link can carry a search: /?q=glass
  var asked = new URLSearchParams(location.search).get("q");
  if (asked) input.value = asked;

  find.hidden = false;
  apply();
})();

// "Add yours" opens its steps in place. Without this script it's a link to the guide.
(function () {
  var dialog = document.getElementById("add");
  if (!dialog || !dialog.showModal) return;

  function open() {
    if (!dialog.open) dialog.showModal();
  }

  Array.prototype.forEach.call(document.querySelectorAll('[data-opens="add"]'), function (link) {
    link.addEventListener("click", function (event) {
      if (event.ctrlKey || event.metaKey || event.shiftKey) return;
      event.preventDefault();
      open();
    });
  });

  // The dialog has no padding of its own, so a click on the element itself is on the backdrop.
  dialog.addEventListener("click", function (event) {
    if (event.target === dialog) dialog.close();
  });
  dialog.querySelector(".close").addEventListener("click", function () {
    dialog.close();
  });

  if (location.hash === "#add") open();
})();

// A picture opens in a viewer that fits it whole to the window, with the gallery's others a
// step away. Without this script each link opens its picture.
(function () {
  Array.prototype.forEach.call(document.querySelectorAll(".gallery"), function (gallery) {
    var viewer = gallery.querySelector(".viewer");
    if (!viewer || !viewer.showModal) return;

    var links = Array.prototype.slice.call(gallery.querySelectorAll(".thumbs a"));
    var lead = gallery.querySelector(".stage a");
    var pictures = links.length > 0 ? links : [lead];
    var picture = viewer.querySelector("img");
    var words = viewer.querySelector(".words");
    var at = viewer.querySelector(".at");
    var steps = viewer.querySelectorAll(".step");
    var shown = 0;

    Array.prototype.forEach.call(steps, function (step) {
      step.hidden = pictures.length < 2;
    });

    function show(ix) {
      shown = (ix + pictures.length) % pictures.length;
      var link = pictures[shown];
      var caption = link.getAttribute("data-caption") || "";

      picture.src = link.href;
      picture.alt = caption;
      words.textContent = caption;
      at.textContent = pictures.length > 1 ? shown + 1 + " / " + pictures.length : "";
    }

    function opener(ix) {
      return function (event) {
        if (event.ctrlKey || event.metaKey || event.shiftKey) return;
        event.preventDefault();
        show(ix);
        viewer.showModal();
      };
    }

    lead.addEventListener("click", opener(0));
    links.forEach(function (link, ix) {
      link.addEventListener("click", opener(ix));
    });

    viewer.querySelector(".prev").addEventListener("click", function () { show(shown - 1); });
    viewer.querySelector(".next").addEventListener("click", function () { show(shown + 1); });
    viewer.querySelector(".close").addEventListener("click", function () { viewer.close(); });

    viewer.addEventListener("keydown", function (event) {
      if (event.key === "ArrowLeft") show(shown - 1);
      else if (event.key === "ArrowRight") show(shown + 1);
    });

    // A click anywhere but the picture and the buttons closes it.
    viewer.addEventListener("click", function (event) {
      if (event.target === viewer || event.target.tagName === "FIGURE") viewer.close();
    });
  });
})();
