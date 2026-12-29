"""What "today" means, decided when the page is read and not when it is built.

The site is rebuilt once a day, hours after midnight, so any "today" written
at build time is wrong for part of every day: yesterday's events sat under
"Happening today" until the next build. This module holds the one copy of the
browser's date rules, always in Eastern time whatever the visitor's own clock
zone is.

* DATES_JS: pure functions (no DOM), inlined into the town app and every page
  that groups events by day. Run under Node by tests/test_livedates.py.
* day_groups_script(): for static pages. Markup it expects: a wrapper with
  `data-day="YYYY-MM-DD"` around each day's heading (its first child) and
  <ul>; an <li data-end="YYYY-MM-DD"> for a run still open after that day.
  Days that are over are taken off the page; a run still open moves to today.
  Without JavaScript the page is the full list under plain dates.
"""

DATES_JS = r"""
var LSDates = (function () {
    var fmt = new Intl.DateTimeFormat("en-US", {
        timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit" });
    var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

    // Eastern calendar date, YYYY-MM-DD, of a Date or a millisecond stamp.
    function iso(when) {
        var p = {};
        fmt.formatToParts(when).forEach(function (x) { p[x.type] = x.value; });
        return p.year + "-" + p.month + "-" + p.day;
    }
    function utc(day) { var b = day.split("-"); return Date.UTC(+b[0], b[1] - 1, +b[2]); }
    function add(day, n) { return new Date(utc(day) + n * 86400000).toISOString().slice(0, 10); }
    function between(a, b) { return Math.round((utc(b) - utc(a)) / 86400000); }
    function dow(day) { return new Date(utc(day)).getUTCDay(); }          // 0 Sunday
    function label(day, opts) {
        opts.timeZone = "UTC";
        return new Date(utc(day)).toLocaleDateString("en-US", opts);
    }
    function short(day) { var b = day.split("-"); return MONTHS[b[1] - 1] + " " + (+b[2]); }

    // Friday to Sunday: the weekend ahead, or what is left of this one.
    function weekend(today) {
        var d = dow(today);
        if (d === 0) return [today, today];
        return d >= 5 ? [today, add(today, 7 - d)] : [add(today, 5 - d), add(today, 7 - d)];
    }

    // Which date filter a day belongs to.
    function category(start, today) {
        var n = between(today, start);
        return n <= 0 ? "today" : n === 1 ? "tomorrow" : n < 7 ? "this_week"
             : n < 14 ? "next_week" : "later";
    }

    // Re-file the build's events for `today`: finished ones go, a run that has
    // opened since the build becomes "Now through ...", the rest get the right
    // day bucket. Undated events are left as they are.
    function refile(events, today) {
        return events.filter(function (e) {
            if (!e || typeof e._sort_date !== "number" || e._sort_date >= 9e9) return true;
            e.day = iso(e._sort_date * 1000);
            var end = e.end_iso || e.day;
            if (end < today) return false;
            e.ongoing = e.day < today;
            if (e.ongoing) e.date = "Now through " + short(end);
            e.date_category = category(e.day, today);
            return true;
        });
    }
    return { iso: iso, add: add, dow: dow, label: label, short: short,
             weekend: weekend, category: category, refile: refile };
})();
"""

_DAY_GROUPS_JS = r"""
(function () {
    var today = LSDates.iso(new Date()), groups = [], open = [];
    var all = Array.prototype.slice.call(document.querySelectorAll("[data-day]"));
    if (!all.length || all[0].getAttribute("data-day") >= today) return;
    all.forEach(function (g) {
        if (g.getAttribute("data-day") >= today) { groups.push(g); return; }
        Array.prototype.forEach.call(g.querySelectorAll("li[data-end]"), function (li) {
            if (li.getAttribute("data-end") >= today) open.push(li);
        });
    });
    var parent = all[0].parentNode, first = groups[0], old = all.filter(function (g) { return groups.indexOf(g) < 0; });
    if (open.length) {
        if (!first || first.getAttribute("data-day") !== today) {
            var made = old[0].cloneNode(true);
            made.setAttribute("data-day", today);
            made.querySelector("ul").innerHTML = "";
            made.firstElementChild.textContent =
                LSDates.label(today, { weekday: "long", month: "long", day: "numeric" });
            parent.insertBefore(made, all[0]);
            groups.unshift(made); first = made;
        }
        var ul = first.querySelector("ul");
        open.forEach(function (li) { ul.appendChild(li); });
    }
    if (!groups.length) {
        var p = document.createElement("p");
        p.className = "days-over";
        p.textContent = "Everything on this list has passed. The full calendar has what is next.";
        parent.insertBefore(p, all[0]);
    }
    old.forEach(function (g) { g.parentNode.removeChild(g); });

    // Counts written at build time
    var items = groups.reduce(function (xs, g) {
        return xs.concat(Array.prototype.slice.call(g.querySelectorAll("li"))); }, []);
    var n = document.getElementById("day-count");
    if (n) n.textContent = items.length + (items.length === 1 ? " event" : " events") + (items.length ? " left" : "");
    var chips = document.querySelectorAll(".town-chips .chip"), named = [];
    Array.prototype.forEach.call(chips, function (c) {
        var f = c.getAttribute("data-filter"); if (f && f !== "__more") named.push(f); });
    Array.prototype.forEach.call(chips, function (c) {
        var f = c.getAttribute("data-filter");
        var k = items.filter(function (li) {
            var t = li.getAttribute("data-town") || "";
            return t && (!f || (f === "__more" ? named.indexOf(t) < 0 : t === f)); }).length;
        c.textContent = c.textContent.replace(/\(\d+\)/, "(" + k + ")");
        if (f && !k) c.style.display = "none";
    });
})();
"""


def day_groups_script():
    return f'<script>{DATES_JS}{_DAY_GROUPS_JS}</script>'
