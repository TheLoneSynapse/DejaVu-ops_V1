"""Example 2: Registering a reviewed custom IncidentSource extension."""

from dejavu_ops import DejaVuClient, IncidentMemoryRecord


class StaticPostMortemSource:
    name = "static-postmortems"

    def fetch_incidents(self):
        return [
            IncidentMemoryRecord(
                incident_id="pm-2026-01",
                title="Orders API deadlock under batch updates",
                service="orders-api",
                environment="prod",
                symptoms=["SQLSTATE 40P01", "deadlock"],
                error_signatures=["deadlock", "sqlstate_40p01"],
                technology_tags=["postgresql", "go"],
                verified_root_cause="Inconsistent lock ordering",
                evidence_references=[{"ref_id": "pm-ev-1", "kind": "postmortem", "summary": "pg log 40P01", "verified": True}],
                provenance={"source_system": "static-postmortems", "is_synthetic": True},
                verification_status="synthetic",
            )
        ]


client = DejaVuClient()
client.extensions.register_source(StaticPostMortemSource(), reviewed=True)
imported = client.import_from_source("static-postmortems")
print(f"Imported {len(imported)} incident(s):", [r.incident_id for r in imported])
