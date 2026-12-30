"""Apify orchestrator: input -> cached SAT 69-B index -> flat results charged per `rfc-check` event."""

from __future__ import annotations

from collections.abc import Iterator

from apify import Actor

from .models import ActorInput, CheckResult
from .scraper import CACHE_STORE_NAME, Index69B, load_csv_bytes, make_client, now_mx_iso, parse_csv

EVENT_NAME = "rfc-check"


def iter_results(index: Index69B, cfg: ActorInput, checked_at: str) -> Iterator[CheckResult]:
    seen: set[str] = set()
    for q in cfg.rfcs:
        if not q or not q.strip() or q.strip().upper() in seen:
            continue
        seen.add(q.strip().upper())
        yield from index.check_rfc(q.strip(), include_not_found=cfg.include_not_found, checked_at=checked_at)
    for q in cfg.company_names:
        if not q or not q.strip():
            continue
        yield from index.search_name(
            q.strip(),
            limit=cfg.max_matches_per_name,
            threshold=cfg.fuzzy_threshold,
            include_not_found=cfg.include_not_found,
            checked_at=checked_at,
        )


async def main() -> None:
    async with Actor:
        cfg = ActorInput.model_validate(await Actor.get_input() or {})
        if not cfg.rfcs and not cfg.company_names:
            await Actor.fail(status_message="Provide at least one value in 'rfcs' or 'companyNames'.")
            return

        store = await Actor.open_key_value_store(name=CACHE_STORE_NAME)
        async with make_client() as client:
            raw, origin = await load_csv_bytes(store, client, force_refresh=cfg.force_refresh)
        records = parse_csv(raw)
        Actor.log.info("SAT 69-B list loaded from %s: %d records", origin, len(records))
        index = Index69B.build(records)

        checked_at = now_mx_iso()
        pushed = 0
        for result in iter_results(index, cfg, checked_at):
            charge = await Actor.push_data(result.model_dump(mode="json"), charged_event_name=EVENT_NAME)
            pushed += 1
            if charge is not None and charge.event_charge_limit_reached:
                Actor.log.info("Max charge limit reached after %d results; stopping cleanly.", pushed)
                await Actor.set_status_message(f"Stopped at charge limit after {pushed} results.", is_terminal=True)
                break
        else:
            await Actor.set_status_message(f"Done: {pushed} results ({len(records)} SAT 69-B records, source: {origin}).", is_terminal=True)
