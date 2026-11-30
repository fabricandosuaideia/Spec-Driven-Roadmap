# order-flow Verification

**Verdict**: PASS
**Verifier**: independent
**Base**: {{BASE}}
**Head**: {{HEAD}}
**Code hash**: {{CODEHASH}}
**Gate**: `bash gate.sh` exit 0
**Round**: 1

## Criteria

| ID | Holds | Test | Evidence |
|---|---|---|---|
| FR-001 | yes | tests/test_orders.py::OrderFlowTest::test_new_is_paid_on_pay | src/orders.py:5; tests/test_orders.py:12 |
| FR-002 | yes | tests/test_orders.py::OrderFlowTest::test_paid_is_shipped_on_ship | src/orders.py:6; tests/test_orders.py:15 |
| FR-003 | yes | tests/test_orders.py::OrderFlowTest::test_cancel_from_paid | src/orders.py:7-8; tests/test_orders.py:18; tests/test_orders.py:21 |
| FR-004 | yes | tests/test_orders.py::OrderFlowTest::test_every_other_move_is_refused | src/orders.py:17-18; tests/test_orders.py:23-52 |
| FR-005 | yes | tests/test_orders.py::OrderFlowTest::test_non_strings_are_refused | src/orders.py:15-16; tests/test_orders.py:54-75 |

## Findings

| ID | Severity | What | Closed |
|---|---|---|---|

## Notes

Read against the code at Head; `bash gate.sh` ran the thirteen tests of the project, all passing.
