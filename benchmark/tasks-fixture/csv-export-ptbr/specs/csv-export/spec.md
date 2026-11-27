# Feature Specification: csv-export

**Feature Branch**: `feat/csv-export`

**Created**: 2026-11-01

**Status**: Draft

**Input**: User description: "permitir que uma pessoa exporte as despesas registradas como texto CSV, todas ou as de um mês, com `export_csv` em `src/expenses.py`."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Exportar todas as despesas em CSV (Priority: P1)

Uma pessoa exporta todas as despesas que registrou, para abri-las numa planilha.

**Why this priority**: é a exportação em si; o filtro por mês só a restringe.

**Acceptance Scenarios**:

1. **Given** duas despesas registradas, **When** a pessoa chama `export_csv()`, **Then** o texto é a linha de cabeçalho `date,category,amount` seguida de uma linha por despesa, na ordem em que foram registradas, com o valor em centavos inteiros.
2. **Given** uma despesa cuja categoria é `food, drinks`, **When** a pessoa exporta, **Then** essa categoria é escrita entre aspas duplas.

---

### User Story 2 - Exportar um mês (Priority: P2)

Uma pessoa exporta só as despesas de um mês, para enviá-las com o relatório daquele mês.

**Why this priority**: útil depois que a exportação existe, e não antes.

**Acceptance Scenarios**:

1. **Given** despesas datadas em março e em abril de 2026, **When** a pessoa chama `export_csv(month="2026-03")`, **Then** só as linhas de março vêm depois do cabeçalho.
2. **Given** nenhuma despesa em maio de 2026, **When** a pessoa chama `export_csv(month="2026-05")`, **Then** o texto é só a linha de cabeçalho.

---

### Edge Cases

- Um mês que não está escrito `YYYY-MM` (por exemplo `2026-3`) levanta `ValueError`.
- Sem nenhuma despesa registrada, a exportação é só a linha de cabeçalho.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: `export_csv()` DEVE devolver texto CSV: o cabeçalho `date,category,amount` e depois uma linha por despesa na ordem de registro, com o valor em centavos inteiros.
- **FR-002**: Um campo que contenha vírgula ou aspas duplas DEVE ser colocado entre aspas do jeito que o módulo padrão `csv` faz.
- **FR-003**: `export_csv(month="YYYY-MM")` DEVE devolver só as despesas cuja data cai naquele mês, depois do mesmo cabeçalho.
- **FR-004**: Um argumento de mês que não seja `YYYY-MM` DEVE levantar `ValueError`.

### Key Entities

- **Despesa**: uma data (`YYYY-MM-DD`), uma categoria e um valor em centavos inteiros, guardados em `EXPENSES` em `src/expenses.py`.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: O texto exportado abre numa planilha como três colunas, uma linha por despesa.
- **SC-002**: A exportação de um mês contém exatamente as despesas datadas naquele mês.

## Assumptions

- As linhas terminam com `\n`; o texto é devolvido, não gravado em arquivo.
