#!/usr/bin/env python3
"""Discover Radio Browser streams, keep snapshots and promote reviewed stations."""
import argparse
import datetime as dt
import ipaddress
import re
import socket
import sys
import uuid
from pathlib import Path
from urllib.parse import urlencode, urlsplit
import nabhakosha as n

DEFAULT_CODES = 'AU NZ IN GB IE CA US FR DE NL CH AT SE NO FI DK IS IT ES PT JP KR TW HK SG MY ID TH VN PH LK BD NP PK BT ZA KE BR AR'.split()
FALLBACK = ['de2.api.radio-browser.info', 'fi1.api.radio-browser.info', 'de1.api.radio-browser.info']


def servers():
    found = set()
    try:
        for addr in {x[4][0] for x in socket.getaddrinfo('all.api.radio-browser.info', 443)}:
            try:
                host = socket.gethostbyaddr(addr)[0].rstrip('.')
                if host.endswith('.api.radio-browser.info'):
                    found.add(host)
            except OSError:
                pass
    except OSError:
        pass
    return sorted(found) + [h for h in FALLBACK if h not in found]


def clean(value):
    return ' '.join(value.split()) if isinstance(value, str) else ''


def candidate_url(value):
    if not n.valid_url(value):
        return False
    host = urlsplit(value).hostname.rstrip('.').lower()
    if '.' not in host or host.endswith(('.local', '.localhost', '.internal', '.test', '.invalid', '.example', '.home.arpa')):
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return not re.fullmatch(r'[0-9.]+', host)


def normalize(rows, code, server, fetched):
    n.require(isinstance(rows, list), 'Expected Radio Browser station array')
    stations, metadata, rejected = {}, {}, []
    for row in rows:
        try:
            n.require(isinstance(row, dict), 'Not an object')
            external = str(uuid.UUID(row['stationuuid']))
            sid = 'radiobrowser-' + external
            n.require(row.get('countrycode') == code, 'Country code mismatch')
            n.require(row.get('lastcheckok') in (1, True, '1'), 'Upstream check not successful')
            name, country = clean(row.get('name')), clean(row.get('country'))
            n.require(name and country, 'Missing station or country name')
            # Keep the submitted URL first: the resolved URL may be a transient redirect.
            urls = list(dict.fromkeys(v for v in (row.get('url'), row.get('url_resolved')) if candidate_url(v)))
            n.require(bool(urls), 'No usable public HTTP(S) URL')
            language, region = clean(row.get('language')), clean(row.get('state'))
            if language:
                language = ', '.join(dict.fromkeys(x.strip().capitalize() for x in language.split(',') if x.strip()))
            s = {'id': sid, 'name': name, 'country': country, 'language': language, 'frequency': '',
                 'description': ' | '.join(x for x in (region, country, language) if x),
                 'streams': [{'label': n.stream_label(v) if i == 0 else 'Resolved candidate', 'url': v} for i, v in enumerate(urls)]}
            n.validate_station(s)
            if sid in stations:
                n.require(stations[sid] == s, 'Conflicting duplicate UUID')
                continue
            stations[sid] = s
            metadata[sid] = {'countryCode': code, 'sourceType': 'Radio Browser community directory',
                             'sourceUrl': 'https://www.radio-browser.info/', 'externalId': external,
                             'apiServer': server, 'retrievedAt': fetched, 'playbackStatus': 'untested',
                             'upstreamLastCheckOK': True, 'upstreamLastCheckTime': clean(row.get('lastchecktime_iso8601') or row.get('lastchecktime')),
                             'codec': clean(row.get('codec')), 'bitrate': row.get('bitrate'),
                             'homepage': row.get('homepage') if candidate_url(row.get('homepage')) else '',
                             'tags': clean(row.get('tags'))}
        except (ValueError, KeyError, TypeError) as exc:
            rejected.append({'externalId': row.get('stationuuid') if isinstance(row, dict) else None, 'reason': str(exc)})
    return {'schemaVersion': 1, 'stations': sorted(stations.values(), key=lambda s: s['id'])}, metadata, rejected


def retrieve(code, limit, hosts):
    errors = []
    for host in hosts:
        try:
            # Bounded query: most-voted available entries first; repeat with higher limit for deeper coverage.
            url = f'https://{host}/json/stations/bycountrycodeexact/{code}?' + urlencode({'hidebroken': 'true', 'order': 'votes', 'reverse': 'true', 'limit': limit})
            rows = n.fetch(url)
            n.require(isinstance(rows, list) and len(rows) <= limit, 'Invalid or oversized station response')
            data, meta, rejected = normalize(rows, code, host, n.now())
            n.require(bool(data['stations']), 'No eligible stations returned')
            return {'catalogue': data, 'provenance': meta, 'rejected': rejected, 'sourceEndpoint': url, 'retrievedAt': n.now()}
        except Exception as exc:
            errors.append(f'{host}: {exc}')
    raise ValueError('; '.join(errors))


def refresh(root, codes, limit):
    hosts = servers()
    failed = []
    for code in codes:
        n.require(re.fullmatch(r'[A-Z]{2}', code), 'Expected uppercase ISO country code')
        dest = root / 'catalogue/candidates/radio-browser' / (code + '.json')
        try:
            bundle = retrieve(code, limit, hosts)
            n.write(dest, bundle)
            print(f'{code}: {len(bundle["catalogue"]["stations"])} candidates; {len(bundle["rejected"])} rejected')
        except Exception as exc:
            print(f'{code}: refresh failed; {"retaining previous snapshot" if dest.exists() else "no snapshot available"}: {exc}', file=sys.stderr)
            failed.append(code)
    return failed


def candidates(root):
    base = root / 'catalogue/candidates'
    rows, meta = {}, {}
    bundles = [(n.read(base/'curated.json'), n.read(base/'curated-provenance.json'))] if (base/'curated.json').exists() else []
    for p in sorted((base/'radio-browser').glob('*.json')):
        b = n.read(p)
        bundles.append((b['catalogue'], b['provenance']))
    for data, provenance in bundles:
        for s in n.validate_catalogue(data)['stations']:
            sid = s['id']
            n.require(sid not in rows and sid in provenance, f'Duplicate candidate or missing provenance: {sid}')
            rows[sid], meta[sid] = s, provenance[sid]
    return rows, meta


def name_key(s):
    return (s['country'].casefold(), ''.join(c for c in s['name'].casefold() if c.isalnum()))


def review(root):
    published, _, registry, _ = n.collect(root)
    active = {s['id']: s for s in published['stations']}
    rows, meta = candidates(root)
    urls, names = {}, {}
    for s in list(active.values()) + list(rows.values()):
        for stream in s['streams']:
            urls.setdefault(stream['url'], set()).add(s['id'])
        names.setdefault(name_key(s), set()).add(s['id'])
    report = {}
    for sid, s in rows.items():
        shared = set().union(*(urls[v['url']] for v in s['streams'])) - {sid}
        same_name = names[name_key(s)] - {sid}
        report[sid] = {'name': s['name'], 'country': s['country'], 'alreadyPublished': sid in active,
                       'reservedId': sid in registry.values(), 'sharedURLWith': sorted(shared), 'sameNameAs': sorted(same_name),
                       'source': meta[sid]}
    return {'schemaVersion': 1, 'stations': sorted(rows.values(), key=lambda s: s['id'])}, report


def promote(root, ids, probe_file, allow_untested=False, allow_duplicates=False):
    data, report = review(root)
    rows = {s['id']: s for s in data['stations']}
    probes = n.read(probe_file) if probe_file else {'results': []}
    n.require(isinstance(probes.get('results'), list), 'Invalid probe results')
    decoded = {(v['stationId'], v['url']): v for v in probes['results'] if v.get('status') == 'decoded' and v.get('decodedBytes', 0) >= 16000 and v.get('testedAt')}
    plan = []
    for sid in dict.fromkeys(ids):
        n.require(sid in rows, f'Unknown candidate {sid}')
        r, s = report[sid], rows[sid]
        n.require(not r['alreadyPublished'] and not r['reservedId'], f'Existing or reserved ID: {sid}')
        n.require(allow_duplicates or not (r['sharedURLWith'] or r['sameNameAs']), f'Duplicate review required: {sid}')
        successes = [v for v in s['streams'] if (sid, v['url']) in decoded]
        n.require(successes or allow_untested, f'No matching successful audio probe: {sid}')
        # Promote only decoded endpoints unless explicit approval of untested streams was requested.
        streams = s['streams'] if allow_untested else successes
        station = {**s, 'streams': streams}
        meta = {**r['source'], 'playbackStatus': 'decoded' if successes else 'untested',
                'approval': 'manual', 'approvedAt': n.now()}
        if successes:
            meta['audioProbe'] = {'location': probes.get('testLocation', 'unspecified'),
                                  'results': [{k: decoded[(sid,v['url'])][k] for k in ('url','testedAt','decodedBytes')} for v in successes]}
        code = meta['countryCode']
        n.require(re.fullmatch(r'[A-Z]{2}', code), 'Invalid candidate country code')
        n.validate_station(station)
        plan.append((code, station, meta))
    # Separate source records from discovery snapshots; refresh cannot modify approved entries.
    for code in sorted({v[0] for v in plan}):
        file = root/'catalogue/stations'/code/'reviewed-candidates.json'
        side = root/'catalogue/provenance'/code/'reviewed-candidates.json'
        current = n.read(file) if file.exists() else {'schemaVersion': 1, 'stations': []}
        provenance = n.read(side) if side.exists() else {}
        for _, station, meta in (v for v in plan if v[0] == code):
            current['stations'].append(station)
            provenance[station['id']] = meta
        current['stations'].sort(key=lambda x: x['id'])
        n.validate_catalogue(current)
        n.write(side, provenance)
        n.write(file, current)
    print(f'Approved {len(plan)} candidates. Run catalogue build to publish.')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, default=n.ROOT)
    sub = p.add_subparsers(dest='command', required=True)
    s = sub.add_parser('refresh')
    s.add_argument('--countries', nargs='+', default=DEFAULT_CODES)
    s.add_argument('--limit', type=int, default=100)
    s = sub.add_parser('review')
    s.add_argument('--output', type=Path, required=True)
    s = sub.add_parser('promote')
    s.add_argument('--ids', nargs='+', required=True)
    s.add_argument('--probe-results', type=Path)
    s.add_argument('--allow-untested', action='store_true')
    s.add_argument('--allow-duplicates', action='store_true')
    a = p.parse_args()
    try:
        if a.command == 'refresh':
            n.require(1 <= a.limit <= 1000, 'Limit must be 1 to 1000 per country')
            return int(bool(refresh(a.root, list(dict.fromkeys(a.countries)), a.limit)))
        if a.command == 'review':
            data, report = review(a.root)
            n.write(a.output/'candidates-v1.json', data)
            n.write(a.output/'review.json', report)
            print(f'{len(report)} candidates; {sum(bool(x["sharedURLWith"] or x["sameNameAs"]) for x in report.values())} possible duplicates')
        else:
            promote(a.root, a.ids, a.probe_results, a.allow_untested, a.allow_duplicates)
    except Exception as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
