import os
import tempfile
import unittest
from datetime import date, datetime, timezone

from pipeline import snowday as sd

AREA = {'name': 'Phoenixville',
        'meta': {'canonical_url': 'https://www.localspothq.com/phoenixville/'}}
DISTRICT = {'name': 'Phoenixville Area', 'lat': 40.13, 'lng': -75.51,
            'towns': ['Phoenixville'], 'adjust': 0}


def summary(**kw):
    base = {'overnight_in': 0, 'late_in': 0, 'daytime_in': 0, 'ice_in': 0,
            'temp_f': 30, 'wind_chill_f': 25, 'full_day': True}
    base.update(kw)
    return base


def grid(snow=(), ice=(), temp_c=-2):
    """snow/ice: (iso start, hours, mm). Temperature flat for a week."""
    def vals(items):
        return {'values': [{'validTime': f'{s}/PT{h}H', 'value': v} for s, h, v in items]}
    flat = {'values': [{'validTime': '2027-01-10T00:00:00+00:00/P7D', 'value': temp_c}]}
    return {'snowfallAmount': vals(snow), 'iceAccumulation': vals(ice),
            'temperature': flat, 'windChill': flat}


class TimeTests(unittest.TestCase):
    def test_eastern_offset_winter_and_summer(self):
        self.assertEqual(sd.to_local(datetime(2027, 1, 12, 12, tzinfo=timezone.utc)).hour, 7)
        self.assertEqual(sd.to_local(datetime(2027, 7, 12, 12, tzinfo=timezone.utc)).hour, 8)

    def test_evening_targets_tomorrow(self):
        self.assertEqual(sd.target_school_day(datetime(2027, 1, 12, 20)), date(2027, 1, 13))

    def test_early_morning_targets_today(self):
        self.assertEqual(sd.target_school_day(datetime(2027, 1, 12, 5)), date(2027, 1, 12))

    def test_friday_evening_skips_the_weekend(self):
        self.assertEqual(sd.target_school_day(datetime(2027, 1, 15, 20)), date(2027, 1, 18))

    def test_break_is_skipped(self):
        ranges = [['2026-12-24', '2027-01-01']]
        self.assertEqual(sd.target_school_day(datetime(2026, 12, 23, 20), ranges), date(2027, 1, 4))


class ForecastTests(unittest.TestCase):
    def test_parse_valid_time(self):
        s, e = sd.parse_valid_time('2027-01-13T00:00:00+00:00/PT6H')
        self.assertEqual((e - s).total_seconds(), 6 * 3600)
        s, e = sd.parse_valid_time('2027-01-13T00:00:00+00:00/P1DT2H')
        self.assertEqual((e - s).total_seconds(), 26 * 3600)

    def test_window_counts_a_straddling_period_by_share(self):
        s, e = sd.parse_valid_time('2027-01-13T00:00:00+00:00/PT6H')
        half = s + (e - s) / 2
        self.assertAlmostEqual(sd.amount_in_window([(s, e, 10.0)], half, e), 5.0)

    def test_summarize_splits_overnight_and_school_day(self):
        # Jan 13 2027: 7 PM Jan 12 ET = 00Z Jan 13; 8 AM ET = 13Z; 3 PM ET = 20Z.
        g = grid(snow=[('2027-01-13T06:00:00+00:00', 6, 50.8),      # 1 AM to 7 AM ET
                       ('2027-01-13T14:00:00+00:00', 6, 25.4)])     # 9 AM to 3 PM ET
        out = sd.summarize(g, date(2027, 1, 13))
        self.assertAlmostEqual(out['overnight_in'], 2.0, places=2)
        self.assertAlmostEqual(out['daytime_in'], 1.0, places=2)
        self.assertAlmostEqual(out['temp_f'], 28.4, places=1)

    def test_summarize_none_past_the_snow_forecast(self):
        g = grid(snow=[('2027-01-13T06:00:00+00:00', 6, 0)])
        self.assertIsNone(sd.summarize(g, date(2027, 1, 20)))


class ScoreTests(unittest.TestCase):
    def test_no_snow_is_very_low(self):
        pct, reasons = sd.score(summary())
        self.assertLessEqual(pct, 5)
        self.assertIn('no snow in the forecast', reasons)

    def test_more_snow_never_lowers_the_chance(self):
        last = 0
        for inches in (0, 0.5, 1, 2, 3, 4, 6, 8, 12):
            pct, _ = sd.score(summary(overnight_in=inches, late_in=inches / 2))
            self.assertGreaterEqual(pct, last)
            last = pct
        self.assertGreaterEqual(last, 90)

    def test_overnight_snow_counts_more_than_school_day_snow(self):
        night, _ = sd.score(summary(overnight_in=3, late_in=1.5))
        day, _ = sd.score(summary(daytime_in=3))
        self.assertGreater(night, day)

    def test_ice_raises_the_chance(self):
        dry, _ = sd.score(summary(overnight_in=1, late_in=0.5))
        icy, _ = sd.score(summary(overnight_in=1, late_in=0.5, ice_in=0.1))
        self.assertGreaterEqual(icy - dry, 40)

    def test_late_snow_beats_early_snow(self):
        late, _ = sd.score(summary(overnight_in=3, late_in=2.7))
        early, _ = sd.score(summary(overnight_in=3, late_in=0))
        self.assertGreater(late, early)

    def test_bitter_wind_chill_sets_a_floor(self):
        pct, _ = sd.score(summary(wind_chill_f=-20))
        self.assertGreaterEqual(pct, 40)

    def test_stays_inside_1_to_97_and_adjust_applies(self):
        self.assertEqual(sd.score(summary(overnight_in=20, late_in=20, ice_in=1))[0], 97)
        self.assertEqual(sd.score(summary(), adjust=-50)[0], 1)
        base, _ = sd.score(summary(overnight_in=2, late_in=1))
        self.assertEqual(sd.score(summary(overnight_in=2, late_in=1), adjust=10)[0], base + 10)

    def test_delay_chance_peaks_in_the_middle(self):
        self.assertGreater(sd.delay_chance(40), sd.delay_chance(5))
        self.assertGreater(sd.delay_chance(40), sd.delay_chance(95))


class PageTests(unittest.TestCase):
    NOW = datetime(2027, 1, 13, 1, tzinfo=timezone.utc)          # 8 PM ET Jan 12

    def fetch(self, lat, lng):
        return grid(snow=[('2027-01-13T06:00:00+00:00', 6, 101.6),    # 4 inches overnight
                          ('2027-01-13T12:00:00+00:00', 12, 0)])

    def test_off_by_default(self):
        with tempfile.TemporaryDirectory() as out:
            self.assertFalse(sd.generate_snow_day_page(out, dict(AREA), fetch=self.fetch))
            cfg = dict(AREA, snow_day={'enabled': False, 'districts': [DISTRICT]})
            self.assertFalse(sd.generate_snow_day_page(out, cfg, fetch=self.fetch))
            self.assertFalse(os.path.exists(os.path.join(out, 'snow-day')))

    def test_page_shows_percent_day_and_the_estimate_note(self):
        cfg = dict(AREA, snow_day={'enabled': True, 'districts': [DISTRICT]})
        with tempfile.TemporaryDirectory() as out:
            self.assertTrue(sd.generate_snow_day_page(out, cfg, now_utc=self.NOW, fetch=self.fetch))
            with open(os.path.join(out, 'snow-day', 'index.html'), encoding='utf-8') as f:
                page = f.read()
        self.assertIn('Phoenixville Area', page)
        self.assertIn('Wednesday, January 13', page)
        self.assertIn('percent chance of a snow day', page)
        self.assertIn('This is an estimate, not an announcement', page)
        self.assertNotIn('Early look', page)

    def test_failed_forecast_does_not_break_the_page(self):
        def boom(lat, lng):
            raise OSError('offline')
        result = sd.predict({'districts': [DISTRICT]}, now_utc=self.NOW, fetch=boom)
        self.assertIsNone(result['districts'][0]['pct'])
        self.assertIn('could not be read', sd.render_page(result, AREA))

    def test_early_look_when_more_than_a_day_and_a_half_out(self):
        friday_night = datetime(2027, 1, 16, 1, tzinfo=timezone.utc)   # 8 PM ET Fri Jan 15
        result = sd.predict({'districts': [DISTRICT]}, now_utc=friday_night, fetch=self.fetch)
        self.assertEqual(result['target'], date(2027, 1, 18))
        self.assertTrue(result['early'])
        self.assertIn('Too far out', result['districts'][0]['note'])






class ForwardLogTests(unittest.TestCase):
    def test_log_rows_carry_the_numbers_and_a_blank_outcome(self):
        from pipeline import snowday_log
        cfg = dict(AREA, snow_day={'enabled': False, 'districts': [DISTRICT]})
        fetch = PageTests().fetch
        rows = snowday_log.rows_for(cfg, now_utc=PageTests.NOW, fetch=fetch)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['target_date'], '2027-01-13')
        self.assertAlmostEqual(rows[0]['overnight_in'], 4.0, places=1)
        self.assertEqual(rows[0]['outcome'], '')
        with tempfile.TemporaryDirectory() as out:
            path = os.path.join(out, 'log.csv')
            snowday_log.append(path, rows)
            snowday_log.append(path, rows)
            with open(path, encoding='utf-8') as f:
                self.assertEqual(len(f.read().strip().splitlines()), 3)


class AlertTests(unittest.TestCase):
    NOW = PageTests.NOW

    def cfg(self, **snow):
        base = {'enabled': True, 'alerts': True, 'districts': [DISTRICT]}
        base.update(snow)
        return dict(AREA, slug='phoenixville', snow_day=base)

    def storm(self, lat, lng):
        return PageTests().fetch(lat, lng)

    def quiet(self, lat, lng):
        return grid(snow=[('2027-01-13T00:00:00+00:00', 24, 0)])

    def build(self, cfg, fetch, now=None):
        import json
        from pipeline import snowday_alert
        with tempfile.TemporaryDirectory() as out:
            counts = snowday_alert.build(out, [cfg], now_utc=now or self.NOW, fetch=fetch)
            with open(os.path.join(out, 'snow_alert.json'), encoding='utf-8') as f:
                payload = json.load(f)
            page_path = os.path.join(out, 'phoenixville', 'snow-day', 'index.html')
            page = open(page_path, encoding='utf-8').read() if os.path.exists(page_path) else ''
        return counts, payload, page

    def test_storm_night_alerts_with_an_email_and_a_stop_link(self):
        counts, payload, page = self.build(self.cfg(), self.storm)
        self.assertEqual(counts, (1, 1))
        area = payload['areas'][0]
        self.assertTrue(area['alert'])
        self.assertEqual(area['target'], '2027-01-13')
        self.assertIn('Wednesday', area['subject'])
        self.assertIn('Phoenixville Area', area['subject'])
        self.assertIn('{{UNSUB}}', area['body'])
        self.assertIn('This is an estimate, not an announcement', area['body'])
        self.assertIn('/snow_alert.php', page)

    def test_quiet_night_sends_nothing(self):
        counts, payload, _ = self.build(self.cfg(), self.quiet)
        self.assertEqual(counts, (1, 0))
        self.assertFalse(payload['areas'][0]['alert'])
        self.assertNotIn('body', payload['areas'][0])

    def test_threshold_is_respected(self):
        _, payload, _ = self.build(self.cfg(alert_threshold=99), self.storm)
        self.assertFalse(payload['areas'][0]['alert'])

    def test_no_alert_on_an_early_look(self):
        from pipeline import snowday_alert
        friday = datetime(2027, 1, 16, 1, tzinfo=timezone.utc)
        fetch = lambda lat, lng: grid(snow=[('2027-01-18T06:00:00+00:00', 6, 150),
                                            ('2027-01-18T12:00:00+00:00', 12, 0)])
        p = sd.predict({'districts': [DISTRICT]}, now_utc=friday, fetch=fetch)
        self.assertGreaterEqual(p['districts'][0]['pct'], 90)
        self.assertFalse(snowday_alert.should_alert(p))

    def test_alerts_off_means_no_card_and_no_entry(self):
        counts, payload, page = self.build(self.cfg(alerts=False), self.storm)
        self.assertEqual(counts, (1, 0))
        self.assertEqual(payload['areas'], [])
        self.assertNotIn('/snow_alert.php', page)

    def test_everything_off_builds_nothing(self):
        counts, payload, page = self.build(self.cfg(enabled=False), self.storm)
        self.assertEqual(counts, (0, 0))
        self.assertEqual(page, '')

    def test_shipped_configs_are_off(self):
        import json
        for name in ('phoenixville', 'west_chester'):
            with open(os.path.join('config', f'{name}.json'), encoding='utf-8') as f:
                snow = json.load(f)['snow_day']
            self.assertFalse(snow['enabled'])
            self.assertFalse(snow['alerts'])


class SearchTests(unittest.TestCase):
    def test_sitemap_lists_the_page_only_when_it_is_on(self):
        from pipeline import event_pages
        with tempfile.TemporaryDirectory() as out:
            for live in (False, True):
                path = event_pages.generate_area_sitemap(out, AREA, [], snow_day_live=live)
                with open(path, encoding='utf-8') as f:
                    self.assertEqual('/phoenixville/snow-day/' in f.read(), live)

    def test_page_is_indexable_with_a_canonical(self):
        cfg = dict(AREA, snow_day={'enabled': True, 'districts': [DISTRICT]})
        p = sd.predict(cfg['snow_day'], now_utc=PageTests.NOW, fetch=PageTests().fetch)
        page = sd.render_page(p, cfg)
        self.assertIn('content="index, follow"', page)
        self.assertIn('rel="canonical" href="https://www.localspothq.com/phoenixville/snow-day/"', page)
        self.assertIn('application/ld+json', page)


class HomePageLinkTests(unittest.TestCase):
    def test_no_link_while_off(self):
        from pipeline.inject import _build_snow_day_link, _build_snow_day_wx_link
        cfg = {'snow_day': {'enabled': False, 'districts': [{'name': 'A'}]}}
        self.assertEqual(_build_snow_day_link(cfg), '')
        self.assertEqual(_build_snow_day_wx_link(cfg), '')
        self.assertEqual(_build_snow_day_link({}), '')

    def test_links_when_on(self):
        from pipeline.inject import _build_snow_day_link, _build_snow_day_wx_link
        cfg = {'snow_day': {'enabled': True, 'districts': [{'name': 'A'}]}}
        self.assertIn('href="snow-day/"', _build_snow_day_link(cfg))
        self.assertIn('href="snow-day/"', _build_snow_day_wx_link(cfg))

    def test_template_has_both_slots(self):
        import os
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, 'templates', 'app_template.html'), encoding='utf-8') as f:
            html = f.read()
        self.assertIn('{{SNOW_DAY_LINK}}', html)
        self.assertIn('{{SNOW_DAY_WX_LINK}}', html)
