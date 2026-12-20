"""The evening snow day run: refresh the page and decide whether to email.

    python -m pipeline.snowday_alert <out dir>

For every area with snow_day.enabled it writes <out>/<slug>/snow-day/index.html.
For every area that also has snow_day.alerts it adds an entry to
<out>/snow_alert.json, which deploy/send_snow_alert.php reads on the server.
An area alerts when any district is at or above snow_day.alert_threshold
(default 30) for the next school morning and that morning is not an early
look. Prints "areas=<n> alerts=<n>" so the workflow can skip the server
when there is nothing to do.
"""
import glob
import html
import json
import os
import sys

from pipeline import menu, snowday

DEFAULT_THRESHOLD = 30


def signup_card(area_config):
    """The 'email me' card for the snow day page. Posts to /snow_alert.php."""
    area_name = html.escape(area_config['name'])
    slug = json.dumps(area_config.get('slug') or area_config.get('id', ''))
    return f"""<div class="alert-signup" id="snow-signup">
<h2>Get the snow day alert</h2>
<p class="fine">One email the evening before, only on nights when a snow day looks possible for {area_name} area schools. No email on quiet nights.</p>
<form id="snow-form"><input type="email" id="snow-email" placeholder="you@example.com" required aria-label="Email address">
<button type="submit">Email me</button></form>
<p class="fine" id="snow-msg" role="status"></p>
</div>
<script>
(function(){{var f=document.getElementById("snow-form");if(!f)return;
f.addEventListener("submit",function(ev){{ev.preventDefault();
var i=document.getElementById("snow-email"),m=document.getElementById("snow-msg"),b=f.querySelector("button");
b.disabled=true;
fetch("/snow_alert.php",{{method:"POST",headers:{{"Content-Type":"application/json"}},
body:JSON.stringify({{email:i.value,area:{slug}}})}})
.then(function(r){{return r.json();}})
.then(function(d){{if(d.success){{f.style.display="none";m.textContent="You are on the list. Every alert has a link to stop them.";}}
else{{m.textContent=d.error||"That did not work. Try again.";b.disabled=false;}}}})
.catch(function(){{m.textContent="That did not work. Try again.";b.disabled=false;}});}});}})();
</script>"""


def should_alert(prediction, threshold=DEFAULT_THRESHOLD):
    if prediction['early']:
        return False
    return any(r['pct'] is not None and r['pct'] >= threshold for r in prediction['districts'])


def email_for(prediction, area_config):
    """(subject, html body). The body carries {{UNSUB}} for the sender to fill."""
    area_name = area_config['name']
    base_url = area_config['meta']['canonical_url'].rstrip('/')
    page = f"{base_url}/snow-day/"
    day = snowday._long_date(prediction['target'])
    scored = [r for r in prediction['districts'] if r['pct'] is not None]
    top = max(scored, key=lambda r: r['pct'])
    subject = f"Snow day chance for {prediction['target'].strftime('%A')}: {top['name']} {top['pct']}%"
    rows = ''.join(
        f'<tr><td style="padding:8px 12px 8px 0;font-size:24px;font-weight:700;white-space:nowrap;vertical-align:top">{r["pct"]}%</td>'
        f'<td style="padding:8px 0"><b>{html.escape(r["name"])}</b><br>'
        f'<span style="color:#475569;font-size:14px">{html.escape(snowday.verdict(r["pct"]))}. '
        f'{html.escape("; ".join(r["reasons"]).capitalize())}. Two hour delay: about {r["delay"]}%.</span></td></tr>'
        for r in sorted(scored, key=lambda r: -r['pct']))
    body = f"""<div style="font-family:-apple-system,Segoe UI,Arial,sans-serif;color:#0f172a;max-width:560px;margin:0 auto;padding:16px">
<h2 style="margin:0 0 4px">Snow day chances for {html.escape(day)}</h2>
<p style="color:#475569;margin:0 0 14px">{html.escape(area_name)} area schools, from tonight's National Weather Service forecast.</p>
<table style="border-collapse:collapse;width:100%">{rows}</table>
<p style="margin:18px 0"><a href="{page}" style="color:#1d4ed8;font-weight:bold">See the latest numbers</a></p>
<p style="color:#475569;font-size:14px">This is an estimate, not an announcement. Your district makes the call, and its own message is the one that counts.</p>
<p style="color:#94a3b8;font-size:12px;margin-top:24px">You asked LocalSpot for snow day alerts for the {html.escape(area_name)} area. <a href="{{{{UNSUB}}}}" style="color:#94a3b8">Stop these alerts</a>.</p>
</div>"""
    return subject, body


def build(out_dir, configs, now_utc=None, fetch=snowday.fetch_grid):
    """Write pages and the alert file. Returns (areas built, areas alerting)."""
    payload, built = [], 0
    for cfg in configs:
        snow = cfg.get('snow_day') or {}
        if not snow.get('enabled') or not snow.get('districts'):
            continue
        prediction = snowday.predict(snow, now_utc=now_utc, fetch=fetch)
        slug = cfg.get('slug') or cfg['id']
        page_dir = os.path.join(out_dir, slug, 'snow-day')
        os.makedirs(page_dir, exist_ok=True)
        card = signup_card(cfg) if snow.get('alerts') else ''
        with open(os.path.join(page_dir, 'index.html'), 'w', encoding='utf-8') as f:
            # Same shared menu the morning build adds to every page.
            f.write(menu.add_to_html(snowday.render_page(prediction, cfg, signup_html=card),
                                     menu.page_bar(cfg)))
        snowday.write_summary(page_dir, prediction)
        built += 1
        if not snow.get('alerts'):
            continue
        entry = {'slug': slug, 'name': cfg['name'], 'target': prediction['target'].isoformat(),
                 'alert': should_alert(prediction, snow.get('alert_threshold', DEFAULT_THRESHOLD))}
        if entry['alert']:
            entry['subject'], entry['body'] = email_for(prediction, cfg)
        payload.append(entry)
    with open(os.path.join(out_dir, 'snow_alert.json'), 'w', encoding='utf-8') as f:
        json.dump({'areas': payload}, f, ensure_ascii=False)
    return built, sum(1 for e in payload if e['alert'])


def main(out_dir, config_dir='config'):
    configs = []
    for path in sorted(glob.glob(os.path.join(config_dir, '*.json'))):
        with open(path, encoding='utf-8') as f:
            cfg = json.load(f)
        if isinstance(cfg, dict) and cfg.get('snow_day'):
            configs.append(cfg)
    os.makedirs(out_dir, exist_ok=True)
    built, alerts = build(out_dir, configs)
    print(f"areas={built} alerts={alerts}")


if __name__ == '__main__':
    main(sys.argv[1])
