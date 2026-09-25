(function () {
    function init() {
        document.querySelectorAll("details > summary").forEach(function (summary) {
            var arrow = summary.querySelector("[data-toggle-arrow]");
            if (!arrow) {
                return;
            }

            summary.addEventListener("click", function (event) {
                // Keyboard activation (Enter/Space on a focused <summary>)
                // fires a click with detail === 0; only mouse clicks
                // outside the arrow should be blocked from toggling.
                if (event.detail !== 0 && !event.target.closest("[data-toggle-arrow]")) {
                    event.preventDefault();
                }
            });
        });
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
