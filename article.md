# Why I Wired Hindsight Into Our Kubernetes Deploy Guardrails

Every on-call engineer has lived through the same Tuesday afternoon: a service starts throwing 500s, someone suggests restarting the pods to clear stuck connections, and ten minutes later the restart triggers a retry storm that takes down the database. Six months later, a different engineer on the same team proposes the exact same restart—or ships a deployment manifest with `DB_POOL_SIZE=15`—because the post-mortem is buried in a Confluence folder nobody searches during an outage.

Stateless incident bots do not fix this. They summarize the current Slack thread, hallucinate a generic checklist, and forget everything the moment the channel is archived. To make an incident system actually learn across outages, I built **DejaVu Ops** around [Hindsight](https://github.com/vectorize-io/hindsight), combining persistent [agent memory](https://vectorize.io/what-is-agent-memory) with a deterministic pre-merge Kubernetes capacity guardrail.

Here is how the architecture hangs together, why I separated advisory memory from blocking CI checks, and what actually changed when we moved from stateless prompts to `retain`, `recall`, and `reflect`.

## How the System Hangs Together

DejaVu Ops splits incident intelligence into three distinct paths with strict authority boundaries:

1. **Incident Memory & Live Pipeline:** Ingests events from Slack, manual notes, and locally redacted screen captures. A FastAPI pipeline extracts structured observations, actions, and outcomes, stores timeline records in Supabase, and retains every event into a Hindsight memory bank.
2. **Reviewed Incident Companion:** Engineers curate lessons in an Experience Library and explicitly approve them for a `service` and `environment` scope. When an active incident proposes a new action, the companion retrieves both scoped approved lessons and Hindsight memories, then records team `Useful` / `Irrelevant` feedback back into Hindsight.
3. **Deterministic Pre-Merge Guardrail:** A standalone evaluator (`tools/dejavu_guardrail.py`) checks proposed Kubernetes deployment manifests against a service's verified database connection budget before merge. No LLM is involved in the `PASS`/`FAIL` verdict.

That separation is deliberate. An agent with memory should surface context fast, warn you when an action resembles a past mistake, and synthesize what worked before—but it should never silently promote an unreviewed chat message into a blocking CI rule.

## Making Incident Memory Central With Hindsight

Most RAG-style incident tools fail because they treat a post-mortem as a static PDF chunk. What you actually need during an outage is temporal, entity-aware recall that connects *what happened*, *what action someone tried*, *what broke next*, and *whether the team found that advice useful*.

In `backend/app/services/hindsight_service.py`, I wrapped the [Hindsight documentation](https://hindsight.vectorize.io/) SDK (`hindsight-client`) around a dedicated `dejavu-ops` memory bank:

```python
async def retain_event(
    self,
    incident_id: str,
    event_type: str,
    content: str,
    *,
    actor: Optional[str] = None,
    source: Optional[str] = None,
) -> Dict[str, Any]:
    summary = (
        f"[{event_type.upper()}] (incident={incident_id}, actor={actor or 'unknown'}, "
        f"source={source or 'unknown'}): {content}"
    )
    return await self.retain_text(
        summary,
        context=f"incident:{incident_id}",
        tags=[f"incident:{incident_id}", f"event_type:{event_type}"],
        metadata={
            "incident_id": str(incident_id),
            "event_type": str(event_type),
            "actor": str(actor or ""),
            "source": str(source or ""),
        },
    )
```

Whenever `EventPipeline` processes a text event or an OCR-redacted screenshot, it calls `self._retain_in_hindsight(incident_id, event)`. The moment an engineer proposes an `ACTION` event, the pipeline queries Hindsight before the action is even executed:

```python
async def _recall_from_hindsight(self, incident_id: UUID, event) -> list:
    try:
        memories = await self.hindsight.recall_for_action(event.content, limit=3)
        if memories:
            await ws_manager.broadcast_to_incident(
                str(incident_id),
                {
                    "type": "hindsight_recall",
                    "data": {
                        "incident_id": str(incident_id),
                        "action": event.content,
                        "memories": memories,
                    },
                },
            )
        return memories
    except Exception as exc:
        logger.warning("Hindsight recall failed: %s", exc)
        return []
```

Two design details made this practical in production:

* **Per-loop client binding:** Async HTTP clients in `aiohttp` bind to the active event loop. Keying the `Hindsight` client instance by `(base_url, api_key, id(loop))` prevented `Event loop is closed` errors across worker threads and test runners.
* **Closing the feedback loop:** When an engineer approves a lesson in `ExperienceAdvisor.review` or clicks **Useful / Irrelevant** in `ExperienceAdvisor.feedback`, we call `retain_lesson` and `retain_feedback`. Memory is not write-once; human judgment becomes part of the memory bank that `arecall` and `areflect` reason over next time.

## Before and After: What Actually Changes

To see why persistent memory matters, compare what happens when an engineer types:

> `Deploying checkout-api: increase PostgreSQL DB_POOL_SIZE to 15 during rollout to clear connection exhaustion.`

**Without Hindsight (Stateless):**
A generic LLM sees "connection exhaustion" and "increase DB_POOL_SIZE to 15" and replies with boilerplate advice: *"Consider tuning pool timeouts, checking slow queries, and monitoring CPU."* It has no idea that `checkout-api` shares `postgres-primary` with a hard 160-connection reservation, or that a rollout surge multiplies pod count.

**With Hindsight (`arecall` + `areflect`) + Deterministic Guardrail:**
1. **Recall & Reflect:** `POST /api/hindsight/recall` surfaces the retained world/observation memory from the prior `checkout-api` incident (`DB_POOL_SIZE=15` during rollout surge exceeded 160 connections), and `POST /api/hindsight/reflect` synthesizes a grounded warning referencing the exact prior failure.
2. **Deterministic Pre-Merge Check:** Even if someone ignores the advisory warning, `tools/dejavu_guardrail.py` evaluates the Kubernetes YAML deterministically:
   * `replicas = 13`, `maxSurge = 4` → `planned pods = 17`
   * `17 × 15 = 255 > 160` → **FAIL** (95 connections over budget, pointing to `DB_POOL_SIZE` at line 28).
   * Suggested fix: `DB_POOL_SIZE: "9"` → `17 × 9 = 153 <= 160` → **PASS** (7 connections spare).

The memory layer catches the operational pattern in real time during the incident; the guardrail enforces the math before the next bad config ever merges.

## Privacy Boundaries in Screen Capture

On-call engineers paste stack traces and share dashboards full of credentials and customer emails. Sending raw screenshots to a vision model is a non-starter for most production teams.

In `agents/screen-capture/capture.py` and `backend/app/services/privacy_pipeline.py`, OCR and redaction run locally before any text leaves the machine. Uploaded images are OCR'd and redacted on the API host, and any failure in the privacy pipeline rejects the capture outright rather than falling back to raw pixels. Only sanitized text reaches `EventPipeline` and Hindsight.

## Honest Limitations and Lessons Learned

Building this taught me three things worth sharing if you are wiring agent memory into DevOps workflows:

1. **Advisory memory and blocking CI must stay separate.** Let Hindsight `retain`, `recall`, and `reflect` inform the engineer in real time, but require explicit human review and deterministic math before blocking a pull request.
2. **One well-modeled failure class beats ten vague heuristics.** Our executable guardrail currently models one failure class: rollout connection-pool demand (`(replicas + maxSurge) × DB_POOL_SIZE <= allocation`). It intentionally flags unresolved `valueFrom` refs or HPAs for human review rather than guessing.
3. **Always design an offline fallback.** When `HINDSIGHT_BASE_URL` is unset, `HindsightMemoryService` switches to a deterministic local store so all 298 backend tests run offline in ~11 seconds without external API flakes.

Code that forgets its own outages is doomed to repeat them. Combining Hindsight's `retain`/`recall`/`reflect` loop with human-reviewed guardrails turns painful Tuesday afternoons into institutional memory that actually sticks.
