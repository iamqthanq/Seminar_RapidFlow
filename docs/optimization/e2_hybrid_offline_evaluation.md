# ORDER-H offline evaluation

The experiment ran 4,564 complete traversal replays over the accepted RTT-03 fixture and seed inventory. It used independent exhaustive before/after sets to check every emitted tuple, and reran each variant's descendants after every frontier decision. The replay includes an independent graph degree model. The order-C replay agreed with 652 accepted RF58-A rows on all six compared counters.

| Model | Development families with opportunity | Offline holdout families with opportunity | Joint development regression |
|---|---:|---:|---|
| H1 | 1 | 2 | None |
| H2-L2 | 2 | 3 | K3,3 |
| H2-L4 | 1 | 2 | None |
| H3 | 6 | 4 | None |

H3 met the registered offline opportunity gate. It uses static ordering with one or two eligible edges and degree then static rank with three or more. The H1 witness in `hybrid/selector-witnesses.json` records a degree tie resolved differently from ORDER-C. The offline holdout uses independent seeds and is distinct from the native performance holdout.

`hybrid/gate.json` identifies qualifying families. `hybrid/rows.json` identifies individual search replays. `offline-order-c-parity.txt` binds comparison counters to accepted RF58-A. The offline model measures choices and counts. Native time, allocation and memory must come from native evidence.

```bash
python3 -B scripts/rf67_hybrid.py NEW_OFFLINE_ROOT
```
