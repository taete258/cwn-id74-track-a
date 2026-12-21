# SiteGate integration test record

Run in `/workspace/plans/sitegate/app`. This records commands actually run and their observed results.

## Web (`web/`)

| Command | Result |
|---|---|
| `npm ci` | PASS; installed 43 packages. npm reported 4 dependency audit findings (3 high, 1 critical). The `sharp` install script was blocked by npm's `allowScripts` policy. |
| `npx tsc --noEmit` | PASS after enabling `allowImportingTsExtensions` in `web/tsconfig.json`. |
| `npm test` | PASS, 11/11 tests (`rules.test.ts` and `dispatcher.test.ts`). |
| `npm run build` | PASS; Next.js 15.5.9 completed production build. |

`npm test` now includes both existing TypeScript test files; it previously ran only the rules tests.

## Mock AI and AI scripts

| Command / suite | Result |
|---|---|
| `(cd mock-ai && npm test)` | PASS, 3/3 tests. |
| `ai/eval/test_eval.py` | PASS, 8/8 tests. |
| `ai/loadgen/test_loadgen.py` | PASS, 6/6 tests. |
| `ai/serve/test_server.py` | PASS, 4/4 tests in fake CPU mode. |
| `ai/train/test_common.py` | PASS, 9/9 tests. |

The Python suites ran with a temporary `.b13-venv` inside the app directory. It had FastAPI, python-multipart, NumPy, OpenCV, httpx, and PyYAML installed for test imports; the temporary environment was removed after testing. The tests exercised mock/fake and unit paths, not GPU inference or model training.

## Configuration and not tested

- `docker compose config --quiet`: PASS; Compose file parsed and resolved.
- Compose services were not started. PostgreSQL-backed runtime/integration behavior, container image builds, and real GPU serving/failover remain untested here and are to be run on the target machine.
- No real API keys or generated model/evaluation evidence were used or created.
