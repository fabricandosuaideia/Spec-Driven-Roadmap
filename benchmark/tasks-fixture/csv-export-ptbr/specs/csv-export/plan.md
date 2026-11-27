# Implementation Plan: csv-export

**Branch**: `feat/csv-export` | **Date**: 2026-11-01 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/csv-export/spec.md`

## Summary

Acrescentar `export_csv(month=None)` a `src/expenses.py`: ela escreve o cabeçalho e as despesas que se encaixam com o módulo padrão `csv` numa string e a devolve.

## Technical Context

**Language/Version**: Python 3.10 ou posterior

**Primary Dependencies**: nenhuma (`csv` e `io` da biblioteca padrão)

**Storage**: em memória, a lista `EXPENSES` de `src/expenses.py`

**Testing**: `python3 -m unittest`

**Target Platform**: qualquer plataforma com Python 3

**Project Type**: biblioteca

**Performance Goals**: N/A

**Constraints**: nenhuma dependência nova; `EXPENSES` mantém o formato de tupla

**Scale/Scope**: no máximo alguns milhares de despesas

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

A mudança fica restrita a `src/expenses.py`, não acrescenta dependência (o módulo `csv` é da biblioteca padrão), não faz push de nada e mantém o filtro por mês em `export_csv()`: nenhum princípio é violado.

## Project Structure

### Documentation (this feature)

```text
specs/csv-export/
├── spec.md
├── plan.md
└── tasks.md
```

### Source Code (repository root)

```text
src/
└── expenses.py
```

**Structure Decision**: projeto único; a funcionalidade fica em `src/expenses.py`.

## Complexity Tracking

Nenhuma: o Constitution Check não tem violação.
