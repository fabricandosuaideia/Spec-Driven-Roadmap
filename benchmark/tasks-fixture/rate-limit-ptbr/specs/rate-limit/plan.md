# Implementation Plan: rate-limit

**Branch**: `feat/rate-limit` | **Date**: 2026-11-01 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/rate-limit/spec.md`

## Summary

Um módulo novo, `src/limiter.py`, guarda por cliente os instantes das suas requisições contadas; `allow(client_id, now)` descarta os instantes que estão 60 segundos ou mais antes de `now` e então permite e conta a requisição quando restam menos de 5.

## Technical Context

**Language/Version**: Python 3.10 ou posterior

**Primary Dependencies**: nenhuma (`collections.deque` da biblioteca padrão)

**Storage**: em memória, um dicionário de id de cliente para um deque de instantes

**Testing**: o unittest da biblioteca padrão

**Target Platform**: qualquer plataforma com Python 3

**Project Type**: biblioteca

**Performance Goals**: uma chamada de `allow` em tempo constante por cliente (no máximo 5 instantes guardados)

**Constraints**: nenhuma dependência nova; `allow` nunca lê um relógio

**Scale/Scope**: no máximo alguns milhares de clientes

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

A mudança acrescenta um módulo, `src/limiter.py`, não acrescenta dependência, não faz push de nada, e a regra que decide se uma requisição é permitida roda em `allow()`: nenhum princípio é violado.

## Project Structure

### Documentation (this feature)

```text
specs/rate-limit/
├── spec.md
├── plan.md
└── tasks.md
```

### Source Code (repository root)

```text
src/
├── clock.py
└── limiter.py
```

**Structure Decision**: projeto único; a funcionalidade é o módulo novo `src/limiter.py`.

## Complexity Tracking

Nenhuma: o Constitution Check não tem violação.
