# Feature Specification: rate-limit

**Feature Branch**: `feat/rate-limit`

**Created**: 2026-11-01

**Status**: Draft

**Input**: User description: "limitar cada cliente a 5 requisições em qualquer janela de 60 segundos com `allow(client_id, now)` em `src/limiter.py`, com o tempo informado por quem chama."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Recusar a sexta requisição de um cliente em um minuto (Priority: P1)

O gateway pergunta, a cada requisição, se o cliente pode fazê-la; um cliente que já fez 5 requisições nos últimos 60 segundos é recusado até que uma delas tenha mais de 60 segundos.

**Why this priority**: é a funcionalidade inteira.

**Acceptance Scenarios**:

1. **Given** um cliente sem nenhuma requisição ainda, **When** ele faz 5 requisições nos segundos 0, 1, 2, 3 e 4, **Then** `allow` devolve `True` para cada uma delas.
2. **Given** um cliente que fez 5 requisições entre os segundos 0 e 4, **When** ele faz uma sexta requisição no segundo 10, **Then** `allow` devolve `False`.
3. **Given** um cliente que fez 5 requisições entre os segundos 0 e 4, **When** ele faz uma requisição no segundo 60, **Then** `allow` devolve `True`, porque a requisição do segundo 0 já não está nos últimos 60 segundos.

---

### Edge Cases

- Uma requisição exatamente 60 segundos depois de outra já não conta aquela outra: a janela são os 60 segundos antes da requisição, sem a ponta mais antiga.
- Dois clientes são contados em separado: 5 requisições do cliente `a` nunca recusam uma requisição do cliente `b`.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: `allow(client_id, now)` DEVE devolver `True` e contar a requisição quando o cliente fez menos de 5 requisições contadas nos 60 segundos antes de `now`, sem a ponta mais antiga.
- **FR-002**: `allow` DEVE devolver `False`, sem contar nada, quando o cliente já tem 5 requisições contadas nessa janela.
- **FR-003**: As requisições DEVEM ser contadas por `client_id`, e o tempo DEVE ser o `now` que quem chama informa, nunca lido de um relógio dentro de `allow`.

### Key Entities

- **Cliente**: um id e os instantes das suas requisições contadas nos últimos 60 segundos.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Nenhum cliente tem mais de 5 requisições permitidas em qualquer janela de 60 segundos.
- **SC-002**: Um cliente abaixo do limite nunca é recusado.

## Assumptions

- Um único processo; as contagens ficam na memória e começam vazias.
- `now` nunca diminui entre duas chamadas (`src/clock.py` dá um tempo assim).
