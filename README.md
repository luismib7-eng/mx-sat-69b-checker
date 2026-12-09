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
      "url": "https://mcp.apify.com/?tools=YOUR_USERNAME/mx-sat-69b-checker",
      "headers": { "Authorization": "Bearer YOUR_APIFY_TOKEN" }
    }
  }
}
```

Then ask: *"Check whether RFC ABC010101AB1 is on Mexico's SAT 69-B EFOS list."*

## Call it via API

```bash
curl -X POST "https://api.apify.com/v2/acts/YOUR_USERNAME~mx-sat-69b-checker/run-sync-get-dataset-items?token=YOUR_APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"rfcs":["ABC010101AB1"]}'
```

## Notes

- Data reflects the latest file the SAT publishes (usually monthly / bi-weekly). `checked_at` is when your query ran.
- `NOT_LISTED` means the RFC is not in the 69-B list. It is not a full tax-compliance opinion (*opinión de cumplimiento 32-D*).
- Only public data from official Mexican government open-data portals is processed.

**Keywords:** Mexico, SAT, RFC, 69-B, EFOS, EDOS, CFF, DOF, facturas apócrifas, operaciones simuladas, lista negra SAT, compliance, KYC, due diligence, CFDI.
