# Mexico SAT 69-B Checker — EFOS Blacklist & RFC Compliance API

Check **Mexican RFCs** and **company names (razón social)** against the official **SAT Article 69-B CFF list** ("Listado completo" of EFOS, companies presumed to issue simulated invoices / *facturas apócrifas*). Get one flat, typed JSON answer per query: `Presunto`, `Desvirtuado`, `Definitivo`, `Sentencia Favorable` or `NOT_LISTED`, with SAT office number and SAT / DOF publication dates.

Built for **KYC, supplier due diligence, accounts payable, CFDI validation and AI agents (MCP)**. Pay only per RFC checked.

## Why this Actor

- **Official source only**: the SAT Open Data portal (`Listado_completo_69-B.csv`, linked from [sat.gob.mx Datos Abiertos](https://www.sat.gob.mx/minisitio/DatosAbiertos/contribuyentes_publicados.html)).
- **Fast and cheap**: the ~15,000-row CSV is cached for 24 h in a Key-Value Store (`SAT_69B_CACHE`) and revalidated with ETag, so most runs never re-download it. No browser, 256 MB of memory.
- **AI-agent ready**: one or two input fields are enough; flat JSON output with no HTML, no nested objects.
- **Fuzzy company search**: accent-, case- and legal-suffix-insensitive (`S.A. de C.V.`, `S. de R.L.`, `S.C.` …).
- **Dates in ISO 8601, Mexico Central Time** (`2026-10-20T00:00:00-06:00`).

## Pricing (Pay-Per-Event)

| Event | When it is charged | Price |
|---|---|---|
| `rfc-check` | Each result item returned (an RFC match, a name match or a `NOT_LISTED` answer) | **$0.005** ($5 per 1,000) |
| `apify-actor-start` | Once per run (synthetic) | Apify default |

The Actor stops cleanly as soon as your maximum charge per run is reached.

## Input

| Field | Type | Default | Description |
|---|---|---|---|
| `rfcs` | array of strings | `[]` | RFCs to check (12 chars for companies, 13 for individuals). |
| `companyNames` | array of strings | `[]` | Optional partial/fuzzy taxpayer-name search. |
| `includeNotFound` | boolean | `true` | Also return clean queries as `NOT_LISTED`. |
| `maxMatchesPerName` | integer | `5` | Max records returned per company name. |
| `fuzzyThreshold` | integer | `88` | Minimum fuzzy similarity (0–100). |
| `forceRefresh` | boolean | `false` | Bypass the 24 h cache. |

At least one of `rfcs` or `companyNames` is required.

```json
{
  "rfcs": ["ABC010101AB1", "XYZ9912319Z9"],
  "companyNames": ["comercializadora aguila"],
  "includeNotFound": true
}
```

## Output

One item per result:

```json
{
  "query": "ABC010101AB1",
  "match_type": "EXACT_RFC",
  "rfc": "ABC010101AB1",
  "taxpayer_name": "COMERCIALIZADORA EJEMPLO, S.A. DE C.V.",
  "status": "Definitivo",
  "sat_office_number": "500-05-2020-9999",
  "sat_publication_date": "2020-07-03T00:00:00-06:00",
  "dof_publication_date": "2020-07-20T00:00:00-06:00",
  "checked_at": "2026-12-09T10:49:59-06:00",
  "source_url": "https://wu1agsprosta001.blob.core.windows.net/agsc-publicaciones/Datos_abiertos/Documents_AGAFF/Listado_completo_69-B.csv"
}
```

(Example values are illustrative.)

| Field | Meaning |
|---|---|
| `match_type` | `EXACT_RFC`, `PARTIAL_NAME`, `FUZZY_NAME`, `NO_MATCH`, `INVALID_RFC` |
| `status` | `Presunto`, `Desvirtuado`, `Definitivo`, `Sentencia Favorable`, `NOT_LISTED` |
| `sat_office_number` | SAT global office (*oficio global*) number for the **current** status |
| `sat_publication_date` | Publication on the SAT website for the current status |
| `dof_publication_date` | Publication in the Diario Oficial de la Federación (DOF) for the current status |

## Use with AI agents (MCP)

Connect any MCP client (Claude, Cursor, VS Code…) to Apify's MCP server and expose this Actor as a tool:

```json
{
  "mcpServers": {
    "apify": {
      "url": "https://mcp.apify.com/?tools=mibaowlaw/mx-sat-69b-checker",
      "headers": { "Authorization": "Bearer YOUR_APIFY_TOKEN" }
    }
  }
}
```

Then ask: *"Check whether RFC ABC010101AB1 is on Mexico's SAT 69-B EFOS list."*

## Call it via API

```bash
curl -X POST "https://api.apify.com/v2/acts/mibaowlaw~mx-sat-69b-checker/run-sync-get-dataset-items?token=YOUR_APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"rfcs":["ABC010101AB1"]}'
```

## Notes

- Data reflects the latest file the SAT publishes (usually monthly / bi-weekly). `checked_at` is when your query ran.
- `NOT_LISTED` means the RFC is not in the 69-B list. It is not a full tax-compliance opinion (*opinión de cumplimiento 32-D*).
- Only public data from official Mexican government open-data portals is processed.

**Keywords:** Mexico, SAT, RFC, 69-B, EFOS, EDOS, CFF, DOF, facturas apócrifas, operaciones simuladas, lista negra SAT, compliance, KYC, due diligence, CFDI.
---

## More Mexico Public Data Actors (MCP-Ready)

All Actors in this suite run on lightweight HTTP (no browser overhead), return flat JSON with ISO 8601 timestamps (`UTC-6`), and support Pay-Per-Event pricing with `Limited permissions` for AI agents via `https://mcp.apify.com`.

| Actor | Official Source | Best For | Pricing (Free Tier) |
| :--- | :--- | :--- | :--- |
| **[Mexico SAT 69-B EFOS Blacklist Checker](https://apify.com/mibaowlaw/mx-sat-69b-checker)** | SAT (Art. 69-B CFF) | RFC compliance, KYC, supplier due diligence | `$5.00 / 1,000` checks |
| **[Mexico DOF Intelligence Scraper](https://apify.com/mibaowlaw/mx-dof-intelligence-scraper)** | Diario Oficial de la Federación | Daily regulatory monitoring & clean Markdown for RAG | `$10.00 / 1,000` documents |
| **[Mexico Gas Prices API (CNE)](https://apify.com/mibaowlaw/mx-fuel-prices-cne)** | CNE (ex-CRE) Open Data | Current Magna, Premium & Diesel prices by GPS radius or state | `$2.00 / 1,000` stations |
| **[Mexico Government Tenders API (ComprasMX)](https://apify.com/mibaowlaw/mx-comprasmx-tenders-scraper)** | ComprasMX Open Data | Federal *licitaciones públicas*, CUCoP codes & deadlines | `$15.00 / 1,000` tenders |
| **[Mexico Trademark Search API (IMPI)](https://apify.com/mibaowlaw/mx-impi-trademark-monitor)** | IMPI Marcanet 2.0 | Brand clearance, Nice class lookup & expiration tracking | `$20.00 / 1,000` records |
| **[Mexico B2B Leads API (INEGI DENUE)](https://apify.com/mibaowlaw/mx-inegi-denue-prospector)** | INEGI DENUE (5M+ businesses) | B2B prospecting by SCIAN activity, state or GPS radius | `$3.00 / 1,000` leads |
| **[Mexico Gas Prices API & MCP Server](https://apify.com/mibaowlaw/mexico-gas-prices-mcp-server-live-cne-fuel-prices-by-station)** | CNE + INEGI DENUE | Price trends, price changes, city rankings and station reports for AI agents | from `$0.01` per tool call |
| **[Home Depot Mexico Scraper & API](https://apify.com/mibaowlaw/home-depot-mexico-mcp-server-prices-stock-by-store-deals)** | homedepot.com.mx public catalog | Prices, promotions and stock by store | `$2.00 / 1,000` products |
## Privacy, Security & Data Handling

* **Zero external data transmission:** Your input RFCs and company names are **never** sent to third-party servers. The Actor downloads the official public SAT Art. 69-B CSV directly from `sat.gob.mx` and performs all matching locally in memory inside your isolated Apify container.
* **No data retention by the developer:** Results are written exclusively to your private Apify Dataset. The Actor developer has zero access to your inputs, RFC lists, or execution outputs.
* **Limited permissions:** Runs with Apify's `Limited permissions` mode (no access to other resources in your Apify account).
* **Official source & disclaimer:** Data is sourced directly from Mexico's official SAT Art. 69-B public registry. Results are intended for automated KYC, supplier screening, and compliance monitoring, and should be verified against the official DOF/SAT publication for formal legal determinations.
