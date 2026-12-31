/* Full-screen view of the projector pictures (experimental_design.rst).
 *
 * A click on a small picture opens it on the gray it was shown on
 * (data-gray of its link). Arrow buttons and arrow keys go to the next
 * picture, Escape closes. Without JavaScript the links open the picture.
 */
(function () {
    "use strict";

    var links = Array.prototype.slice.call(document.querySelectorAll(".pj-pair a"));
    if (!links.length) { return; }

    var current = 0;
    var view = document.createElement("div");
    view.className = "pj-view";
    view.hidden = true;
    view.setAttribute("role", "dialog");
    view.setAttribute("aria-modal", "true");
    view.setAttribute("aria-label", "Picture in full screen");
    var img = document.createElement("img");
    var text = document.createElement("p");
    text.setAttribute("aria-live", "polite");
    view.appendChild(img);
    view.appendChild(text);

    function button(name, label, sign, action) {
        var b = document.createElement("button");
        b.type = "button";
        b.className = name;
        b.setAttribute("aria-label", label);
        b.textContent = sign;
        b.addEventListener("click", action);
        view.appendChild(b);
        return b;
    }

    function show(i) {
        current = (i + links.length) % links.length;
        var small = links[current].querySelector("img");
        img.src = links[current].href;
        img.alt = small.alt;
        text.textContent = small.alt + " (" + (current + 1) + " of " + links.length + ")";
        view.style.background = links[current].dataset.gray;
    }

    function close() {
        if (view.hidden) { return; }
        view.hidden = true;
        document.documentElement.style.overflow = "";
        if (document.fullscreenElement === view) { document.exitFullscreen(); }
        links[current].focus();
    }

    var buttons = [
        button("pj-prev", "Previous picture", "\u2039", function () { show(current - 1); }),
        button("pj-next", "Next picture", "\u203a", function () { show(current + 1); }),
        button("pj-close", "Close", "\u00d7", close)
    ];
    document.body.appendChild(view);

    links.forEach(function (link, i) {
        link.addEventListener("click", function (event) {
            if (event.ctrlKey || event.metaKey || event.shiftKey) { return; }
            event.preventDefault();
            show(i);
            view.hidden = false;
            document.documentElement.style.overflow = "hidden";
            buttons[1].focus();
            // Where full screen is not available, the view fills the window.
            if (view.requestFullscreen) { view.requestFullscreen().catch(function () {}); }
        });
    });

    document.addEventListener("fullscreenchange", function () {
        if (!document.fullscreenElement) { close(); }
    });

    // Capture, so that the arrow keys do not also change the page of the docs.
    document.addEventListener("keydown", function (event) {
        if (view.hidden) { return; }
        if (event.key === "ArrowLeft") {
            show(current - 1);
        } else if (event.key === "ArrowRight") {
            show(current + 1);
        } else if (event.key === "Escape") {
            close();
        } else if (event.key === "Tab") {
            var n = buttons.indexOf(document.activeElement) + (event.shiftKey ? -1 : 1);
            buttons[(n + buttons.length) % buttons.length].focus();
        } else {
            return;
        }
        event.preventDefault();
        event.stopPropagation();
    }, true);
})();
