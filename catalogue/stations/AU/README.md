# Australian stations

Keep the original Nabhavani records in `nabhavani-existing.json` with their
existing IDs and stream order. Use the broadcaster or service group files for
other v1 catalogue records.

For each addition, record the original stream source and any broadcaster
reference under the same station ID in the corresponding file in
`catalogue/provenance/AU/`. Check the station identity and test audio decoding
with `tools/nabhakosha.py probe` before adding it. Keep unreviewed endpoints in
`catalogue/candidates/`.
