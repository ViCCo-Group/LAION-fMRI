/* Keeps the sidebar where it was when another page opens.
 *
 * The theme starts the sidebar at the top on every page. After a click in
 * the sidebar, the clicked entry stays at the same height on the screen.
 * After any other way to a page, the sidebar keeps its scroll position, and
 * moves only if the entry of the open page would not be visible.
 */
(function () {
    "use strict";

    var KEY = "laion-fmri-sidebar";
    var box = document.querySelector(".sidebar-scroll");
    if (!box) { return; }

    var clicked = null;

    // Height of an entry below the top of the sidebar, in pixels.
    function height(link) {
        return link.getBoundingClientRect().top - box.getBoundingClientRect().top;
    }

    function scrollTo(top) {
        box.scrollTo({ top: top, behavior: "instant" });
    }

    function restore() {
        var saved = null;
        try { saved = JSON.parse(sessionStorage.getItem(KEY)); } catch (e) { /* no storage */ }
        if (saved) { scrollTo(saved.top); }

        var link = box.querySelector("li.current-page > a");
        if (!link) { return; }
        if (saved && saved.clicked && saved.clicked.path === location.pathname) {
            scrollTo(box.scrollTop + height(link) - saved.clicked.height);
        } else if (height(link) < 0 || height(link) + link.offsetHeight > box.clientHeight) {
            scrollTo(box.scrollTop + height(link) - box.clientHeight / 2);
        }
    }

    box.addEventListener("click", function (event) {
        var link = event.target.closest("a[href]");
        if (!link || event.ctrlKey || event.metaKey || event.shiftKey) { return; }
        clicked = { path: link.pathname, height: height(link) };
    });

    window.addEventListener("pagehide", function () {
        try {
            sessionStorage.setItem(KEY, JSON.stringify({ top: box.scrollTop, clicked: clicked }));
        } catch (e) { /* no storage */ }
        clicked = null;
    });

    restore();
})();
