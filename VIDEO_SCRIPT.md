# 3-Minute Demo Video Script — DejaVu Ops

## 5 Clickable YouTube Title Ideas
1. I Gave My Incident Bot Persistent Memory With Hindsight (And Blocked Bad Deploys)
2. Why Stateless Incident Bots Repeat Outages—And How Hindsight Fixes It
3. How I Wired Hindsight Agent Memory Into Kubernetes Pre-Merge Guardrails
4. My DevOps Agent Remembers Past Outages Better Than Our Post-Mortems
5. Building an Incident Response Agent That Actually Learns With Hindsight

---

## Script (Target: ~3 minutes, 1080p screen recording + voiceover)

### 1. Quick Intro (0:00 – 0:30)
* **On Screen:** Show the DejaVu Ops UI (`http://localhost:3000`) and `README.md` / architecture diagram.
* **Narration:**
  > "Hey, I'm [Your Name], and this is **DejaVu Ops**. Every on-call team has the same problem: you survive a production outage, write a post-mortem, and three months later someone makes the exact same mistake because nobody remembers it in the heat of the moment. I built DejaVu Ops with **Hindsight** so our incident response system actually remembers past failures, recalls them before a risky action runs, and turns reviewed lessons into pre-merge Kubernetes guardrails."

### 2. The Problem Without Memory (0:30 – 1:00)
* **On Screen:** Open `backend/app/services/hindsight_service.py` or a terminal showing a generic stateless prompt vs. `HindsightMemoryService`.
* **Narration:**
  > "Without persistent memory, an AI assistant looking at 'checkout-api has DB connection exhaustion, let's set DB_POOL_SIZE to 15' just gives generic advice—'check slow queries, tune timeouts.' It doesn't know that `checkout-api` shares a 160-connection budget on `postgres-primary`, or that a rollout surge multiplies pod count."

### 3. Live Demo: Retain, Recall, Reflect & Guardrail (1:00 – 2:30)
* **On Screen (Part A — Retain & Recall):**
  * Show `GET /api/hindsight/status` in Swagger (`http://localhost:8000/docs`) or terminal (`"mode": "hindsight", "bank_id": "dejavu-ops"`).
  * Trigger `POST /api/hindsight/retain` (or submit an event in **Incidents** UI) retaining the `checkout-api` `DB_POOL_SIZE=15` outage.
  * Trigger `POST /api/hindsight/recall` and `POST /api/hindsight/reflect` to show Hindsight returning the retained world/observation memories and synthesizing the exact warning.
* **Narration:**
  > "Here's Hindsight running live. Every incident event, approved lesson, and team `Useful` or `Irrelevant` feedback is retained in our `dejavu-ops` bank via `aretain` in `hindsight_service.py`. Now when an engineer proposes a deployment action, `EventPipeline` calls `arecall` and `areflect`—and immediately surfaces the exact prior outage where `DB_POOL_SIZE=15` blew past 160 connections."
* **On Screen (Part B — Pre-Merge Guardrail):**
  * Switch to **Deploy check** in the UI (`http://localhost:3000`) or run `python tools/dejavu_guardrail.py demo --rules .dejavu/rules` in terminal.
  * Show **Unsafe rollout** failing (`17 x 15 = 255 > 160`, line 28 `DB_POOL_SIZE: "15"`) and the suggested fix (`DB_POOL_SIZE: "9"` -> `17 x 9 = 153 <= 160` **PASS**).
* **Narration:**
  > "And because advisory memory shouldn't silently block production, reviewed lessons become deterministic pre-merge rules. Here our guardrail catches `17 surge pods × 15 = 255 > 160`, highlights the exact YAML line, and previews the fix at `9` connections per pod, passing at `153 <= 160`."

### 4. Key Takeaway (2:30 – 3:00)
* **On Screen:** Show `backend/.venv/bin/python -m pytest backend/tests -q` passing (298 passed) and the Hindsight GitHub/repo screen.
* **Narration:**
  > "The biggest takeaway for me: separate fast, adaptive memory from deterministic enforcement. Hindsight handles the messy cross-incident recall and learns from team feedback, while the guardrail enforces the hard math before merge. Thanks for watching—links to the repo and Hindsight are in the description."
