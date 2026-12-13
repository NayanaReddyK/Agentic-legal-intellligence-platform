# Legal corpus provenance

`manifest.json` records where each local corpus came from, the identity of the downloaded file, its declared selection, license/attribution, and limits on using it. It is documentation and an integrity check; a matching checksum does not certify that a legal text is current or legally correct.

## Inspect local files

From the project root:

```powershell
python -m app.rag.corpus_manifest
```

The command reports whether each declared local file is present and, when present, verifies its byte count and SHA-256. It reports pending or absent sources without treating them as ingested.

## Verify before re-ingesting the Companies Act subset

Preview the local Parquet selection without changing Chroma:

```powershell
python -m app.rag.ingest_vaquill --parquet data/vaquill/in_central_legislation.parquet --title-contains "The Companies Act, 2013" --manifest-source vaquill_open_india_central_legislation --dry-run
```

Remove `--dry-run` to embed and upsert the selected provisions. The importer verifies the local file against the manifest and writes the manifest source ID, dataset release note, license, and attribution to each resulting record.

## Add an official Companies Rules PDF

The planned rules and verified source links are recorded under `mca_companies_act_rules_2014` in `manifest.json`. Download a PDF from its `official_url` into the matching `local_path` under `data/raw/statutes/company_rules/`. Check its title and date on the PDF itself before indexing; some India Code files are amendment instruments rather than consolidated rules. Prioritize the rule sets referenced by the current evaluation candidates: Incorporation (Rule 30), Share Capital and Debentures (Rules 4 and 17), Management and Administration (Rule 9 and Forms MGT-4/5/6), Accounts (Rules 3, 5, 6, 8 and 8A), Audit and Auditors (Rules 3, 4 and 11), and Meetings of Board and its Powers (Rule 16). Use the [MCA Rules e-Book](https://www.mca.gov.in/content/mca/global/en/acts-rules/ebooks/rules.html) to export the selected instruments. Where only a principal notification or amendment is available, label it as such and do not mark it current. The ingestion metadata scopes each rule to an `instrument_id`; candidate rule references use the same ID convention.

Preview extraction and rule-level chunking first:

```powershell
python -m app.rag.ingest_rules_pdf --title "Companies (Meetings of Board and its Powers) Rules, 2014" --dry-run
```

After checking the detected rules and titles, omit `--dry-run` to upsert into the `statutes` Chroma collection. Each chunk keeps the source title, official URL, local file path, PDF SHA-256, and attribution metadata. The file itself and Chroma database stay local and should not be committed.

Rules use an instrument-specific `act_id`/`instrument_id`, while `parent_act` points to the Companies Act, 2013. This keeps (for example) Rule 3 of the Accounts Rules distinct from Rule 3 of the Audit and Auditors Rules during result deduplication. The metadata still marks `currentness_verified` as false; do not treat a principal notification or amendment fragment as a complete current Rules text.

The importer currently requires a searchable PDF text layer and recognizable numbered rule headings. If the source is a scan, OCR it first and review extraction quality before ingestion. Rule numbering can be ambiguous in poorly structured PDFs, so inspect the dry-run output before writing vectors.

## Current scope and restrictions

- The central-legislation Parquet includes a 1,192-record Companies Act, 2013 subset labelled in force by the dataset. Its upstream snapshot identity is not verified against the local file. Check changes against India Code before claiming it is current.
- The MCA regulations Parquet contains notifications and amendment fragments. Its Companies Act-referenced rows have no publisher `source_url`; do not present it as a consolidated/current Rules collection.
- A partial local index of 3,584 chunks from that Parquet is stored in the separate `mca_regulatory_history` collection. Rules-related legal research queries search this collection as supplemental notification/amendment evidence. The imported metadata warns that it is not consolidated current Rules text; each matching record must be checked against the actual amendment and the relevant rule version. The full Vaquill filter is not yet indexed.
- The MCA e-Book is the planned primary route for the selected Companies Rules. It is marked `pending_acquisition` until files and their dates can be independently checked.
- Preserve the dataset's CC BY 4.0 attribution when redistributing its compilation or metadata. Do not commit raw legal datasets or Chroma indexes to this repository.
