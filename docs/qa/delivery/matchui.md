# Matching preferences UI delivery

The Operations matching page edits a learner's transmission, woman-instructor preference and recurring weekly windows. Staff search for learners by name; managers and staff can also set vehicle transmission and instructor matching profiles using plate/name selectors. Suggestions remain in Scheduling. The component uses the existing instructors router and matching endpoints.

## Verification

- `npm run build --prefix frontend` — passed (Vite reported existing React Router module-directive warnings).
- `cd backend && ../.venv/bin/python -m pytest tests/test_instructor_matching.py -q` — 3 passed; tests use in-memory SQLite, including matching authorization, window validation and matching-table migration upgrade/downgrade.
- Imported `v3_matchui`, checked its revision and parent, and ran its no-op upgrade and downgrade — passed.
- No external database or demo environment was accessed. Browser interaction and visual accessibility testing were not performed.

## Gaps and deployment notes

- The matching metadata API has PUT endpoints but no GET endpoints for vehicle transmissions or instructor matching profiles. The UI requires an explicit value and cannot show existing values.
- The existing staff learner search endpoint returns full learner records over the network, although this component keeps and displays only names and IDs needed for selection. A minimal directory endpoint would reduce data exposure. Duplicate names are numbered within search results and cannot be reliably distinguished without additional authorized identifying information.
- `v3_matchui` is a schema-free branch from `v2_assurance`. Matching tables belong to the separate `v3_matching` branch; deployments need that revision as well. Multiple v3 heads already exist in this shared branch and require the project's eventual migration integration strategy.
- Existing learner preference authorization relies on the matching API's own role and ownership checks. The UI does not replace server-side authorization.
