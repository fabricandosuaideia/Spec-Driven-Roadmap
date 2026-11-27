# Feature Specification: notes-pin

**Feature Branch**: `feat/notes-pin`

**Created**: 2026-11-01

**Status**: Draft

**Input**: User description: "permitir que uma pessoa fixe uma nota para que ela apareça antes das outras, e a desafixe depois; `list_notes` em `src/notes.py` mantém a ordem de criação dentro das notas fixadas e das não fixadas."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Fixar uma nota para que apareça primeiro (Priority: P1)

Uma pessoa que tem várias notas fixa a que mais usa, e a partir daí essa nota aparece antes das notas não fixadas.

**Why this priority**: é a razão de ser da funcionalidade; sem ela nada muda para a pessoa.

**Acceptance Scenarios**:

1. **Given** duas notas criadas na ordem 1, 2, **When** a nota 2 é fixada, **Then** `list_notes()` devolve a nota 2 primeiro e a nota 1 em segundo.
2. **Given** uma nota já fixada, **When** ela é fixada de novo, **Then** a lista não muda.

---

### User Story 2 - Desafixar uma nota (Priority: P2)

Uma pessoa desafixa uma nota que não precisa mais no topo, e ela volta ao seu lugar entre as outras notas.

**Why this priority**: fixar sem poder desfazer deixa a lista num estado que a pessoa não consegue reverter.

**Acceptance Scenarios**:

1. **Given** as notas 1, 2 e 3 com a nota 3 fixada, **When** a nota 3 é desafixada, **Then** `list_notes()` devolve as notas 1, 2, 3 na ordem de criação.
2. **Given** as notas 1 e 2, ambas fixadas, **When** a nota 1 é desafixada, **Then** `list_notes()` devolve a nota 2 primeiro e a nota 1 em segundo.

---

### Edge Cases

- Fixar ou desafixar um id que nenhuma nota tem levanta `KeyError` e não muda nada.
- Quando todas as notas estão fixadas, a lista fica na ordem de criação.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: `pin_note(note_id)` DEVE marcar a nota como fixada, e `list_notes()` DEVE devolver as notas fixadas antes das outras.
- **FR-002**: Dentro das notas fixadas e dentro das outras, `list_notes()` DEVE manter a ordem de criação.
- **FR-003**: `unpin_note(note_id)` DEVE marcar a nota como não fixada; fixar uma nota já fixada ou desafixar uma nota não fixada NÃO DEVE mudar nada.
- **FR-004**: `pin_note` e `unpin_note` DEVEM levantar `KeyError` para um id que nenhuma nota tem, deixando todas as notas como estavam.

### Key Entities

- **Nota**: um id, um texto e um indicador de fixada, guardados em `NOTES` em `src/notes.py`.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Depois de fixar uma nota, ela é a primeira que `list_notes()` devolve.
- **SC-002**: Depois de desafixar todas as notas, `list_notes()` devolve as notas na ordem de criação.

## Assumptions

- As notas ficam só na memória; nada é salvo entre execuções.
- Os ids são os que `add_note` já devolve.
