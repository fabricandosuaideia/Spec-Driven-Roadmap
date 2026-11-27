# Feature Specification: settings-page

**Feature Branch**: `feat/settings-page`

**Created**: 2026-11-01

**Status**: Draft

**Input**: User description: "permitir que uma pessoa salve um nome de exibição, o veja na página de configurações e volte as configurações ao padrão, com `src/settings.py` e `render_settings_page` em `src/pages.py`."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Salvar um nome de exibição (Priority: P1)

Uma pessoa define o nome que o app mostra para ela, e ele continua lá da próxima vez que as configurações são carregadas.

**Why this priority**: as outras duas histórias precisam de um valor salvo para mostrar e para redefinir.

**Acceptance Scenarios**:

1. **Given** nenhum arquivo de configurações, **When** a pessoa salva o nome de exibição `Ana`, **Then** carregar as configurações devolve `Ana` como nome de exibição e o tema continua `light`.
2. **Given** um nome de exibição de 41 caracteres, **When** a pessoa o salva, **Then** `ValueError` é levantado e o arquivo não muda.

---

### User Story 2 - A página de configurações mostra o nome salvo (Priority: P2)

Uma pessoa abre a página de configurações e vê o nome de exibição que salvou, pronto para editar.

**Why this priority**: é assim que a pessoa vê o que foi salvo.

**Acceptance Scenarios**:

1. **Given** o nome de exibição salvo `Ana`, **When** `render_settings_page(path)` é chamada, **Then** a página tem um campo de texto chamado `display_name` cujo valor é `Ana`.
2. **Given** o nome de exibição salvo `<b>Ana</b>`, **When** a página é gerada, **Then** o valor sai com o HTML escapado, nunca como marcação.

---

### User Story 3 - Voltar ao padrão (Priority: P3)

Uma pessoa que não quer mais suas configurações volta aos valores padrão.

**Why this priority**: uma comodidade; a pessoa também pode salvar os valores antigos à mão.

**Acceptance Scenarios**:

1. **Given** o nome de exibição salvo `Ana` e o tema `dark`, **When** a pessoa redefine as configurações, **Then** carregá-las devolve o padrão: nome de exibição vazio e tema `light`.

---

### Edge Cases

- Um nome de exibição só de espaços é recusado como um nome vazio.
- Gerar a página sem arquivo de configurações mostra um nome de exibição vazio.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: `set_display_name(path, name)` DEVE aparar o nome, recusar com `ValueError` um nome com menos de 1 ou mais de 40 caracteres e, fora isso, salvá-lo sem mudar as outras configurações.
- **FR-002**: `render_settings_page(path)` DEVE devolver uma página, montada com `page()`, com um campo de texto chamado `display_name` cujo valor é o nome de exibição salvo, com o HTML escapado.
- **FR-003**: `reset(path)` DEVE salvar os valores de `DEFAULTS` no lugar das configurações atuais.

### Key Entities

- **Configurações**: um nome de exibição e um tema, salvos como JSON num caminho que quem chama informa.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Um nome de exibição salvo aparece na página de configurações exatamente como foi salvo, escapado.
- **SC-002**: Depois de redefinir, carregar as configurações devolve `DEFAULTS`.

## Assumptions

- Uma pessoa por arquivo de configurações; nada é compartilhado entre arquivos.
