# Live Demo Script & Viva Preparation (T-072 & T-073)

## 1. 5-Minute Live Demo Script
1. **Terminal Intelligence Demo (1 min):**
   ```powershell
   backend\.venv\Scripts\python.exe backend\scripts\demo_phase3.py
   ```
   Point out: 4 incoming reports -> 2 flood reports merged (0.22 km, 0.883 cosine sim) -> 3 canonical incidents -> 6-factor priority breakdown -> SciPy Hungarian optimal matching -> human dispatch approval.
2. **Command Center & GIS Map (`http://localhost:5173`, 2 min):**
   * Toggle **Live Pins** / **Heatmap** / **1.5km Clusters** on the Leaflet map.
   * Run **AI Filter** (`critical flood near yamuna`) and click **Situation Now**.
   * Select an incident -> show the **6-Factor Priority Formula** breakdown & **Override AI Classification** (with mandatory justification).
   * Click **Broadcast Alert** to push a live announcement banner.
3. **Resource Fleet & Field Rescue (1.5 min):**
   * Open **Resource Fleet** -> click **Run Hungarian Allocation** -> click **Approve Dispatch**.
   * Open **Field Rescue** -> show OpenStreetMap turn-by-turn route link, field notes, and **Mark Completed**.
4. **Analytics & Observability (30 sec):**
   * Open **Analytics** -> show dispatch latency, dedup noise reduction %, fleet utilization %, and **Export CSV**.

---

## 2. Viva Q&A Prep (Likely Committee Questions)

**Q1: Why did you return HTTP 202 on report submission instead of running AI right away?**
A: During disasters, thousands of reports arrive simultaneously. Running NLP/embeddings inside the HTTP handler would block FastAPI workers and cause timeouts. Returning HTTP 202 and queueing jobs on RabbitMQ keeps intake under ~30ms while AI workers scale independently.

**Q2: Why use a 6-factor linear priority formula instead of training a deep neural network to output priority?**
A: Emergency commanders must justify life-and-death triage decisions. A linear weighted sum (`0–100`) gives exact point contributions for severity, victims, life threat, waiting time, resource scarcity, and location risk—making it 100% auditable.

**Q3: Why use the Hungarian Algorithm instead of greedily assigning the nearest vehicle?**
A: Greedy assignment can strand a distant critical incident if a nearby vehicle is taken by a closer medium incident. `scipy.optimize.linear_sum_assignment` solves the global minimum-cost bipartite matching in $O(N^3)$ time while enforcing type compatibility penalties.

**Q4: How do you prevent the AI or LLM from making dangerous mistakes?**
A: Three guardrails: (1) AI/LLM/Hungarian outputs are advisory only—human authority approval is required for dispatch; (2) NL queries map to a Pydantic schema (`NaturalLanguageFilter`) and SQLAlchemy ORM, never raw SQL; (3) CV fusion can escalate severity upward, never downgrade a critical text report.

**Q5: How do you handle English + Hindi ("Hinglish") citizen reports at zero cost?**
A: Our TF-IDF + Logistic Regression classifiers are trained on bilingual English/Hinglish crisis vocabulary (`paani`, `aag`, `behosh`, `phanso`), and our embedding layer supports `paraphrase-multilingual-MiniLM-L12-v2` locally with an offline deterministic fallback.

**Q6: How do you prove the project works reliably?**
A: 150 automated pytest unit tests pass across auth, RBAC, ingestion, NLP, deduplication, priority, Hungarian allocation, WebSockets, CV fusion, NL queries, analytics, rate limiting, and OWASP security checks, alongside clean `ruff` and `oxlint` checks.
