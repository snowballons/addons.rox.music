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
