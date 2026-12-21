# Nabhakosha

An independent catalogue of radio services and their public audio streams. Nabhavani uses the catalogue to discover stations without requiring a new application release. Other radio players can download the same catalogue or the M3U playlist.

Nabhakosha publishes links to broadcaster-hosted streams. It does not relay audio. A listed stream is not necessarily available at all times or from all countries.

## Downloads

The stable update entry point is the [latest release manifest](https://github.com/Marzogh/nabhakosha/releases/latest/download/manifest-v1.json). Each published manifest identifies a specific release and contains SHA-256 checksums and byte lengths for its assets. Download the catalogue using the version-specific URL in that manifest.

| File | Contents |
| --- | --- |
| `manifest-v1.json` | Version, publication date, counts, provenance, asset URLs and checksums |
| `catalogue-v1.json` | All stations in the Nabhavani schema version 1 format |
| `metadata-v1.json` | Source identifiers, regions, country codes and available programme guides, keyed by station ID |
| `india-v1.json` | Indian station records |
| `australia-v1.json` | Australian station records, once imported |
| `stations.m3u` | Playlist including primary and alternative stream URLs |
| `changes.json` | Added, changed and withdrawn station IDs compared with the previous release |

Additional countries receive their own subset as they are added. See [the schema](catalogue/schema/catalogue-v1.schema.json) and [manifest schema](catalogue/schema/manifest-v1.schema.json).

## Data sources

The Indian catalogue is derived from [codito/akashvani](https://github.com/codito/akashvani), an independently maintained directory of Akashvani stations. Prasar Bharati supplies the original radio streams and programme guides. The original Akashvani scraper and data live on `master`. Nabhakosha lives on `main` and builds from a separately validated upstream snapshot.

See [SOURCES.md](SOURCES.md) for attribution and the distinction between source data, overrides and playback results.

## Update the Akashvani mirror

Update the upstream-compatible `master` separately from `main`:

```sh
git switch master
git pull --ff-only https://github.com/codito/akashvani.git master
```

## Build locally

Python 3.10 or later is sufficient. No third-party Python packages are required to build or validate a release. The committed snapshot in `catalogue/upstream/` supports offline builds. Run `sync` to refresh it from Codito’s Akashvani repository.

```sh
python -m unittest discover -s tests -v
python tools/nabhakosha.py sync
python tools/nabhakosha.py build --output .nabhakosha-build
python tools/nabhakosha.py validate .nabhakosha-build
```

Use a new or empty output directory. To generate a change-only release relative to an earlier release, download that release's manifest, full catalogue and metadata into a directory and pass `--previous PATH` to `build`. No new output is generated when the station content has not changed. Calendar versions use UTC dates plus a revision number (`YYYY.MM.DD.N`).

## Add stations

Use `catalogue/stations/<ISO country code>/<source>.json` for manually maintained or independently generated station records. Each file uses the existing Nabhavani v1 envelope and fields. Preserve existing IDs and keep the first stream as the preferred stream. An empty frequency or language string means the information is not supplied. A country code is taken from the source directory.

To import the Australian records from an existing Nabhavani catalogue export:

```sh
python tools/nabhakosha.py import-manual /path/to/nabhavani-catalogue.json --country-code AU --country Australia --filename existing.json
```

The import copies only the selected country records, preserving their exact IDs, descriptions, frequencies and stream lists. It refuses to overwrite an existing source file. New automated sources can generate the same input format; no change to the published schema is required.

The permanent registry in `catalogue/registry/station_ids.json` associates upstream EPG IDs and manual IDs with published station IDs. Never delete withdrawn entries or reuse their IDs for a different service. If an upstream identifier changes, review the change and add a deliberate alias to the existing published ID before the next release. Two simultaneously active entries cannot share a published ID. A change in a name or stream URL does not change its ID.

Use `catalogue/enrichment/overrides.json` to supply verified corrections, extra metadata and preferred or alternative streams. Preferred streams appear first, followed by the remaining upstream streams. Unknown metadata is kept out of the core station schema. Regional details and available programme guides are published separately in `metadata-v1.json`.

## Publication and stream checks

The `main` branch is the publishing branch. Its GitHub Actions workflow checks for upstream changes daily and can be run manually. A successful refresh retrieves the JSON from a specific upstream commit. Failed or invalid refreshes preserve the last valid snapshot. Large withdrawals (more than the greater of ten stations or ten percent of the previous catalogue) require explicit review and approval through the manual workflow input. A release is created only when the published station content changes.

The separate stream-check workflow tests actual audio decoding using FFmpeg, weekly and on demand. It reports failures without removing any station. Results refer only to the time and network location where the test was run; they do not guarantee reception elsewhere. The results are downloadable workflow artifacts rather than catalogue changes.

For a local check, install FFmpeg and run:

```sh
python tools/nabhakosha.py probe .nabhakosha-build/catalogue-v1.json --id akashvani-vividh-bharati --location "Brisbane, Australia" --output stream-results.json
```

Use `--limit 5` to test a small initial set. The decoder resolves ordinary PLS/M3U playlists and accepts HLS directly. A decoded result requires at least one second of PCM audio. This is a short connectivity check, not a long-duration stability test or a substitute for testing in Nabhavani's libmpv player.

## Discover additional stations

The initial discovery collection contains 178 sourced candidates (152 Australia, 13 United Kingdom, 5 Ireland, 4 Germany, 4 New Zealand). See `catalogue/candidates/curated-provenance.json` for sources. These are not verified playable streams. The nine Australian stations from the supplied Nabhavani catalogue are already in the published input tree. Four existing Indian station IDs and display fields are mapped to their corresponding Akashvani entries.

The Radio Browser adapter is independent of the Akashvani synchronisation. It retrieves up to 100 working-reported entries per country by default, across 39 configured countries. It uses DNS mirror discovery and failover, and stores a separate last successful candidate snapshot for each country. Radio Browser's `lastcheckok` is a third-party check; it does not establish playback from Australia. A failed country refresh leaves the prior snapshot unchanged and exits nonzero if any requested country failed. Increase the limit to deepen a country search (maximum 1000 per request). The default list is a starting collection, not an exhaustive worldwide import.

```sh
python tools/radio_browser.py refresh --countries AU NZ IN GB IE --limit 100
python tools/radio_browser.py review --output .nabhakosha-review
```

`candidates-v1.json` is a Nabhavani-compatible test catalogue; `review.json` records upstream check metadata and possible duplicate IDs, names and exact URLs. No automatic deletion or merging is performed. A shared stream can represent different legitimate services. Review the broadcaster and URL before testing. Do not send unreviewed community-supplied URLs to privileged or internal-network environments; the syntactic public-host check does not resolve DNS, inspect redirects or sandbox audio decoding. The discovery workflow only downloads directory data, never connects to candidate streams.

For a reviewed candidate, use the existing local FFmpeg probe:

```sh
python tools/nabhakosha.py probe .nabhakosha-review/candidates-v1.json --id rnz-national --location 'Australia, local network' --output .nabhakosha-review/rnz-probe.json
python tools/radio_browser.py promote --ids rnz-national --probe-results .nabhakosha-review/rnz-probe.json
python tools/nabhakosha.py build --output .nabhakosha-build
```

Promotion normally requires a matching decoded endpoint, and retains only the decoded URLs in their original preference order. A maintainer can explicitly approve an untested record with `--allow-untested` or a reviewed shared URL/name with `--allow-duplicates`. Neither option marks untested streams as decoded. Promotion preserves discovery provenance and freezes the chosen station record in country-specific reviewed inputs. Radio Browser IDs use the service UUID; changes to name or URL do not change the ID. The published registry retains reserved IDs. Refresh does not overwrite approved stations. To update a published candidate, review and edit its existing record and provenance rather than promote it again. If a duplicate is actually an existing station, add any verified alternative to that existing record instead of creating a new ID.

The optional manual `Discover Radio Browser candidates` GitHub Actions workflow retrieves snapshots and produces a review artifact. Download its snapshot files and place them in `catalogue/candidates/radio-browser/` to continue review locally. The workflow cannot publish or write to the repository. Only reviewed/promoted records are included by the existing release workflow. There is no automatic global import.
