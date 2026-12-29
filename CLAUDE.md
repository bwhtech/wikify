# Wikify: agent guide

Wikify turns PDFs into reviewed **Frappe Wiki** spaces. It is a Frappe app (`wikify/`) with a
Vue SPA built on Frappe UI v1 (`frontend/`).

## Read first

- `docs/what-is-wikify.md`: what the product does, for a user.
- `specs/README.md`: the index of the specs. When two specs disagree, the newer one wins.

## Where the code lives

| Path | Holds |
|---|---|
| `wikify/api/` | Whitelisted methods. Keep them thin. |
| `wikify/engine/` | The pipeline: parse, score, improve, split into sections, tag, generate the wiki. `store.py` is its ORM seam. |
| `wikify/engine/review/` | The review queue: rules that find spots, and the fixes for them. |
| `wikify/engine/activity/` | Folds log entries into the activity timeline. |
| `wikify/home/` | Filters, counts and rows of the Home page. |
| `wikify/jobs/` | Background jobs. |
| `wikify/agent/` | The assistant, on Frappe Flow. |
| `wikify/rag/` | Search over the wikis. |
| `wikify/tests/` | Python tests. `evals/` calls a real model and is not part of the suite. |
| `frontend/src/`, `frontend/tests/`, `frontend/e2e/` | The SPA, its unit tests, and the Playwright suite. |

## Dev environment

| | |
|---|---|
| Bench root | The folder that holds `apps/` and `sites/`. Run all `bench` commands there. |
| Dev site | `wikify.localhost`, the name CI uses. Replace it with your own site in the commands below. |
| Login | `Administrator`, with the password you chose for your site |
| Apps on the site | `frappe`, `wiki`, `wikify` |
| SPA | `/wikify` |
| LLM key | `Wikify Settings`. In developer mode, `OPENROUTER_KEY` in `apps/wikify/.env` also works. |

On a bench managed by Pilot there is no `bench` command. Use
`pilot frappe --site wikify.localhost <command>` instead of `bench --site wikify.localhost <command>`.

## Common commands

```bash
bench start                                                  # web, socketio, workers and redis
bench --site wikify.localhost migrate                        # apply DocType and patch changes
bench --site wikify.localhost run-tests --app wikify         # Python tests
bench --site wikify.localhost execute wikify.engine.parse_pdf --kwargs "{'pdf_path': '...'}"
bench build --app wikify                                     # build the SPA

cd apps/wikify/frontend
yarn test                                                    # frontend unit tests
yarn check-bundle                                            # bundle size, after a build
npx playwright test -c e2e                                   # needs frontend/e2e/.env.e2e
```

Import and review jobs run on the **long** queue and report progress over realtime, so
`bench start` must run to try them end to end.

## Conventions

- **Backend:** follow the `frappe-app-dev` skill. Engine code reads and writes through
  `engine/store.py`.
- **Frontend:** follow the `frappe-ui` skill. Load data with `useCall`, `useList` and `useDoc`,
  **not** the legacy `createResource`. Use semantic tokens only (`bg-surface-*`, `text-ink-*`,
  `border-outline-*`), and one solid primary action per page.
- **Specs:** when a change alters behavior that a spec describes, update the spec too.
- `pre-commit` (gitleaks, ruff, prettier, eslint) runs on commit. Keep it green.

## Git

Local **`main`** tracks `origin/main` (the canonical cloud branch). `develop` is a
preserved backup with an unrelated history — don't merge it. **Commit work directly on
`main`** (project preference — no feature branches); push only when asked.
