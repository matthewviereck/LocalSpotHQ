"""
LocalSpot Pipeline Runner

Usage:
    python pipeline/run.py --area phoenixville     # Run for one area
    python pipeline/run.py --all                   # Run for all enabled areas
"""

import argparse
import json
import importlib
import os
import sys

# Add project root to path
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from pipeline.recurring import generate_recurring_events
from pipeline.merge import merge_events
from pipeline.transform import transform_events
from pipeline.inject import inject_all_data
from pipeline.postprocess import remove_landing_page
from pipeline.feeds import generate_this_weekend_page, generate_ics
from pipeline.pwa import emit_pwa_assets
from pipeline.event_pages import generate_event_pages, generate_area_sitemap
from pipeline.slugs import REGISTRY_FILE, SlugRegistry, assign_slugs, emit_retired
from pipeline.guides import generate_guide_pages
from pipeline.plans import generate_plan_pages
from pipeline.cases import generate_case_pages
from pipeline.camps import generate_camp_pages
from pipeline.sections import generate_kids_page, generate_weather_page
from pipeline.community import emit_community
from pipeline.snowday import generate_snow_day_page


def load_area_config(area_id):
    """Load the config file for a specific area."""
    config_path = os.path.join(PROJECT_ROOT, 'config', f'{area_id}.json')
    with open(config_path, 'r', encoding='utf-8') as f:
        return json.load(f)


def load_areas_registry():
    """Load the master areas registry."""
    registry_path = os.path.join(PROJECT_ROOT, 'config', 'areas.json')
    with open(registry_path, 'r', encoding='utf-8') as f:
        return json.load(f)


def _other_area_sources(area_id):
    """
    Event files belonging to the other enabled areas.

    These are candidates only — the roster check in merge_events decides what
    is actually kept, so pooling can never pull a neighboring town's events
    into an area that doesn't claim it.
    """
    sources = []
    try:
        registry = load_areas_registry()
    except Exception as e:
        print(f"   ! Could not read areas registry, skipping cross-area pooling: {e}")
        return sources

    for area in registry.get('areas', []):
        other_id = area.get('id')
        if other_id == area_id or not area.get('enabled', False):
            continue
        try:
            other_config = load_area_config(other_id)
        except Exception as e:
            print(f"   ! Could not read config for {other_id}: {e}")
            continue
        other_dir = os.path.join(PROJECT_ROOT, 'data', other_id)
        for source in other_config.get('merge_sources', []):
            path = os.path.join(other_dir, source)
            if os.path.exists(path):
                sources.append(path)
    return sources


def _other_area_urls(area_id):
    """Canonical URLs of the other enabled areas, for cross-area redirects
    of event slugs that were published under this area but now live in
    another (the roster in merge_events decides ownership, not the source)."""
    urls = []
    try:
        registry = load_areas_registry()
    except Exception as e:
        print(f"   ! Could not read areas registry, skipping cross-area redirects: {e}")
        return urls
    for area in registry.get('areas', []):
        other_id = area.get('id')
        if other_id == area_id or not area.get('enabled', False):
            continue
        try:
            urls.append(load_area_config(other_id)['meta']['canonical_url'])
        except Exception as e:
            print(f"   ! Could not read config for {other_id}: {e}")
    return urls


def run_area(area_id):
    """Run the full pipeline for a single area."""
    print(f"\n{'='*60}")
    print(f"LOCALSPOT PIPELINE: {area_id.upper()}")
    print(f"{'='*60}")

    config = load_area_config(area_id)
    data_dir = os.path.join(PROJECT_ROOT, 'data', area_id)
    output_dir = os.path.join(PROJECT_ROOT, 'output', area_id)

    # Ensure directories exist
    os.makedirs(os.path.join(data_dir, 'scraped'), exist_ok=True)
    os.makedirs(os.path.join(data_dir, 'generated'), exist_ok=True)
    os.makedirs(output_dir, exist_ok=True)

    # Step 1: Generate recurring events
    rec_cfg = config.get('recurring_events')
    if rec_cfg:
        print(f"\n--- Step 1: Generate recurring events ---")
        config_file = os.path.join(data_dir, rec_cfg['config_file'])
        rec_output = os.path.join(data_dir, rec_cfg['output_file'])
        generate_recurring_events(config_file, rec_output)

    # Step 2: Run scrapers
    print(f"\n--- Step 2: Run scrapers ---")
    for scraper_cfg in config.get('scrapers', []):
        try:
            mod = importlib.import_module(scraper_cfg['module'])
            func = getattr(mod, scraper_cfg['function'])
            output_file = os.path.join(data_dir, scraper_cfg['output_file'])
            # `options` carries per-source settings, e.g. which published
            # calendar a scrapers.calendar_feeds entry reads.
            func(output_file=output_file, **scraper_cfg.get('options', {}))
        except Exception as e:
            print(f"   ! Scraper {scraper_cfg['module']} failed: {e}")
            # Continue — merge will use cached data if available

    # Step 3: Merge all event sources
    print(f"\n--- Step 3: Merge events ---")
    # Pool every area's sources, not just this one's. Discovery runs per area
    # but doesn't respect town boundaries — it files Exton events under
    # Phoenixville because the venue is "near Phoenixville". Routing in the
    # merge step is what decides ownership, so an event found by one area's
    # discovery still reaches the area whose roster actually claims it.
    source_files = [os.path.join(data_dir, s) for s in config['merge_sources']]
    source_files += _other_area_sources(area_id)
    merged_output = os.path.join(data_dir, 'generated', 'all_events.json')
    merge_events(source_files, merged_output, area_config=config)

    # Step 4: Transform (date parsing, filtering, categorization)
    print(f"\n--- Step 4: Transform events ---")
    formatted_output = os.path.join(data_dir, 'generated', 'events_formatted.json')
    transform_events(merged_output, formatted_output)

    # Step 4b: Pin each event's URL slug via the committed registry, BEFORE
    # inject so the app links to the same URL the event page is built at.
    print(f"\n--- Step 4b: Stable event slugs ---")
    registry = SlugRegistry(os.path.join(data_dir, REGISTRY_FILE))
    events = assign_slugs(formatted_output, registry)

    # Step 5: Inject data into HTML template
    print(f"\n--- Step 5: Inject data into template ---")
    template_path = os.path.join(PROJECT_ROOT, 'templates', 'app_template.html')
    static = config['static_data']
    intermediate_html = os.path.join(output_dir, 'app_intermediate.html')
    inject_all_data(
        events_file=formatted_output,
        dining_file=os.path.join(data_dir, static['dining']),
        outings_file=os.path.join(data_dir, static['outings']),
        plans_file=os.path.join(data_dir, static['plans']),
        template_file=template_path,
        output_file=intermediate_html,
        area_config=config,
        news_file=os.path.join(data_dir, 'news.json'),
        guides_file=os.path.join(data_dir, 'guides.json'),
        town_file=os.path.join(data_dir, 'town.json'),
        cases_file=os.path.join(data_dir, 'cases.json')
    )

    # Step 6: Post-process (remove landing page, add autoload)
    print(f"\n--- Step 6: Post-process ---")
    final_output = os.path.join(output_dir, 'index.html')
    remove_landing_page(intermediate_html, final_output)

    # Cleanup intermediate
    if os.path.exists(intermediate_html):
        os.remove(intermediate_html)

    # Step 7: SEO/subscription artifacts
    print(f"\n--- Step 7: This Weekend page + ICS feed ---")
    generate_this_weekend_page(formatted_output, output_dir, config,
                               cases_file=os.path.join(data_dir, 'cases.json'))
    generate_ics(formatted_output, output_dir, config)

    # Step 8: PWA assets (manifest, service worker, icons)
    print(f"\n--- Step 8: PWA assets ---")
    emit_pwa_assets(output_dir, config)

    # Step 9: Per-event SEO pages, guide pages, area sitemap
    print(f"\n--- Step 9: Event pages + guides + sitemap ---")
    event_slugs = generate_event_pages(formatted_output, output_dir, config)
    guide_slugs = generate_guide_pages(os.path.join(data_dir, 'guides.json'), output_dir, config)
    plan_slugs = generate_plan_pages(os.path.join(data_dir, static['plans']), output_dir, config)
    case_slugs = generate_case_pages(os.path.join(data_dir, 'cases.json'), output_dir, config)
    camps_live = generate_camp_pages(os.path.join(data_dir, 'camps.json'), output_dir, config)
    # Off unless the area config sets snow_day.enabled; in the sitemap once on.
    snow_day_live = generate_snow_day_page(output_dir, config)
    # Weather and kids sections: off unless weather_page / kids_page say enabled.
    weather_live = generate_weather_page(output_dir, config)
    kids_live = generate_kids_page(formatted_output, os.path.join(data_dir, 'guides.json'),
                                   output_dir, config, camps_live=camps_live)
    # Township and borough agendas: off unless agenda_page.enabled.
    from pipeline.agendas import generate_agenda_page
    agenda_live = generate_agenda_page(output_dir, config)
    generate_area_sitemap(output_dir, config, event_slugs, guide_slugs, plan_slugs, case_slugs,
                          camps_live=camps_live, snow_day_live=snow_day_live,
                          weather_live=weather_live, kids_live=kids_live, agenda_live=agenda_live)

    # Step 9a: Every slug that was ever published but isn't in this build
    # gets a 301, a stub or a 410 (output/<area>/.htaccess + stub pages).
    # The registry is committed back by the workflow after deploy.
    print(f"\n--- Step 9a: Retired event URLs ---")
    emit_retired(registry, events, output_dir, config, other_areas=_other_area_urls(area_id))
    registry.save()

    # Step 9b: Community board (must be inside the build - deploy uses --delete)
    print("\n--- Step 9b: Community board ---")
    emit_community(output_dir, config)

    # Step 10: Weekend social card
    print(f"\n--- Step 10: Weekend social card ---")
    from pipeline.social_card import generate_weekend_card
    generate_weekend_card(formatted_output, output_dir, config)

    # The paid "Promote this event" page; the pin itself is served from
    # /promoted.json at run time (see pipeline/promote.py), never built.
    from pipeline.promote import generate_promote_page
    generate_promote_page(formatted_output, output_dir, config)

    # Last: every page built above that has no menu yet gets the shared one.
    from pipeline.menu import add_to_pages
    add_to_pages(output_dir, config, camps=bool(camps_live))

    print(f"\n{'='*60}")
    print(f"DONE! Output: {final_output}")
    print(f"{'='*60}")
    print(f"\nNext: Upload to Hostinger at public_html/{config['deploy']['remote_path']}")

    return True


def main():
    parser = argparse.ArgumentParser(description='LocalSpot Pipeline Runner')
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--area', type=str, help='Run pipeline for a specific area (e.g., phoenixville)')
    group.add_argument('--all', action='store_true', help='Run pipeline for all enabled areas')
    args = parser.parse_args()

    if args.all:
        registry = load_areas_registry()
        for area in registry['areas']:
            if area.get('enabled', False):
                try:
                    run_area(area['id'])
                except Exception as e:
                    print(f"\n! ERROR processing {area['id']}: {e}")
                    import traceback
                    traceback.print_exc()
    else:
        try:
            run_area(args.area)
        except Exception as e:
            print(f"\n! ERROR: {e}")
            import traceback
            traceback.print_exc()
            sys.exit(1)


if __name__ == "__main__":
    main()
