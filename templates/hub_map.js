/* The front page map. Every day word is worked out here in Eastern time; the
   build only supplies dates. Without JavaScript the town cards below stand. */
(function () {
    var DATA = JSON.parse(document.getElementById("map-data").textContent);
    var box = document.getElementById("mapbox"), svg = box.querySelector("svg"), pins = document.getElementById("pins"),
        row = document.getElementById("towns-row"), found = document.getElementById("found"),
        back = document.getElementById("map-back"), near = document.getElementById("near"), whenBar = document.getElementById("when");
    var today = LSDates.iso(new Date()), calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    var view = DATA.view.slice(), area = null, town = null, you = null, limit = 8, frame = 0;

    function plus(iso, n) { var d = new Date(iso + "T12:00:00Z"); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); }
    var wk = LSDates.weekend(today);
    var SPANS = { today: [today, today, "today"], tomorrow: [plus(today, 1), plus(today, 1), "tomorrow"],
                  weekend: [wk[0] < today ? today : wk[0], wk[1], "this weekend"], week: [today, plus(today, 6), "in the next 7 days"] };
    var dow = LSDates.dow(today), when = dow >= 1 && dow <= 3 ? "week" : "weekend";

    function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
    function inSpan(e) { var s = SPANS[when]; return e.d <= s[1] && e.e >= s[0]; }
    function minutes(h) { var m = /(\d+)(?::(\d+))?\s*(am|pm)/i.exec(h || ""); return m ? (m[1] % 12 + (/pm/i.test(m[3]) ? 12 : 0)) * 60 + (+m[2] || 0) : 1500; }
    function order(a, b) {
        var s = SPANS[when][0], ra = a.d < s, rb = b.d < s;   /* long runs after the one-day events */
        return ra - rb || (a.d < b.d ? -1 : a.d > b.d ? 1 : minutes(a.h) - minutes(b.h));
    }
    function picked(a) { return a.events.filter(inSpan).map(function (e) { e.a = a; return e; }).sort(order); }
    function plural(n) { return n + (n === 1 ? " event" : " events"); }

    /* ---- the picture ---- */
    function place(p) { return [(p[0] - view[0]) / view[2] * box.clientWidth, (p[1] - view[1]) / view[3] * box.clientHeight]; }
    function set(el, xy) { el.style.left = xy[0] + "px"; el.style.top = xy[1] + "px"; }

    /* move area pins that cover each other just far enough apart */
    function apart(spots) {
        for (var k = 0; k < 40; k++) spots.forEach(function (a, i) {
            spots.slice(i + 1).forEach(function (b) {
                var ox = (a.w + b.w) / 2 + 4 - Math.abs(a.x - b.x), oy = (a.h + b.h) / 2 + 4 - Math.abs(a.y - b.y);
                if (ox <= 0 || oy <= 0) return;
                var key = ox < oy ? "x" : "y", by = Math.min(ox, oy) / 2 * (a[key] < b[key] ? 1 : -1);
                a[key] -= by; b[key] += by;
            });
            a.x = Math.max(a.w / 2 + 4, Math.min(box.clientWidth - a.w / 2 - 4, a.x));
            a.y = Math.max(a.h / 2 + 6, Math.min(box.clientHeight - a.h / 2 - 6, a.y));
        });
        spots.forEach(function (s) { set(s.b, [s.x, s.y]); });
    }

    function drawPins() {
        pins.innerHTML = "";
        if (!area) {
            var spots = [];
            DATA.areas.forEach(function (a) {
                var n = picked(a).length, b = document.createElement("button"), at = place(a.at);
                /* an area beyond the first view waits at the map's edge */
                if (a.edge) at = [Math.max(80, Math.min(box.clientWidth - 80, at[0])), Math.max(54, Math.min(box.clientHeight - 62, at[1]))];
                b.className = "pin pin-area"; b.type = "button";
                b.setAttribute("aria-label", a.name + ", " + plural(n) + " " + SPANS[when][2]);
                b.innerHTML = "<b>" + n + "</b><span>" + esc(a.name) + (a.edge ? " \u2193" : "") + "</span>";
                b.onclick = function () { open(a); };
                set(b, at); pins.appendChild(b); spots.push({ b: b, x: at[0], y: at[1], w: b.offsetWidth, h: b.offsetHeight });
            });
            apart(spots);
        } else {
            var counts = {}; picked(area).forEach(function (e) { counts[e.n] = (counts[e.n] || 0) + 1; });
            var dots = area.towns.map(function (t) { var xy = place(t.p); return { t: t, n: counts[t.n] || 0, x: xy[0], y: xy[1] }; });
            /* nudge touching pins apart so each can be tapped */
            for (var k = 0; k < 60; k++) dots.forEach(function (a, i) {
                dots.slice(i + 1).forEach(function (b) {
                    var need = (a.n ? 19 : 9) + (b.n ? 19 : 9), dx = b.x - a.x || .1, dy = b.y - a.y || .1, d = Math.sqrt(dx * dx + dy * dy);
                    if (d < need) { var m = (need - d) / 2 / d; a.x -= dx * m; a.y -= dy * m; b.x += dx * m; b.y += dy * m; }
                });
            });
            dots.sort(function (a, b) { return b.n - a.n; });
            var taken = dots.map(function (d) { var r = d.n ? 18 : 8; return [d.x - r, d.y - r, d.x + r, d.y + r]; });
            taken.push([0, 0, box.clientWidth, 54]);
            dots.forEach(function (d, i) {
                var b = document.createElement("button"), r = d.n ? 20 : 10, w = d.t.n.length * 7.4 + 4;
                b.className = "pin pin-town"; b.type = "button"; b.setAttribute("data-n", d.n);
                b.setAttribute("aria-pressed", town === d.t.n); b.setAttribute("aria-label", d.t.n + ", " + plural(d.n));
                b.innerHTML = "<b>" + d.n + "</b>"; b.onclick = function () { choose(d.t.n); };
                [[d.x + r, d.y - 8], [d.x - r - w, d.y - 8], [d.x - w / 2, d.y - r - 16], [d.x - w / 2, d.y + r]].some(function (at) {
                    var q = [at[0], at[1], at[0] + w, at[1] + 16];
                    if (q[0] < 4 || q[2] > box.clientWidth - 4 || q[3] > box.clientHeight - 4) return false;
                    if (taken.some(function (o) { return q[0] < o[2] && q[2] > o[0] && q[1] < o[3] && q[3] > o[1]; })) return false;
                    taken.push(q);
                    var s = document.createElement("span"); s.textContent = d.t.n;
                    s.style.left = "calc(50% + " + (at[0] - d.x) + "px)"; s.style.top = "calc(50% + " + (at[1] - d.y) + "px)";
                    b.appendChild(s); return true;
                });
                set(b, [d.x, d.y]); pins.appendChild(b);
            });
        }
        if (you) { var y = document.createElement("i"); y.className = "you"; y.title = "You are here"; set(y, place(you)); pins.appendChild(y); }
    }

    function go(to) {
        cancelAnimationFrame(frame);
        var from = view.slice(), t0 = performance.now();
        function done() { view = to.slice(); svg.setAttribute("viewBox", view.join(" ")); drawPins(); }
        if (calm || document.hidden || from.join() === to.join()) return done();
        pins.innerHTML = "";
        (function step(t) {
            var k = Math.min(1, Math.max(0, (t - t0) / 420)), s = k * k * (3 - 2 * k);
            view = from.map(function (v, i) { return v + (to[i] - v) * s; });
            svg.setAttribute("viewBox", view.join(" "));
            if (k < 1) frame = requestAnimationFrame(step); else done();
        })(t0);
    }

    /* ---- the list ---- */
    function day(e) { return e.d < SPANS[when][0] ? "Now" : e.d === today ? "Today" : LSDates.short(e.d); }
    function draw() {
        whenBar.querySelectorAll("button").forEach(function (b) { b.setAttribute("aria-pressed", b.value === when); });
        svg.querySelectorAll(".m-area").forEach(function (p) { p.classList.toggle("on", !!area && p.id === "a-" + area.slug); });
        box.classList.toggle("zoomed", !!area); back.hidden = !area;
        var list = [], mixed = !area;
        if (area) list = picked(area).filter(function (e) { return !town || e.n === town; });
        else DATA.areas.forEach(function (a) { list = list.concat(picked(a)); });
        var total = list.length, show;
        if (mixed && limit === 8) {     /* a few from each area rather than one town's library day */
            var piles = DATA.areas.map(picked), one = []; show = [];
            for (var i = 0; one.length < limit && i < 40; i++) piles.forEach(function (p) { if (p[i] && one.length < 9) one.push(p[i]); });
            show = one.sort(order);
        } else show = list.sort(order).slice(0, limit);
        row.innerHTML = "";
        if (area) {
            var counts = {}; picked(area).forEach(function (e) { counts[e.n] = (counts[e.n] || 0) + 1; });
            [null].concat(Object.keys(counts).sort(function (a, b) { return counts[b] - counts[a]; })).forEach(function (n) {
                if (n === "") return;
                var b = document.createElement("button"); b.type = "button"; b.setAttribute("aria-pressed", town === n);
                b.innerHTML = n ? esc(n) + "<i>" + counts[n] + "</i>" : "All towns"; b.onclick = function () { choose(n, true); };
                row.appendChild(b);
            });
        }
        var name = town || (area ? area.name : "All areas");
        found.innerHTML = '<div class="found-head"><h2>' + esc(name) + '</h2></div><p class="meta found-note" aria-live="polite">'
            + (mixed && total > show.length ? "A few of " + plural(total) : plural(total)) + " " + SPANS[when][2] + "</p>"
            + (show.length ? '<div class="card card-pad">' + show.map(function (e) {
                return '<a class="row" href="/' + e.a.slug + "/events/" + encodeURIComponent(e.s) + '/"><span class="row-time">' + esc(day(e))
                    + '</span><span class="row-body"><span class="row-title">' + esc(e.t) + '</span><span class="row-meta">'
                    + esc([e.h, e.l].filter(Boolean).join(" \u00b7 ")) + "</span></span></a>";
            }).join("") + "</div>" : '<div class="empty"><strong>Nothing listed ' + SPANS[when][2] + "</strong>Try the next 7 days, or another town.</div>");
        if (total > show.length) {
            var m = document.createElement("button"); m.type = "button"; m.className = "btn found-more";
            m.textContent = "Show more"; m.onclick = function () { limit += 20; draw(); }; found.appendChild(m);
        }
        if (area) found.insertAdjacentHTML("beforeend", '<p class="found-links"><a class="btn btn-primary btn-sm" href="/' + area.slug + '/">Open the '
            + esc(area.name) + ' page &rarr;</a></p>');
    }
    function open(a) { area = a; town = null; limit = 8; draw(); go(a.view); }
    function choose(n, fromRow) { town = town === n && !fromRow ? null : n; limit = 8; draw(); drawPins(); }

    back.onclick = function () { area = town = null; limit = 8; draw(); go(DATA.view); };
    whenBar.onclick = function (ev) { var b = ev.target.closest("button"); if (!b) return; when = b.value; limit = 8; draw(); drawPins(); };
    DATA.areas.forEach(function (a) { document.getElementById("a-" + a.slug).addEventListener("click", function () { if (area !== a) open(a); }); });
    if (navigator.geolocation) near.hidden = false;
    near.onclick = function () {
        near.textContent = "Finding you\u2026";
        navigator.geolocation.getCurrentPosition(function (pos) {
            var la = pos.coords.latitude, ln = pos.coords.longitude, best = null;
            DATA.areas.forEach(function (a) { a.towns.forEach(function (t) {
                var dx = (ln - t.lng) * 52.9, dy = (la - t.lat) * 69, d = Math.sqrt(dx * dx + dy * dy);
                if (!best || d < best.d) best = { d: d, a: a, t: t };
            }); });
            if (best.d > 12) { near.textContent = "No towns near you yet"; return; }
            near.textContent = "Near me";
            var o = best.t; you = [o.p[0] + (ln - o.lng) * 765.5, o.p[1] - (la - o.lat) * 1000];
            open(best.a);
        }, function () { near.textContent = "Location is off"; }, { timeout: 8000, maximumAge: 600000 });
    };
    var wide = box.clientWidth;
    addEventListener("resize", function () { if (box.clientWidth !== wide) { wide = box.clientWidth; drawPins(); } });
    draw(); drawPins();
})();
