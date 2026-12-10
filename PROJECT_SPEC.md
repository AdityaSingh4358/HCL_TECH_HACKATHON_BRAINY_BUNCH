# ResolveIQ project specification

ResolveIQ is an Intelligent IT Ticket Analysis and Resolution Assistant for the HCLTech Future Ready AI Engineer Hackathon. It analyzes incoming enterprise IT tickets, finds similar historical cases, and recommends evidence-backed resolutions for support analysts to review. The goal is to measure and reduce Mean Time to Resolve (MTTR).

Source: *ITTicketAnalysis&Resolution_AIEngineer_Usecase1.docx*, Problem Statement and Participant Brief, sections 1–5. This specification records product and submission requirements for the prototype. The repository initialization delivers only the local application scaffold, configuration, health checks, and documentation.

## Functional requirements

| ID | Capability | Prototype requirement | Ownership |
| --- | --- | --- | --- |
| FR-01 | Ticket classification | Assign a category, subcategory, priority or intent from a defined taxonomy and expose a confidence score. | FastAPI predicts. Express stores and React displays the result. |
| FR-02 | Duplicate and similarity detection | Retrieve and rank similar historical tickets using title, description, symptoms, affected service, and available metadata. | FastAPI retrieves and ranks. React displays the ranked candidates. |
| FR-03 | Resolution recommendation | Recommend one or more likely resolution paths from resolved historical cases or approved knowledge. | FastAPI generates recommendations. React presents them for analyst review. |
| FR-04 | Evidence and traceability | Show the source ticket or knowledge reference, relevant excerpt, and reason each item supports the recommendation. | FastAPI returns the evidence. Express retains it and React displays authorized excerpts and references. |
| FR-05 | Confidence and fallback | Flag low-confidence results, avoid unsupported conclusions, and provide a clear human-review or escalation path. | FastAPI signals uncertainty or insufficient evidence. Express and React preserve that state and support review or escalation. |
| FR-06 | Analyst feedback | Let the reviewer mark a match or recommendation as useful, incorrect, or unresolved. | React captures the decision. Express records it against the reviewed item. |
| FR-07 | Search and filtering | Support application, category, date, status, assignment group, or environment filters where the seed data permits. | Express queries the authorized records. React exposes the applicable filters. |
| FR-08 | Audit-friendly output | Capture input, predicted classification, retrieved evidence, recommendation, and reviewer decision for evaluation. | Express records the analysis and review history. React displays authorized records. |
| FR-09 | MTTR measurement | Capture ticket creation, recommendation, and resolution timestamps. Report assisted MTTR against a manual-handling baseline. | Express records timestamps and computes the comparison. React displays it in the analytics dashboard. |

The application also owns ticket management and authentication. Analysts review the output and take the next action. Automatic closure, privileged remediation, and production ITSM changes are outside the prototype scope. The brief permits rules, machine learning, semantic retrieval, or GenAI as long as the result is explainable and evidence-backed. It permits synthetic or de-identified tickets and requires clear identification of generated labels and assumptions. Access restrictions and sensitive ticket content must be respected during retrieval, display, and export.

## Evaluation and final submission

| Dimension | What to verify |
| --- | --- |
| Classification | Evaluate category, subcategory, and priority predictions against labeled tickets. Report confusion between operationally important classes. |
| Duplicate retrieval | Check whether genuinely related historical tickets appear near the top and distinguish them from superficial keyword matches. |
| Resolution usefulness | Have analysts judge relevance, actionability, and support from source evidence. |
| Confidence and fallback | Verify that weak or contradictory evidence triggers a low-confidence response, a clarification request, or human escalation. |
| Traceability | Verify that classifications, duplicate candidates, and recommendations can be traced to ticket fields or approved knowledge. |

- Deliver a usable end-to-end prototype on supplied or candidate-created sample data.
- Submit a concise evaluation report covering the dataset, method, results, observed errors, and known limitations.
- Include at least three worked examples, each with the input ticket, classification, similar cases, recommended resolution, and source evidence.
- Maintain a README with setup and run instructions, an architecture summary, key assumptions, and design trade-offs.

For the MTTR comparison, use elapsed time from ticket creation to resolution. Record recommendation time separately, state which resolved tickets were included, and report the assisted and manual sample sizes alongside both means. Establish the manual baseline and the comparison method during evaluation. Document any material differences between the two groups.
