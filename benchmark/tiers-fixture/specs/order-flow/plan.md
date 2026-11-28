# Implementation Plan: order-flow

## Summary

One table of moves, `MOVES`, in `src/orders.py`, keyed by `(state, event)`; `advance` looks the pair up and raises `ValueError` when the table does not hold it.

## Technical Context

Python 3, standard library only; tests with `unittest` in `tests/test_orders.py`, run by `bash gate.sh`.

## Constitution Check

The plan adds no dependency and keeps the one place that moves an order.
