#!/usr/bin/env python3
"""Build and publish a deterministic Nabhavani v1 radio catalogue (Python 3.10+)."""
import argparse
import datetime as dt
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit, urljoin

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = 'https://api.github.com/repos/codito/akashvani/commits/master'
RAW = 'https://raw.githubusercontent.com/codito/akashvani/{}/stations.json'
REPO = 'Marzogh/nabhakosha'
ID = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9._-]*$')
CORE = {'id', 'name', 'description', 'country', 'language', 'frequency', 'streams'}


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode('utf-8')


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(encode(value))
        tmp = Path(f.name)
    tmp.replace(path)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def now():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def text(v):
    return isinstance(v, str) and bool(v.strip()) and not any(ord(c) < 32 for c in v)


def valid_url(v):
    if not text(v) or any(c.isspace() for c in v):
        return False
    try:
        u = urlsplit(v)
        return u.scheme in ('http', 'https') and bool(u.hostname) and not u.username and not u.password
    except ValueError:
        return False


def upstream_rows(data):
    require(isinstance(data, list) and len(data) > 0, 'Upstream catalogue is empty or not an array')
    ids = set()
    for row in data:
        require(isinstance(row, dict), 'Invalid upstream row')
        for key in ('name', 'state', 'language', 'epg_id'):
            require(text(row.get(key)), f'Missing/invalid upstream {key}: {row!r}')
        require(row['epg_id'].isdigit(), f'Invalid EPG identifier: {row!r}')
        require(row['epg_id'] not in ids, f'Duplicate upstream EPG ID {row["epg_id"]}')
        require(valid_url(row.get('stream_url')), f'Invalid upstream stream: {row!r}')
        ids.add(row['epg_id'])
    return data


def fetch(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'Nabhakosha-catalogue/1', 'Accept': 'application/json'})
    with urllib.request.urlopen(req, timeout=30) as response:
        raw = response.read(10_000_001)
    require(len(raw) <= 10_000_000, 'Upstream response exceeds 10 MB')
    return json.loads(raw)


def paths(root):
    base = root / 'catalogue'
    return base, base / 'upstream' / 'akashvani.json', base / 'upstream' / 'akashvani-provenance.json'


def load_snapshot(root):
    _, snapshot, provenance = paths(root)
    if snapshot.exists():
        rows = upstream_rows(read(snapshot))
        meta = read(provenance) if provenance.exists() else {}
        require(meta.get('sha256') == digest(encode(rows)), 'Cached snapshot provenance mismatch')
        return rows, meta
    # The existing fork provides the offline bootstrap; never edit its stations.json.
    rows = upstream_rows(read(root / 'stations.json'))
    return rows, {'source': 'fork-bootstrap', 'sha256': digest(encode(rows)), 'stationCount': len(rows)}


def sync(root, allow_large_withdrawal=False):
    _, snapshot, provenance = paths(root)
    previous, old_meta = load_snapshot(root)
    try:
        commit = fetch(UPSTREAM)['sha']
        require(isinstance(commit, str) and re.fullmatch(r'[0-9a-f]{40}', commit), 'Invalid upstream commit SHA')
        rows = upstream_rows(fetch(RAW.format(commit)))
        removed = {r['epg_id'] for r in previous} - {r['epg_id'] for r in rows}
        require(allow_large_withdrawal or len(removed) <= max(10, len(previous) // 10),
                f'Unexpected withdrawal of {len(removed)} stations; inspect upstream before approving')
    except Exception as exc:
        print(f'::warning::Akashvani refresh failed; retaining last valid snapshot: {exc}', file=sys.stderr)
        # Bootstrap a durable cache if necessary. A failed refresh never changes the previous snapshot.
        if not snapshot.exists():
            write(snapshot, previous)
            write(provenance, old_meta)
        return False
    meta = {'source': 'codito/akashvani', 'upstreamCommit': commit, 'lastSuccessfulSync': now(),
            'sha256': digest(encode(rows)), 'stationCount': len(rows)}
    write(snapshot, rows)
    write(provenance, meta)
    return True


def validate_station(s):
    require(isinstance(s, dict) and set(s) == CORE, f'Expected exact Nabhavani v1 fields: {s!r}')
    require(isinstance(s['id'], str) and ID.fullmatch(s['id']), f'Invalid station ID: {s["id"]!r}')
    for key in ('name', 'description', 'country'):
        require(text(s[key]), f'{s["id"]}: invalid {key}')
    for key in ('language', 'frequency'):
        require(isinstance(s[key], str) and (s[key] == '' or text(s[key])), f'{s["id"]}: invalid {key}')
    require(isinstance(s['streams'], list) and bool(s['streams']), f'{s["id"]}: no streams')
    urls = set()
    for stream in s['streams']:
        require(isinstance(stream, dict) and set(stream) == {'label', 'url'} and text(stream['label']) and valid_url(stream['url']), f'{s["id"]}: invalid stream {stream!r}')
        require(stream['url'] not in urls, f'{s["id"]}: duplicate stream URL')
        urls.add(stream['url'])
    return s


def validate_catalogue(data):
    require(isinstance(data, dict) and set(data) == {'schemaVersion', 'stations'} and type(data['schemaVersion']) is int and data['schemaVersion'] == 1 and isinstance(data['stations'], list), 'Invalid v1 catalogue envelope')
    ids = set()
    for s in data['stations']:
        validate_station(s)
        require(s['id'] not in ids, f'Duplicate station ID: {s["id"]}')
        ids.add(s['id'])
    return data


def stream_label(url):
    path = urlsplit(url).path.lower()
    return 'HLS' if path.endswith('.m3u8') else 'PLS' if path.endswith('.pls') else 'Stream'


def collect(root):
    """Combine upstream services, reviewed inputs and local overrides."""
    base, _, _ = paths(root)
    rows, provenance = load_snapshot(root)
    registry_path = base / 'registry' / 'station_ids.json'
    registry = read(registry_path)
    require(isinstance(registry, dict) and all(isinstance(k, str) and isinstance(v, str) and ID.fullmatch(v) for k, v in registry.items()), 'Invalid station ID registry')
    require(registry.get('akashvani:1') == 'akashvani-vividh-bharati', 'Existing Vividh Bharati ID must be preserved')
    overrides = read(base / 'enrichment' / 'overrides.json')
    require(isinstance(overrides, dict), 'Invalid overrides')
    stations, metadata = {}, {}

    def add(station, source_info):
        validate_station(station)
        sid = station['id']
        require(sid not in stations, f'Duplicate active station ID {sid}; inspect registry or manual inputs')
        stations[sid] = station
        metadata[sid] = source_info

    for row in rows:
        # Upstream EPG IDs survive display name and stream URL changes.
        key = 'akashvani:' + row['epg_id']
        if key not in registry:
            proposed = 'akashvani-epg-' + row['epg_id']
            require(proposed not in registry.values(), f'ID already reserved: {proposed}')
            registry[key] = proposed
        sid = registry[key]
        source_info = {'source': {'provider': 'akashvani', 'externalId': row['epg_id']},
                       'broadcaster': 'Akashvani', 'countryCode': 'IN', 'region': row['state']}
        epg = row.get('epg_url')
        if valid_url(epg) and not epg.endswith('#'):
            source_info['programmeGuide'] = {'url': epg}
        add({'id': sid, 'name': row['name'], 'description': f'Akashvani | India | {row["language"]}',
             'country': 'India', 'language': row['language'], 'frequency': '',
             'streams': [{'label': stream_label(row['stream_url']), 'url': row['stream_url']}]}, source_info)

    for file in sorted((base / 'stations').glob('*/*.json')):
        code = file.parent.name
        require(re.fullmatch(r'[A-Z]{2}', code), f'Expected ISO country code directory: {file}')
        manual = validate_catalogue(read(file))
        for station in manual['stations']:
            sid = station['id']
            key = 'manual:' + sid
            require(not any(v == sid and k != key for k, v in registry.items()), f'Manual ID collides with reserved ID: {sid}')
            require(key not in registry or registry[key] == sid, f'Manual ID registry mismatch: {sid}')
            registry[key] = sid
            source_info = {'source': {'provider': 'manual', 'file': file.relative_to(root).as_posix()}, 'countryCode': code}
            side = base / 'provenance' / code / file.name
            if side.exists():
                record = read(side).get(sid)
                require(isinstance(record, dict) and record.get('countryCode') == code, f'Missing/mismatched provenance: {sid}')
                require('source' not in record, f'Provenance cannot overwrite source: {sid}')
                source_info['discovery'] = record
            add(station, source_info)

    for sid, override in overrides.items():
        require(isinstance(override, dict) and set(override) <= {'fields', 'preferredStreams', 'metadata'}, f'Invalid override for {sid}')
        if sid not in stations:
            # Keep enrichment for withdrawn stations in version control.
            if sid in registry.values():
                continue
            raise ValueError(f'Override refers to unknown station {sid}')
        station = stations[sid]
        fields = override.get('fields', {})
        require(isinstance(fields, dict) and set(fields) <= CORE - {'id', 'streams'}, f'Invalid field override for {sid}')
        station.update(fields)
        preferred = override.get('preferredStreams', [])
        require(isinstance(preferred, list), f'Invalid preferredStreams for {sid}')
        merged = []
        seen = set()
        # Keep the first occurrence of each URL so preferences stay first.
        for stream in preferred + station['streams']:
            require(isinstance(stream, dict) and set(stream) == {'label', 'url'} and text(stream['label']) and valid_url(stream['url']), f'Invalid stream override for {sid}')
            if stream['url'] not in seen:
                merged.append(stream)
                seen.add(stream['url'])
        station['streams'] = merged
        extra = override.get('metadata', {})
        require(isinstance(extra, dict) and not (set(extra) & {'source', 'countryCode'}), f'Invalid metadata override for {sid}')
        metadata[sid].update(extra)
        validate_station(station)
    return validate_catalogue({'schemaVersion': 1, 'stations': sorted(stations.values(), key=lambda s: s['id'])}), metadata, registry, provenance


def assets_for(catalogue, metadata):
    assets = {'catalogue-v1.json': encode(catalogue), 'metadata-v1.json': encode({'schemaVersion': 1, 'stations': metadata})}
    countries = {}
    for station in catalogue['stations']:
        code = metadata[station['id']]['countryCode']
        countries.setdefault(code, []).append(station)
    country_files = {}
    for code, stations in sorted(countries.items()):
        name = {'IN': 'india', 'AU': 'australia'}.get(code, code.lower()) + '-v1.json'
        assets[name] = encode({'schemaVersion': 1, 'stations': stations})
        country_files[code] = name
    m3u = ['#EXTM3U']
    for s in catalogue['stations']:
        for i, stream in enumerate(s['streams']):
            name = s['name'] if i == 0 else f'{s["name"]} ({stream["label"]})'
            m3u.extend([f'#EXTINF:-1,{name}', stream['url']])
    assets['stations.m3u'] = ('\n'.join(m3u) + '\n').encode('utf-8')
    return assets, country_files


def verify_asset(directory, manifest, filename):
    info = manifest['assets'][filename]
    data = (directory / filename).read_bytes()
    require(info['sha256'] == digest(data) and info['bytes'] == len(data), f'Checksum/size mismatch: {filename}')
    return data


def previous_release(directory):
    if directory is None:
        return None, {'schemaVersion': 1, 'stations': []}, {}
    manifest = read(directory / 'manifest-v1.json')
    validate_manifest(manifest)
    previous = validate_catalogue(json.loads(verify_asset(directory, manifest, 'catalogue-v1.json')))
    meta = json.loads(verify_asset(directory, manifest, 'metadata-v1.json'))['stations']
    return manifest, previous, meta


def changes(old, new, old_meta, new_meta):
    before = {s['id']: s for s in old['stations']}
    after = {s['id']: s for s in new['stations']}
    return {'added': sorted(after.keys() - before.keys()), 'withdrawn': sorted(before.keys() - after.keys()),
            'changed': sorted(k for k in before.keys() & after.keys() if before[k] != after[k] or old_meta.get(k) != new_meta.get(k))}


def next_version(previous, timestamp):
    day = dt.date.fromisoformat(timestamp[:10])
    prefix = f'{day.year:04d}.{day.month:02d}.{day.day:02d}'
    if previous:
        old = previous['catalogueVersion']
        require(re.fullmatch(r'\d{4}\.\d{2}\.\d{2}\.\d+', old), 'Invalid previous version')
        old_day, revision = old.rsplit('.', 1)
        require(prefix >= old_day, 'System clock precedes previous release')
        if prefix == old_day:
            return f'{prefix}.{int(revision) + 1}'
    return prefix + '.1'


def build(root, output, previous=None, timestamp=None):
    timestamp = timestamp or now()
    catalogue, metadata, registry, provenance = collect(root)
    old_manifest, old, old_meta = previous_release(previous)
    assets, country_files = assets_for(catalogue, metadata)
    content_hash = digest(encode({name: digest(data) for name, data in assets.items()}))
    write(root / 'catalogue' / 'registry' / 'station_ids.json', registry)
    if old_manifest and old_manifest['contentSha256'] == content_hash:
        print('No catalogue content change; no release needed.')
        return False
    version = next_version(old_manifest, timestamp)
    tag = 'catalogue-' + version
    assets['changes.json'] = encode({'previousVersion': old_manifest['catalogueVersion'] if old_manifest else None,
                                     'catalogueVersion': version, **changes(old, catalogue, old_meta, metadata)})
    info = {name: {'sha256': digest(data), 'bytes': len(data),
                   'url': f'https://github.com/{REPO}/releases/download/{tag}/{name}'} for name, data in assets.items()}
    manifest = {'publisher': 'Nabhakosha', 'schemaVersion': 1, 'catalogueVersion': version, 'releaseTag': tag,
                'publishedAt': timestamp, 'stationCount': len(catalogue['stations']), 'contentSha256': content_hash,
                'catalogues': {'all': 'catalogue-v1.json', 'countries': country_files}, 'assets': info,
                'sources': {'akashvani': provenance, 'manualStationCount': sum(x['source']['provider'] == 'manual' for x in metadata.values())}}
    require(not output.exists() or (output.is_dir() and not any(output.iterdir())), f'Output directory must be empty: {output}')
    output.mkdir(parents=True, exist_ok=True)
    for name, data in assets.items():
        (output / name).write_bytes(data)
    write(output / 'manifest-v1.json', manifest)
    validate_release(output)
    print(f'Built {version}: {len(catalogue["stations"])} stations; {len(assets) + 1} assets')
    return True


def validate_manifest(m):
    require(isinstance(m, dict) and set(m) == {'publisher', 'schemaVersion', 'catalogueVersion', 'releaseTag', 'publishedAt', 'stationCount', 'contentSha256', 'catalogues', 'assets', 'sources'}, 'Invalid manifest fields')
    require(type(m['schemaVersion']) is int and m['schemaVersion'] == 1 and m['publisher'] == 'Nabhakosha', 'Invalid manifest version or publisher')
    version = m['catalogueVersion']
    require(isinstance(version, str) and re.fullmatch(r'\d{4}\.\d{2}\.\d{2}\.[1-9]\d*', version), 'Invalid catalogue version')
    dt.date.fromisoformat(version[:10].replace('.', '-'))
    require(m['releaseTag'] == 'catalogue-' + version, 'Release tag/version mismatch')
    published = dt.datetime.fromisoformat(m['publishedAt'].replace('Z', '+00:00'))
    require(published.tzinfo is not None, 'Publication timestamp must include timezone')
    require(type(m['stationCount']) is int and m['stationCount'] > 0, 'Invalid station count')
    require(isinstance(m['contentSha256'], str) and re.fullmatch(r'[0-9a-f]{64}', m['contentSha256']), 'Invalid content digest')
    require(isinstance(m['assets'], dict) and {'catalogue-v1.json', 'metadata-v1.json', 'stations.m3u', 'changes.json'} <= m['assets'].keys(), 'Missing required release assets')
    for name, info in m['assets'].items():
        require(isinstance(info, dict) and set(info) == {'sha256', 'bytes', 'url'}, f'Invalid asset descriptor: {name}')
        require(isinstance(info['sha256'], str) and re.fullmatch(r'[0-9a-f]{64}', info['sha256']), f'Invalid checksum: {name}')
        require(type(info['bytes']) is int and info['bytes'] > 0, f'Invalid size: {name}')
        require(Path(name).name == name and info['url'] == f'https://github.com/{REPO}/releases/download/{m["releaseTag"]}/{name}', f'Invalid asset path: {name}')
    return m


def validate_release(directory):
    m = validate_manifest(read(directory / 'manifest-v1.json'))
    for name, info in m['assets'].items():
        require(Path(name).name == name and info['url'] == f'https://github.com/{REPO}/releases/download/{m["releaseTag"]}/{name}', f'Invalid asset path: {name}')
        verify_asset(directory, m, name)
    full = validate_catalogue(read(directory / 'catalogue-v1.json'))
    meta = read(directory / 'metadata-v1.json')
    require(meta['schemaVersion'] == 1 and set(meta['stations']) == {s['id'] for s in full['stations']}, 'Metadata identity mismatch')
    require(m['stationCount'] == len(full['stations']), 'Manifest station count mismatch')
    expected, country_files = assets_for(full, meta['stations'])
    require(m['catalogues'] == {'all': 'catalogue-v1.json', 'countries': country_files}, 'Country catalogue map mismatch')
    require(set(m['assets']) == set(expected) | {'changes.json'}, 'Asset inventory mismatch')
    for name, data in expected.items():
        require((directory / name).read_bytes() == data, f'Generated content mismatch: {name}')
    require(m['contentSha256'] == digest(encode({name: digest(data) for name, data in expected.items()})), 'Catalogue content digest mismatch')
    return m


def import_manual(root, source, country_code, country_name, filename):
    require(re.fullmatch(r'[A-Z]{2}', country_code), 'Country code must be two uppercase letters')
    require(re.fullmatch(r'[a-z0-9][a-z0-9_-]*\.json', filename), 'Invalid source filename')
    data = validate_catalogue(read(source))
    selected = [s for s in data['stations'] if s['country'] == country_name]
    require(bool(selected), f'No records with country {country_name!r}')
    dest = root / 'catalogue' / 'stations' / country_code / filename
    require(not dest.exists(), f'Refusing to overwrite {dest}; edit it deliberately')
    write(dest, {'schemaVersion': 1, 'stations': selected})
    print(f'Imported {len(selected)} unchanged station records to {dest}')


def resolve_playlist(url, timeout):
    # FFmpeg accepts HLS directly, but ordinary PLS/M3U files may only list URLs.
    path = urlsplit(url).path.lower()
    if not path.endswith(('.pls', '.m3u')):
        return [url]
    req = urllib.request.Request(url, headers={'User-Agent': 'Nabhakosha-catalogue/1'})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        raw = response.read(1_000_001)
        base = response.geturl()
    require(len(raw) <= 1_000_000, 'Playlist exceeds 1 MB')
    lines = raw.decode('utf-8-sig', 'replace').splitlines()
    if path.endswith('.pls'):
        entries = []
        for line in lines:
            match = re.match(r'\s*File(\d+)\s*=\s*(.+)', line, re.IGNORECASE)
            if match:
                entries.append((int(match[1]), match[2].strip()))
        targets = [v for _, v in sorted(entries)]
    else:
        if any(line.startswith('#EXT-X-') for line in lines):
            return [url]
        targets = [line.strip() for line in lines if line.strip() and not line.startswith('#')]
    targets = [urljoin(base, target) for target in targets]
    require(bool(targets) and all(valid_url(v) for v in targets), 'No valid HTTP audio targets in playlist')
    return targets[:5]


def probe(catalogue_path, output, location, limit=None, station_id=None, timeout=20):
    require(shutil.which('ffmpeg'), 'ffmpeg must be installed for audio decoding')
    data = validate_catalogue(read(catalogue_path))
    records = []
    selected = [s for s in data['stations'] if station_id is None or s['id'] == station_id]
    require(bool(selected), 'No matching stations')
    for s in selected[:limit]:
        for stream in s['streams']:
            item = {'stationId': s['id'], 'url': stream['url'], 'testedAt': now()}
            try:
                targets = resolve_playlist(stream['url'], timeout)
                item['status'] = 'decode_failed'
                for target in targets:
                    try:
                        # Require decoded PCM, not just HTTP success or a playlist.
                        result = subprocess.run(['ffmpeg', '-nostdin', '-hide_banner', '-loglevel', 'error',
                                                 '-protocol_whitelist', 'http,https,tcp,tls,crypto', '-i', target,
                                                 '-map', '0:a:0', '-t', '3', '-ac', '1', '-ar', '8000', '-f', 's16le', 'pipe:1'],
                                                capture_output=True, timeout=timeout)
                        item.update({'status': 'decoded' if result.returncode == 0 and len(result.stdout) >= 16000 else 'decode_failed',
                                     'decodedBytes': len(result.stdout), 'detail': result.stderr.decode('utf-8', 'replace')[-500:]})
                        if item['status'] == 'decoded':
                            break
                    except subprocess.TimeoutExpired:
                        item['status'] = 'timeout'
            except Exception as exc:
                item.update({'status': 'playlist_failed', 'detail': str(exc)})
            records.append(item)
    write(output, {'testLocation': location, 'results': records})
    print(dict(Counter(x['status'] for x in records)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('sync')
    p.add_argument('--allow-large-withdrawal', action='store_true')
    p = sub.add_parser('build')
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--previous', type=Path)
    p = sub.add_parser('validate')
    p.add_argument('directory', type=Path)
    p = sub.add_parser('import-manual')
    p.add_argument('source', type=Path)
    p.add_argument('--country-code', required=True)
    p.add_argument('--country', required=True)
    p.add_argument('--filename', required=True)
    p = sub.add_parser('probe')
    p.add_argument('catalogue', type=Path)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--location', required=True)
    p.add_argument('--limit', type=int)
    p.add_argument('--id')
    p.add_argument('--timeout', type=int, default=20)
    a = parser.parse_args()
    try:
        if a.command == 'sync':
            sync(a.root, a.allow_large_withdrawal)
        elif a.command == 'build':
            build(a.root, a.output, a.previous)
        elif a.command == 'validate':
            print(f'Valid release: {validate_release(a.directory)["catalogueVersion"]}')
        elif a.command == 'import-manual':
            import_manual(a.root, a.source, a.country_code, a.country, a.filename)
        elif a.command == 'probe':
            require(a.limit is None or a.limit > 0, 'Limit must be positive')
            require(a.timeout > 0, 'Timeout must be positive')
            probe(a.catalogue, a.output, a.location, a.limit, a.id, a.timeout)
    except Exception as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
