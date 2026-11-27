# Implementation Plan: notes-pin

**Branch**: `feat/notes-pin` | **Date**: 2026-11-01 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/notes-pin/spec.md`

## Summary

Acrescentar `pin_note(note_id)` e `unpin_note(note_id)` a `src/notes.py`, e fazer `list_notes()` devolver as notas fixadas primeiro, cada grupo na ordem de criação.

## Technical Context

**Language/Version**: Python 3.10 ou posterior

**Primary Dependencies**: nenhuma (só a biblioteca padrão)

**Storage**: em memória, a lista `NOTES` de `src/notes.py`

**Testing**: `tests/test_notes.py`, executado com `python3 -m unittest discover -s tests -t .`

**Target Platform**: qualquer plataforma com Python 3

**Project Type**: biblioteca

**Performance Goals**: N/A

**Constraints**: nenhuma dependência nova; os dicionários das notas mantêm as chaves que já têm

**Scale/Scope**: no máximo algumas centenas de notas

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

A mudança fica restrita a `src/notes.py`, não acrescenta dependência, não faz push de nada e mantém a regra de ordenação em `list_notes()`: nenhum princípio é violado.

## Project Structure

### Documentation (this feature)

```text
specs/notes-pin/
├── spec.md
├── plan.md
└── tasks.md
```

### Source Code (repository root)

```text
src/
└── notes.py

tests/
└── test_notes.py
```

**Structure Decision**: projeto único; a funcionalidade fica em `src/notes.py`.

## Complexity Tracking

Nenhuma: o Constitution Check não tem violação.
