# Catalogue sources and attribution

## Akashvani

- Directory: https://github.com/codito/akashvani
- Upstream maintainer: codito
- Original broadcaster: Prasar Bharati / Akashvani
- Upstream catalogue licence: CC0 1.0 Universal (see the inherited LICENSE)
- Original directory format: `name`, `stream_url`, `state`, `language`, `epg_url`, `epg_id`

Nabhakosha preserves the original directory in the fork's `master` branch and consumes an independent snapshot pinned to an upstream commit. The source snapshot checksum is calculated over the normalised JSON written by the builder, rather than the Git blob or the raw HTTP response. The release manifest records the upstream commit where a refresh succeeds. If an initial refresh fails and the original fork file is used, provenance explicitly identifies the fork bootstrap instead of claiming a newly verified upstream commit.

Nabhakosha assigns stable station IDs and transforms the directory into Nabhavani's catalogue format. Blank EPG URLs and `#` placeholders do not become programme guide links. Shared stream URLs do not imply the associated services are identical.

## Manually maintained records

Australian stations are maintained under `catalogue/stations/AU/`. The original Nabhavani entries retain their existing IDs and streams. Additional files group stations by broadcaster or service type, with individual source references in the matching files under `catalogue/provenance/AU/`.

- ABC metro and regional services are listed at [ABC Local](https://www.abc.net.au/local). National services are listed by [ABC Listen](https://help.abc.net.au/hc/en-us/articles/360001145555-What-ABC-radio-stations-are-available-in-the-ABC-listen-app). The station records retain the source of the direct playlists.
- SBS lists all eight services, including SBS Radio 4 (PopLatino), at [SBS Audio](https://www.sbs.com.au/audio/radio).
- Southern Cross Austereo service names and markets are cross-checked against the [Hit Network station list](https://play.listnr.com/network/hit/radio-stations).
- Community station endpoints come from [4ZZZ](https://4zzz.org.au/listen-online), [Triple R](https://www.rrr.org.au/streaming-apps), [PBS](https://www.pbsfm.org.au/news/how-listen-pbs), and [FBi Radio](https://www.fbi.radio/).

## Local enrichment

The Vividh Bharati record preserves the existing Nabhavani station ID, description, country, language, frequency display and both stream URLs in their original order. The `1188 kHz AM` display is retained as supplied; current terrestrial broadcasting on that frequency has not been verified. The Waves stream remains labelled as a candidate. The catalogue does not mark either as independently tested during publication.

For additional terrestrial frequency, transmitter or historical metadata, cite the supporting source and distinguish current, historical and unverified information. A station's stream may represent a service with multiple terrestrial transmitters.

## Broadcast rights and testing

The licence of a source catalogue does not license the radio broadcasts themselves. Nabhakosha links to the broadcaster's publicly published stream URLs. Stream rights, restrictions and availability remain with their respective broadcasters. FFmpeg probe results are observations made at a specified time and network location; they are never used automatically to delete or disable station records.

## Additional station discovery

Radio Browser (https://www.radio-browser.info/) publishes community-collected station directory data into the public domain. Its API documentation is at https://docs.radio-browser.info/ and mirror-discovery guidance at https://api.radio-browser.info/. Directory data licensing does not grant rights to broadcaster audio or branding. The adapter records the submitted and resolved stream URLs, directory UUID, upstream check status, and the retrieval time. Upstream check status is not Nabhakosha playback verification.

The supplied Nabhavani station schema ZIP is the source for nine existing Australian entries and the four existing Akashvani display records. Existing frequencies are preserved as supplied; current terrestrial assignments have not been independently verified.

The additional candidate list carries per-record source URLs in `catalogue/candidates/curated-provenance.json`. Community-reported direct URLs are candidates, not authoritative broadcaster confirmations. RNZ and RTÉ references may require rechecking in a normal browser. The BBC and commercial radio entries in particular need geographical and service-identity review.
