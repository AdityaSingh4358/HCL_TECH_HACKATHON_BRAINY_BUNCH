# ResolveIQ AI Evaluation Report

- **Generated At:** `2026-12-10T09:25:57.220804Z`
- **Historical Retrieval Index:** `data\historical_tickets.json` (200 tickets)
- **Separate Evaluation Dataset:** `data\evaluation_dataset.json` (40 incoming tickets; verified zero overlap)
- **Embedding Model:** `sentence-transformers/all-MiniLM-L6-v2`
- **Configured Groq Model:** `llama-3.3-70b-versatile`
- **Live Groq Stages Executed:** `False`

---

## 1. Classification Quality
- **Status:** Not executed (`GROQ_API_KEY not configured or --live-groq not enabled; classification metrics not fabricated.`)

## 2. Duplicate & Retrieval Quality (Executed on ChromaDB + `all-MiniLM-L6-v2`)
- **Retrieval Sample Size (queries with relevant historical targets):** 32
- **Duplicate Eval Sample Size:** 32
- **Precision@1 / @3 / @5:** `0.6562` / `0.3125` / `0.1875`
- **Recall@1 / @3 / @5:** `0.6562` / `0.9375` / `0.9375`
- **Mean Reciprocal Rank (MRR):** `0.7969`
- **Duplicate Candidate Precision / Recall:** `0.1887` / `1.0` (TP=20, FP=86, FN=0)
- **Unauthorized Access Leaks:** `0`

## 3. Resolution Usefulness
- **Status:** Not executed (`GROQ_API_KEY not configured or --live-groq not enabled.`)

## 4. Confidence & Fallback
- **Status:** Not executed (`GROQ_API_KEY not configured or --live-groq not enabled.`)

## 5. Traceability
- **Status:** Not executed (`GROQ_API_KEY not configured or --live-groq not enabled.`)

## 6. AI Pipeline Latency (Distinct from Backend MTTR)
- **Retrieval Mean / P95 Latency:** `21.58 ms` / `25.69 ms`
- **Note:** AI pipeline latency measures compute processing time only. MTTR is computed by the Express application backend using ticket creation and resolution timestamps (FR-09).

## 7. Observed Errors & Missed Cases
- EVAL-005: expected relevant ['HIST-0009'] at rank 1, got ['HIST-0010', 'HIST-0009', 'HIST-0012']
- EVAL-008: expected relevant ['HIST-0017'] at rank 1, got ['HIST-0018', 'HIST-0017', 'HIST-0020']
- EVAL-009: expected relevant ['HIST-0021'] at rank 1, got ['HIST-0022', 'HIST-0021', 'HIST-0023']
- EVAL-014: expected relevant ['HIST-0033'] at rank 1, got ['HIST-0034', 'HIST-0033', 'HIST-0036']
- EVAL-017: expected relevant ['HIST-0041'] at rank 1, got ['HIST-0042', 'HIST-0041', 'HIST-0044']
- EVAL-018: expected relevant ['HIST-0045'] at rank 1, got ['HIST-0046', 'HIST-0045', 'HIST-0048']
- EVAL-023: expected relevant ['HIST-0057'] at rank 1, got ['HIST-0058', 'HIST-0057', 'HIST-0060']
- EVAL-024: expected relevant ['HIST-0061'] at rank 1, got ['HIST-0062', 'HIST-0061', 'HIST-0063']
- EVAL-029: expected relevant ['HIST-0077'] at rank 1, got ['HIST-0078', 'HIST-0077', 'HIST-0080']
- EVAL-032: expected relevant ['HIST-0197'] at rank 1, got ['HIST-0085', 'HIST-0127', 'HIST-0169']
- EVAL-033: expected relevant ['HIST-0198'] at rank 1, got ['HIST-0170', 'HIST-0086', 'HIST-0128']

## 8. Known Limitations
- Datasets are synthetic and de-identified; real enterprise ticket noise and phrasing diversity may differ.
- When GROQ_API_KEY is not set, LLM-dependent dimensions (classification, RAG usefulness, live traceability) are reported as unexecuted rather than fabricated.
- AI latency is not MTTR; MTTR requires Express backend ticket creation and resolution timestamps.
