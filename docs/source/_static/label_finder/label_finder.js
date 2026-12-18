/* LAION-fMRI label finder.
 *
 * A search box over the label dictionary and its categories, ported from
 * the search box of the first rating study. Two panes: labels and
 * categories that match the typed text by spelling (prefix, word start,
 * part of a word, small typos) and labels related in meaning to the best
 * spelling match (precomputed neighbors, or the labels of a category).
 * Clicking a label shows its categories, word sources, number of images and
 * the line of code that finds its images. Clicking a category shows its
 * labels and the line of code that finds the images of all of them.
 *
 * The data (label_finder_data.js) is loaded on first use.
 */
(function () {
    "use strict";

    var MAX = 12;
    var DATA = null;      // window.LaionLabelFinderData once loaded
    // Rows: labels first (index < NL), then categories (index NL + c).
    // [name, natural images, alias, abstract images, is category, sort count]
    var DICT = [];
    var NL = 0;           // number of labels
    var LOWER = {};       // lower-case label -> index
    var CATEGORY_SET = {};  // category name -> row index

    // Example words of the search box, new on every page load: on one load
    // in three the favorite trio, otherwise three words drawn from FUNNY.
    // All are labels with natural images.
    var FAVORITE = ["flamingo", "garden gnome", "rubber duck"];
    var FUNNY = ["kazoo", "platypus", "flamingo", "garden gnome",
        "rubber duck", "disco ball", "unicorn", "sloth", "llama", "alpaca",
        "walrus", "yo-yo", "sombrero", "mustache", "top hat", "onesie",
        "trampoline", "igloo", "scarecrow", "marshmallow", "pretzel",
        "pickle", "bagpipe", "ukulele", "hedgehog", "dinosaur", "pirate",
        "mermaid", "octopus", "hammock"];

    function pick(list, n) {
        var copy = list.slice(), out = [];
        while (out.length < n && copy.length) {
            out.push(copy.splice(Math.floor(Math.random() * copy.length), 1)[0]);
        }
        return out;
    }

    function examplePlaceholder() {
        var words = Math.random() < 1 / 3 ? FAVORITE : pick(FUNNY, 3);
        return "Type a word, for example " + words[0] + ", " + words[1] +
            " or " + words[2];
    }

    function norm(s) {
        return String(s || "").toLowerCase().trim().replace(/\s+/g, " ");
    }

    // Damerau-Levenshtein, capped at maxDist (maxDist + 1 once it is
    // certain the distance is larger).
    function editDistance(a, b, maxDist) {
        var la = a.length, lb = b.length;
        if (Math.abs(la - lb) > maxDist) return maxDist + 1;
        var prevPrev = [], prev = [], cur = [];
        for (var j = 0; j <= lb; j++) prev[j] = j;
        for (var i = 1; i <= la; i++) {
            cur = [i];
            var rowMin = i;
            for (var k = 1; k <= lb; k++) {
                var cost = a.charAt(i - 1) === b.charAt(k - 1) ? 0 : 1;
                var v = Math.min(prev[k] + 1, cur[k - 1] + 1, prev[k - 1] + cost);
                if (i > 1 && k > 1 && a.charAt(i - 1) === b.charAt(k - 2) &&
                        a.charAt(i - 2) === b.charAt(k - 1)) {
                    v = Math.min(v, prevPrev[k - 2] + 1);
                }
                cur[k] = v;
                if (v < rowMin) rowMin = v;
            }
            if (rowMin > maxDist) return maxDist + 1;
            prevPrev = prev;
            prev = cur;
        }
        return prev[lb];
    }

    // Spelling pane. Tiers: 0 exact label; 1 the head word of a label with
    // a meaning in brackets, the original word of a renamed label, or the
    // singular of a plural; 2 prefix; 3 word start; 4 part of a word;
    // 5 small typos. Within a tier, labels on more images come first.
    function rankSpelling(q) {
        q = norm(q);
        if (!q) return { items: [], split: 0 };
        var sing = [];
        if (q.length > 4 && q.slice(-3) === "ies") sing.push(q.slice(0, -3) + "y");
        if (q.length > 4 && q.slice(-3) === "ves") { sing.push(q.slice(0, -3) + "f"); sing.push(q.slice(0, -3) + "fe"); }
        if (q.length > 3 && q.slice(-2) === "es") sing.push(q.slice(0, -2));
        if (q.length > 2 && q.charAt(q.length - 1) === "s" && q.slice(-2) !== "ss") sing.push(q.slice(0, -1));
        var tiers = [[], [], [], [], [], []];
        var d, low, head, alias, tier;
        for (d = 0; d < DICT.length; d++) {
            low = DICT[d][0].toLowerCase();
            head = low.split(" (")[0];
            alias = DICT[d][2];
            tier = -1;
            if (low === q) tier = 0;
            else if (head === q || (alias && alias === q)) tier = 1;
            else if (sing.length && (sing.indexOf(low) !== -1 || sing.indexOf(head) !== -1 ||
                     (alias && sing.indexOf(alias) !== -1))) tier = 1;
            else if (low.indexOf(q) === 0) tier = 2;
            else if (low.indexOf(" " + q) !== -1 || low.indexOf("(" + q) !== -1) tier = 3;
            else if (low.indexOf(q) !== -1) tier = 4;
            if (alias && tier !== 0 && tier !== 1) {
                var aTier = -1;
                if (alias.indexOf(q) === 0) aTier = 3;
                else if (alias.indexOf(" " + q) !== -1) aTier = 4;
                if (aTier >= 0 && (tier < 0 || aTier < tier)) tier = aTier;
            }
            if (tier >= 0) tiers[tier].push(d);
        }
        var found = tiers[0].length + tiers[1].length + tiers[2].length +
                    tiers[3].length + tiers[4].length;
        if (q.length >= 4 && found < MAX) {
            var seen = {};
            for (var t = 0; t < 5; t++) tiers[t].forEach(function (x) { seen[x] = true; });
            for (d = 0; d < DICT.length; d++) {
                if (seen[d]) continue;
                low = DICT[d][0].toLowerCase();
                head = low.split(" (")[0];
                alias = DICT[d][2];
                if (editDistance(q, low, 2) <= 2 ||
                        (head !== low && editDistance(q, head, 2) <= 2) ||
                        (alias && editDistance(q, alias, 2) <= 2)) {
                    tiers[5].push(d);
                }
            }
        }
        var items = [], split = 0;
        tiers.forEach(function (list, t) {
            // More images first. A category sorts with the label of the
            // same name and comes right after it.
            list.sort(function (a, b) {
                if (DICT[b][5] !== DICT[a][5]) return DICT[b][5] - DICT[a][5];
                if (DICT[a][0] !== DICT[b][0]) return DICT[a][0] < DICT[b][0] ? -1 : 1;
                return DICT[a][4] ? 1 : -1;
            });
            list.forEach(function (x) {
                if (items.length < MAX && items.indexOf(x) === -1) items.push(x);
            });
            if (t === 2) split = items.length;
        });
        // A compound that matches nothing as a whole retries its words,
        // the last word first.
        if (!items.length && q.indexOf(" ") !== -1) {
            var parts = q.split(" ").filter(function (w) { return w.length >= 3; });
            var weak = null;
            for (var w = parts.length - 1; w >= 0; w--) {
                var sub = rankSpelling(parts[w]);
                if (sub.items.length && sub.split > 0) return sub;
                if (sub.items.length && !weak) weak = sub;
            }
            if (weak) return weak;
        }
        return { items: items, split: split };
    }

    // Meaning pane: the labels of the best spelling match if that is a
    // category (more images first), else neighbors of the best one or two
    // labels among the spelling matches.
    function rankMeaning(spelling) {
        var shown = {};
        spelling.forEach(function (x) { shown[x] = true; });
        var items = [], split = 0;
        if (spelling.length && DICT[spelling[0]][4]) {
            var members = DATA.category_info[spelling[0] - NL][3].slice();
            members.sort(function (a, b) { return DICT[b][1] - DICT[a][1]; });
            members.forEach(function (x) {
                if (!shown[x] && items.length < MAX) items.push(x);
            });
            return { items: items, split: 0 };
        }
        var labels = spelling.filter(function (x) { return x < NL; });
        for (var a = 0; a < Math.min(labels.length, 2); a++) {
            var nb = DATA.sem[labels[a]] || [];
            for (var n = 0; n < nb.length; n++) {
                if (shown[nb[n]] || items.indexOf(nb[n]) !== -1) continue;
                items.push(nb[n]);
                if (items.length >= MAX) return { items: items, split: a === 0 ? items.length : split };
            }
            if (a === 0) split = items.length;
            if (a === 0 && items.length >= 4) break;
        }
        return { items: items, split: split };
    }

    // Hand-made redirects for words that are not labels ("chinese" leads to
    // the writing labels). Exact match, or a prefix from 3 letters when the
    // typed text is not itself a label.
    function redirects(q, spelling) {
        if (!q) return [];
        var shown = {};
        spelling.forEach(function (x) { shown[x] = true; });
        var prefixOk = q.length >= 3 && !(q in LOWER);
        var items = [];
        Object.keys(DATA.redirects).forEach(function (trigger) {
            if (trigger === q || (prefixOk && trigger.indexOf(q) === 0)) {
                DATA.redirects[trigger].forEach(function (x) {
                    if (!shown[x] && items.indexOf(x) === -1 && items.length < MAX) items.push(x);
                });
            }
        });
        return items;
    }

    // English words that are not labels -> closest labels (only if the
    // data file carries the map).
    function wordMap(q, spelling) {
        if (!q || !DATA.oov) return [];
        var idx = DATA.oov[q];
        if (!idx && q.length > 3 && q.charAt(q.length - 1) === "s") {
            idx = DATA.oov[q.slice(0, -1)] || DATA.oov[q.replace(/es$/, "")];
        }
        if (!idx && q.indexOf(" ") !== -1) {
            var parts = q.split(" ");
            for (var w = parts.length - 1; w >= 0 && !idx; w--) {
                if (parts[w].length >= 3) idx = DATA.oov[parts[w]];
            }
        }
        if (!idx) return [];
        var shown = {};
        spelling.forEach(function (x) { shown[x] = true; });
        return idx.filter(function (x) { return !shown[x]; }).slice(0, MAX);
    }

    function el(tag, cls, text) {
        var e = document.createElement(tag);
        if (cls) e.className = cls;
        if (text != null) e.textContent = text;
        return e;
    }

    function pyString(s) {
        return '"' + String(s).replace(/\\/g, "\\\\").replace(/"/g, '\\"') + '"';
    }

    function build(root) {
        var input = el("input", "lf-finder-input");
        input.type = "search";
        input.setAttribute("autocomplete", "off");
        input.setAttribute("spellcheck", "false");
        input.setAttribute("aria-label", "Search the label dictionary");
        input.placeholder = examplePlaceholder();
        var status = el("div", "lf-finder-status");
        status.setAttribute("aria-live", "polite");
        var panes = el("div", "lf-finder-panes");
        var lists = [], heads = [];
        ["Spelling", "Related meaning"].forEach(function (title) {
            var pane = el("div", "lf-finder-pane");
            var head = el("div", "lf-finder-head", title);
            var list = el("ul", "lf-finder-list");
            pane.appendChild(head);
            pane.appendChild(list);
            panes.appendChild(pane);
            lists.push(list);
            heads.push(head);
        });
        var detail = el("div", "lf-finder-detail");
        detail.hidden = true;
        panes.hidden = true;
        root.innerHTML = "";
        root.appendChild(input);
        root.appendChild(status);
        root.appendChild(panes);
        root.appendChild(detail);

        function fill(list, items, split) {
            list.innerHTML = "";
            items.forEach(function (x, r) {
                var li = el("li", "lf-finder-item" + (r === split && r > 0 ? " lf-finder-gap" : ""));
                var row = DICT[x];
                var onlyAbstract = !row[4] && row[1] === 0 && row[3] > 0;
                var b = el("button", "lf-finder-pick" + (row[4] ? " lf-finder-cat" : ""));
                b.type = "button";
                b.setAttribute("data-idx", x);
                var name = el("span", "lf-finder-label", row[0]);
                if (row[4]) name.appendChild(el("span", "lf-finder-tag", "category"));
                else if (onlyAbstract) name.appendChild(el("span", "lf-finder-tag", "abstract"));
                b.appendChild(name);
                var n = onlyAbstract ? row[3] : row[1];
                b.appendChild(el("span", "lf-finder-count", String(n)));
                b.title = (row[4] ? "category, " : "") + n +
                    (onlyAbstract ? " abstract images" : " images");
                li.appendChild(b);
                list.appendChild(li);
            });
            if (!items.length) list.appendChild(el("li", "lf-finder-none", "nothing"));
        }

        function codeLines(lines) {
            lines.forEach(function (line) {
                var wrap = el("div", "lf-finder-codeline");
                var code = el("code", "lf-finder-code", line);
                var copy = el("button", "lf-finder-copy", "Copy");
                copy.type = "button";
                copy.addEventListener("click", function () {
                    var done = function () {
                        copy.textContent = "Copied";
                        setTimeout(function () { copy.textContent = "Copy"; }, 1200);
                    };
                    if (navigator.clipboard && navigator.clipboard.writeText) {
                        navigator.clipboard.writeText(line).then(done, function () {});
                    }
                });
                wrap.appendChild(code);
                wrap.appendChild(copy);
                detail.appendChild(wrap);
            });
        }

        function showCategory(x) {
            var row = DICT[x];
            var info = DATA.category_info[x - NL];
            var name = el("div", "lf-finder-name", row[0]);
            name.appendChild(el("span", "lf-finder-tag", "category"));
            detail.appendChild(name);
            var meta = el("dl", "lf-finder-meta");
            function add(k, v) {
                meta.appendChild(el("dt", null, k));
                meta.appendChild(el("dd", null, v));
            }
            add("Labels", String(info[0]));
            add("Images", String(info[1]));
            if (info[2]) add("Abstract images", String(info[2]));
            detail.appendChild(meta);
            var lines = [];
            if (info[1] || !info[2]) lines.push("labels.images_with(category=" + pyString(row[0]) + ")");
            if (info[2]) lines.push("labels.images_with(category=" + pyString(row[0]) + ', abstract="only")');
            codeLines(lines);
            detail.appendChild(el("div", "lf-finder-subhead", "Labels in this category"));
            var box = el("div", "lf-finder-members");
            info[3].forEach(function (m) {
                var b = el("button", "lf-finder-member", DICT[m][0]);
                b.type = "button";
                b.setAttribute("data-idx", m);
                box.appendChild(b);
            });
            detail.appendChild(box);
            detail.hidden = false;
        }

        function render() {
            if (!DATA) return;
            var q = norm(input.value);
            detail.hidden = true;
            if (!q) { panes.hidden = true; status.textContent = ""; return; }
            var sp = rankSpelling(q);
            var other = redirects(q, sp.items), source = "redirect";
            if (!other.length) { other = wordMap(q, sp.items); source = "map"; }
            var me = { items: other, split: 0 };
            if (!other.length) { me = rankMeaning(sp.items); source = "sem"; }
            fill(lists[0], sp.items, sp.split);
            fill(lists[1], me.items, source === "sem" ? me.split : 0);
            panes.hidden = false;
            status.textContent = sp.items.length || me.items.length ? ""
                : "No label matches. Try another word.";
        }

        function show(x) {
            var row = DICT[x];
            var name = row[0];
            detail.innerHTML = "";
            if (row[4]) { showCategory(x); return; }
            detail.appendChild(el("div", "lf-finder-name", name));
            var meta = el("dl", "lf-finder-meta");
            function add(k, v) {
                meta.appendChild(el("dt", null, k));
                meta.appendChild(el("dd", null, v));
            }
            add("Categories", (DATA.labels[x][3] || []).map(function (c) {
                return DATA.categories[c];
            }).join(", ") || "none");
            add("Word sources", (DATA.labels[x][4] || []).map(function (s) {
                return DATA.sources[s];
            }).join(", "));
            add("Images", String(row[1]));
            if (row[3]) add("Abstract images", String(row[3]));
            detail.appendChild(meta);
            var lines = [];
            if (row[1] || !row[3]) lines.push("labels.images_with(" + pyString(name) + ")");
            if (row[3]) lines.push("labels.images_with(" + pyString(name) + ', abstract="only")');
            if (name in CATEGORY_SET) lines.push("labels.images_with(category=" + pyString(name) + ")");
            codeLines(lines);
            detail.hidden = false;
        }

        panes.addEventListener("click", function (e) {
            var b = e.target.closest && e.target.closest(".lf-finder-pick");
            if (!b) return;
            Array.prototype.forEach.call(panes.querySelectorAll(".lf-finder-on"),
                function (o) { o.classList.remove("lf-finder-on"); });
            b.classList.add("lf-finder-on");
            show(parseInt(b.getAttribute("data-idx"), 10));
        });

        detail.addEventListener("click", function (e) {
            var b = e.target.closest && e.target.closest(".lf-finder-member");
            if (!b) return;
            Array.prototype.forEach.call(panes.querySelectorAll(".lf-finder-on"),
                function (o) { o.classList.remove("lf-finder-on"); });
            show(parseInt(b.getAttribute("data-idx"), 10));
        });

        // Keyboard: arrows move through a pane, left and right switch
        // panes, Enter shows the label, Escape goes back to the box.
        function picks(p) { return lists[p].querySelectorAll(".lf-finder-pick"); }
        input.addEventListener("keydown", function (e) {
            if (e.key === "ArrowDown") {
                var p = picks(0).length ? 0 : 1;
                if (picks(p).length) { e.preventDefault(); picks(p)[0].focus(); }
            }
        });
        panes.addEventListener("keydown", function (e) {
            var b = e.target.closest && e.target.closest(".lf-finder-pick");
            if (!b) return;
            var p = lists[0].contains(b) ? 0 : 1;
            var all = Array.prototype.slice.call(picks(p));
            var r = all.indexOf(b);
            var next = null;
            if (e.key === "ArrowDown") next = all[r + 1];
            else if (e.key === "ArrowUp") next = r > 0 ? all[r - 1] : input;
            else if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
                var o = Array.prototype.slice.call(picks(1 - p));
                next = o[Math.min(r, o.length - 1)];
            } else if (e.key === "Escape") next = input;
            if (next) { e.preventDefault(); next.focus(); }
        });

        input.addEventListener("input", render);
        return { input: input, status: status, render: render };
    }

    function prepare() {
        DATA = window.LaionLabelFinderData;
        DICT = DATA.labels.map(function (r) {
            return [r[0], r[1], r[2] || null, r[5] || 0, false, r[1]];
        });
        NL = DICT.length;
        DICT.forEach(function (r, i) { LOWER[r[0].toLowerCase()] = i; });
        DATA.categories.forEach(function (c, i) {
            var info = DATA.category_info[i];
            var same = LOWER[c.toLowerCase()];
            CATEGORY_SET[c] = NL + i;
            DICT.push([c, info[1], null, info[2], true,
                       same === undefined ? info[1] : DICT[same][1]]);
        });
    }

    function load(ui) {
        if (DATA || load.started) return;
        load.started = true;
        ui.status.textContent = "Loading the dictionary…";
        var base = document.documentElement.getAttribute("data-content_root") || "";
        var s = document.createElement("script");
        s.src = base + "_static/label_finder/label_finder_data.js";
        s.onload = function () {
            prepare();
            ui.status.textContent = "";
            ui.render();
        };
        s.onerror = function () {
            ui.status.textContent = "The dictionary could not be loaded.";
        };
        document.head.appendChild(s);
    }

    function init() {
        var root = document.getElementById("lf-label-finder");
        if (!root) return;
        var ui = build(root);
        ui.input.addEventListener("focus", function () { load(ui); });
        ui.input.addEventListener("input", function () { load(ui); });
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
