# Implementation Plan: settings-page

**Branch**: `feat/settings-page` | **Date**: 2026-11-01 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/settings-page/spec.md`

## Summary

Acrescentar `set_display_name(path, name)` e `reset(path)` a `src/settings.py`, e `render_settings_page(path)` a `src/pages.py`, que carrega as configurações e coloca o nome de exibição num campo de texto com `page()`.

## Technical Context

**Language/Version**: Python 3.10 ou posterior

**Primary Dependencies**: nenhuma (`json`, `os` e `html` da biblioteca padrão)

**Storage**: um arquivo JSON por pessoa, num caminho que quem chama informa

**Testing**: `python3 -m unittest`

**Target Platform**: qualquer plataforma com Python 3

**Project Type**: biblioteca que gera texto HTML

**Performance Goals**: N/A

**Constraints**: nenhuma dependência nova; as chaves do JSON continuam `display_name` e `theme`

**Scale/Scope**: um arquivo de configurações por pessoa

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

A mudança fica restrita a `src/settings.py` e `src/pages.py`, não acrescenta dependência, não faz push de nada, e a regra que decide o que a página mostra (o nome salvo, escapado) roda em `render_settings_page()` em Python, não no navegador: nenhum princípio é violado.

## Project Structure

### Documentation (this feature)

```text
specs/settings-page/
├── spec.md
├── plan.md
└── tasks.md
```

### Source Code (repository root)

```text
src/
├── settings.py
└── pages.py
```

**Structure Decision**: projeto único; a funcionalidade fica em `src/settings.py` e `src/pages.py`.

## Complexity Tracking

Nenhuma: o Constitution Check não tem violação.
