# Spec-Driven-Roadmap

🌐 **Disponible en:** [English](README.md) · [Português](README.pt-BR.md) · [Español](README.es.md)

Creador de Roadmap y Plan de Producto para GitHub Spec Kit.

Una skill de Claude Code que decide **qué construir y en qué orden**, y luego entrega el trabajo.
Convierte el alcance de un sistema — un documento existente, una entrevista cuando no tienes uno, o
una base de código existente — en un backlog de features ordenado por dependencias, y prepara
GitHub Spec Kit para que pueda empezar a construir la feature uno.

Es una **precuela** del ciclo de build. Nunca escribe specs, planes, tareas ni código.

📖 **¿Nuevo aquí? Lee primero la guía de cómo funciona:**
[English](guide/HOW-IT-WORKS.md) · [Português](guide/HOW-IT-WORKS.pt-BR.md) · [Español](guide/HOW-IT-WORKS.es.md)

## Instalación

### Como plugin (recomendado)

Funciona en cualquier SO donde corra Claude Code y es la **única vía de instalación con
actualización incorporada** — la vía de la skill simple, abajo, no se actualiza sola, así que subir
de versión ahí significa volver a ejecutar el instalador. Instala una vez y `/plugin update` la
mantiene al día:

```
/plugin marketplace add fabricandosuaideia/Spec-Driven-Roadmap
/plugin install spec-driven-roadmap@fabricandosuaideia
```

Cualquiera de las dos vías de instalación te da solo esta skill; GitHub Spec Kit se instala por proyecto (ver Prerrequisito).

### Como skill simple — macOS, Linux, WSL, Git Bash

> **En Windows, en una terminal PowerShell, no uses este bloque — ve a [Windows](#windows-powershell).**
> Con WSL instalado, `bash` en PowerShell es el *lanzador de WSL*: el pipe corre dentro de Linux y la
> terminal termina en WSL. (Y en Windows PowerShell 5.1, `curl` es un alias que rechaza `-fsSL`.)

```bash
curl -fsSL https://raw.githubusercontent.com/fabricandosuaideia/Spec-Driven-Roadmap/main/install.sh | bash
```

Se instala en `.claude/skills/spec-driven-roadmap/` dentro del proyecto actual.

Con flags — nota el `-s --`, obligatorio cuando se usa pipe hacia bash:

```bash
curl -fsSL .../install.sh | bash -s -- --global   # instala en ~/.claude/skills/
curl -fsSL .../install.sh | bash -s -- --force    # sobrescribe una instalación existente
```

### Windows (PowerShell)

`install.sh` necesita bash. Para PowerShell nativo (5.1+, viene con Windows 10 y posteriores) usa
`install.ps1` — no necesita curl, tar, bash ni WSL, y se queda en la terminal en la que estás:

```powershell
irm https://raw.githubusercontent.com/fabricandosuaideia/Spec-Driven-Roadmap/main/install.ps1 | iex
```

La forma con pipe no acepta parámetros. Para `-Global` o `-Force`, descarga el archivo primero:

```powershell
irm https://raw.githubusercontent.com/fabricandosuaideia/Spec-Driven-Roadmap/main/install.ps1 -OutFile install.ps1
.\install.ps1 -Global -Force
```

La skill en sí es markdown más 21 scripts auxiliares en Python 3 (Python 3.11 o posterior, solo biblioteca estándar). Se ejecutan en Linux,
en WSL 2 y en Windows nativo (ver Plataformas abajo) y deberían ejecutarse en macOS (no probado); solo el instalador cambia
según el SO. Convierten un proyecto de
roadmap único en roadmaps por sección, revisan un roadmap, miden cuánto cuestan las ejecuciones de
agentes, imprimen solo el tramo del roadmap que necesita quien construye una feature, mantienen
pequeño el bloque de estado del roadmap, escriben las definiciones de sub-agente que dispara un loop, planifican una ejecución de la cadena,
cronometran el gate completo del proyecto, ejecutan una prueba que falla antes y después de un lote de merges, registran el commit que una barrera en verde probó, listan las ediciones de pruebas existentes que el modo gestor exige declarar y rechazan el merge de una rama que cambió tu `docs/process/pipeline.json` (`config-guard.py`), listan los pasos destructivos que una delegación del modo gestor no nombra (`destructive-scan.py`) y mantienen el registro de lecciones de features anteriores que lee un constructor posterior (`lessons.py`); también juzgan si una feature está terminada (`speckit-gate.py`), preparan el proyecto para Spec Kit (`speckit-seed.py`), ejecutan tu gate una vez por árbol (`gate-run.py`), guardan los conteos de pruebas y la prueba de main (`gate-facts.py`) y leen tu máquina para proponer números de workers y de memoria que tú confirmas (`hardware-probe.py`, `bench-workers.py`); `sdrlib.py` es la biblioteca que todos comparten; cada uno necesita un `python3` funcionando en el PATH. En Windows nativo, ese `python3` debe iniciar Python 3.11 o posterior en Git Bash, donde Claude Code ejecuta los comandos, y el instalador de python.org crea `python.exe` y `py.exe`, no `python3.exe` (un `python3` en la carpeta WindowsApps es el acceso directo de Microsoft Store, o el alias de un Python instalado desde la Store): haz que `python3` inicie Python 3.11+ en el sh de Git for Windows, por ejemplo con pyenv-win (`pyenv global <version>`) o con una copia o alias `python3.exe` en el PATH de Windows antes de WindowsApps, o escribe tu gate con `py -3`; si `python3` solo abre Microsoft Store, desactiva su alias de ejecución de aplicaciones `python3` en la Configuración de Windows. `install.ps1` lo comprueba y lo dice. Un comando tuyo que termina con un código de 129 a 192 (o 124, o un código negativo) se lee como terminado desde fuera, no como una prueba que falló: haz que tu comando de pruebas use otros códigos de salida para decir que las pruebas fallaron. En Claude
Code la skill también trae dos scripts de Workflow: uno construye un roadmap con un agente nuevo por rol
— constructor, probador, verificador, revisor, fusionador — y el otro ejecuta el modo gestor sobre todas las secciones; cada uno solo corre cuando lo pides. Dentro de WSL 2, usa el python3 de la distribución (3.11 o posterior).

#### Plataformas

| | Linux | WSL 2 | Windows (nativo) | macOS |
|---|---|---|---|---|
| Instalador | `install.sh`: probado | `install.sh`: probado | `install.ps1`: probado en Windows PowerShell 5.1.26100.10248 y en PowerShell 7.6.11 (2026-12-22 y 23), y en PowerShell 7 (Linux); PowerShell 7 se niega a instalar desde una carpeta bajo `\\wsl.localhost` (usa Windows PowerShell 5.1) | `install.sh`: no probado |
| Scripts auxiliares | Python 3.11+ (probado en 3.12) | Python 3.11+ (probado en 3.12) | Python 3.12.10 y 3.13.6: probado (del 2026-12-10 al 2026-12-25); 3.11.9 probado en parte; el gate se ejecuta en el `sh` de Git for Windows (Git for Windows es obligatorio); los límites de memoria limitan la memoria comprometida, no la memoria residente; necesita `python3` en Git Bash (ver arriba) | no probado |
| Una sesión de Claude Code | las sesiones reales del benchmark, que el mantenedor ejecutó en WSL 2 (los resultados: las entradas 5.0.0 y 6.0.0 de [`CHANGELOG.md`](CHANGELOG.md); `benchmark/RESULTS.md`) | las sesiones reales del benchmark (los mismos registros) | probada una vez: opción A, una feature, en un árbol anterior del port (2026-12-08, Claude Code 2.1.332) | no probada |

En Windows nativo: no existe load average (la carga media), así que `bench-gate.py` no puede decir si la máquina estaba ocupada mientras cronometraba tu gate (su fila dice `load unmeasured`); el bloqueo de `status-block.py` es un archivo en la carpeta temporal de tu usuario, no el propio directorio, así que dos usuarios distintos de Windows que escriben el mismo archivo de estado no se excluyen entre sí; un enlace cambiado mientras un script escribe un archivo es una condición de carrera que POSIX no tiene; y un proceso que inicia un servicio del sistema corre fuera del Job Object que contiene los comandos de una ejecución, así que no se termina junto con ellos. Y cuando un comando del gate se cae con un desbordamiento de pila, un fallo rápido (fast fail) u otros finales anómalos, el `sh` de Git for Windows lo informa con el código de salida `127`, que los scripts leen como un fallo común del gate (un rojo, definitivo como cualquier otro), no como una caída: nada avisa de que se cayó. `measure-agents.py` nombra la carpeta de transcritos de un proyecto por la regla que Claude Code usa en Linux, lo que no se comprobó con Claude Code en Windows: dice dónde buscó, y `--transcripts` añade una carpeta para leer. `bench-gate.py` y `hardware-probe.py` leen el número de CPUs de la máquina, no las CPUs que el proceso tiene permitido usar. El worktree temporal que `speckit-seed.py` usa para el puntero de la feature es solo tan privado como la carpeta temporal de tu usuario: los bits de permiso POSIX no se comprueban en Windows. La opción C, el modo gestor, la plantilla de `/loop` y el recorrido en el navegador no se ejecutaron en Windows nativo; los prompts de la opción C (que el modo gestor también ejecuta) y los del recorrido en el navegador traen recetas de shell POSIX (`nohup`, `tail --pid`; `set -m`), y la plantilla de `/loop` no trae ninguna. Las rutas de rechazo y de reversión de la conversión de roadmap único en roadmaps por sección (`convert-to-multi.py`) solo se probaron en Linux: en Windows nativo ejecutó su `--help` y una conversión.

Algunos casos de prueba de los propios scripts crean enlaces simbólicos, y Windows solo deja hacerlo a un usuario normal con el Modo de desarrollador activado (Settings > System > Advanced > For developers); sin él, esos casos imprimen `NOT RUN`. [`CONTRIBUTING.md`](CONTRIBUTING.md) tiene los detalles para quien mantiene el proyecto.

Python 3.9 y 3.10 no están soportados (ambos ya pasaron su fin de vida); una ejecución de las pruebas de los scripts en ellos está registrada en el changelog.

### ¿Mi roadmap está sano?

Pide — *"revisa mi roadmap"* — y la skill ejecuta sus propias sanity checks sobre lo que generó,
incluso un roadmap que creció a lo largo de varias olas. Informa qué falló, qué es advertencia y qué
no pudo juzgar; no edita nada.

Cubre dependencias hacia adelante, nombres repetidos, el presupuesto de ocho tareas, el acuerdo en
ambos sentidos entre las preguntas abiertas de cada feature y el roll-up, una fila de ledger por
tema, `uncovered: none`, que el nivel de riesgo de cada feature esté en su piso o por encima, que el `.txt` de orden de build coincida con el roadmap y no liste ninguna feature antes de una de la que depende, los umbrales
de tamaño, y la unicidad de nombre contra todo otro roadmap y todo directorio `specs/` —
incluida una feature construida que ningún roadmap nombra ya —, y un aviso para dos nombres en `docs/` que solo
difieren en mayúsculas, y, en cualquier sistema, un aviso para un nombre de feature o de sección que Windows no puede crear como directorio, y, solo en Windows nativo, una salida 2 con una línea `windows-case:` cuando el `.txt` del orden de construcción o el `ROADMAP-INDEX.md` junto a un roadmap existe con otra grafía de su nombre o de una carpeta por encima (otros ocho scripts dan la misma salida 2 para un archivo que leen por un nombre fijo, `pipeline.json` o `spec.md`, por ejemplo, siete de ellos también para una carpeta por encima). Un fallo es una pregunta para ti, no un veredicto.

La Fase 2 ejecuta las mismas comprobaciones al cerrar un roadmap; esto es para preguntar después.

### ¿Adónde fue mi cuota?

Pide — *"mide el costo de mis agentes"* — y la skill lee los transcritos de Claude Code de este
proyecto y muestra adónde fueron los tokens y el tiempo: por rol, por reintento, cuánto tiempo corrieron los
agentes de cada rol, cuántos corrieron a la vez, y cuánto de cada conversación es contexto que se acumula
turno tras turno. No edita nada ni ejecuta nada más. Guarda una línea base
antes de cambiar cómo corren los agentes, y compara después: un ahorro que nadie midió es una
suposición.

### ¿Qué versión tengo?

La versión vive en el campo `metadata.version` del frontmatter del propio `SKILL.md` de la skill.

Si instalaste **el plugin**, la respuesta es `/plugin update` — la única vía de instalación que se
actualiza sola.

Si instalaste **la skill simple** (`install.sh` o `install.ps1`), compara tu copia con la publicada
en `main`:

```bash
gh_version=$(curl -fsSL https://raw.githubusercontent.com/fabricandosuaideia/Spec-Driven-Roadmap/main/SKILL.md | sed -n 's/^ *version: *//p' | head -1 | tr -d '"')
printf 'installed: %s\ngithub:    %s\n' \
  "$(for f in .claude/skills/spec-driven-roadmap/SKILL.md ~/.claude/skills/spec-driven-roadmap/SKILL.md; do [ -f "$f" ] && { sed -n 's/^ *version: *//p' "$f" | head -1 | tr -d '"'; break; }; done || echo 'not installed')" \
  "${gh_version:-unreachable}"
```

Imprime dos líneas — por ejemplo, una copia que quedó en una versión antigua:

```
installed: 4.0.1
github:    4.1.0
```

Esos números son ilustrativos. Lo que dice algo es la comparación entre las dos líneas, no los
valores en sí.

El comando revisa primero la instalación de **proyecto** y cae a la **global** — la misma precedencia
que aplica Claude Code cuando ambas existen — e imprime `not installed` en la primera línea cuando no
encuentra ninguna. Una segunda línea con `unreachable` significa que la descarga falló, no que estés
al día — revisa la red y vuelve a ejecutarlo. En Windows, ejecútalo desde Git Bash o WSL. Cuando las
dos líneas difieran, sigue "Actualizar un proyecto que ya usa la skill" más abajo: el instalador con `--check`
(`-Check` en `install.ps1`) primero, luego `--force` (`-Force`).

La instalación de proyecto vive en `.claude/skills/spec-driven-roadmap/` y la global en
`~/.claude/skills/`; las dos pueden coexistir en versiones distintas, y la versión que cuenta es
siempre la de la copia que Claude Code cargó.

El [`CHANGELOG.md`](CHANGELOG.md) es el registro de qué cambió en cada versión.

## Prerrequisito

El roadmap entrega cada feature a [GitHub Spec Kit](https://github.com/github/spec-kit), que hace la construcción de verdad. Spec Kit es un proyecto de código abierto (MIT, GitHub, Inc.); esta skill es independiente de él. Necesita Python 3.11+ y [`uv`](https://docs.astral.sh/uv/). El preflight de la skill (abajo) imprime el comando de instalación y pregunta antes de instalar nada; ni él ni el instalador lo ejecutan nunca por ti. En tu proyecto, la versión fijada es:

```bash
uvx --from git+https://github.com/github/spec-kit@v1.4.1 specify init --here --force --non-interactive --integration claude --script sh --ignore-agent-tools
```

Esa es la versión contra la que se construyó esta skill (v1.4.1). El comando impreso se ejecutó una vez, exactamente como se imprime, el 2026-11-27, en un proyecto git nuevo dentro de un contenedor: `specify init` terminó con salida 0, cada archivo que lista el snapshot fijado (`benchmark/speckit-snapshot/PIN.json`, 29 archivos) se escribió idéntico (salvo las fechas de la instalación y el orden de las claves), el comando que imprime `preflight` es el que se ejecutó, y `preflight` después pasó; las opciones después de `specify init` son las que ejecutó. No se verificó si `--force` sobrescribe una constitution que ya escribiste: haz commit de `.specify/memory/constitution.md` antes, o ejecútalo en un proyecto que no tenga una. Después haz commit de `.specify/` y de `.claude/skills/`, junto con los archivos de roadmap en `docs/` — los worktrees de lane del pipeline se cortan desde commits y los necesitan versionados; `speckit-seed.py owed` imprime lo que tu commit todavía debe. Para comprobar la instalación:

```bash
python3 .claude/skills/spec-driven-roadmap/scripts/speckit-seed.py preflight
```

Si se niega con `feature-json-tracked`, `.specify/feature.json` (el puntero a la feature que se está construyendo, uno por worktree) está versionado o git no lo ignora; debe quedar sin versionar. Ejecuta `python3 .claude/skills/spec-driven-roadmap/scripts/speckit-seed.py preflight --root . --fix-gitignore` para agregarlo a `.gitignore`; la opción solo agrega esa línea. Si el archivo ya estaba versionado, ejecuta tú mismo `git rm --cached .specify/feature.json`, y haz commit de los dos cambios.

Sin Spec Kit instalado, el roadmap se genera igual — solo se omite el paso del seed, y te lo dice.

## Uso

Tres puntos de entrada, según lo que ya tengas:

| Tienes | Di | Esto produce |
|---|---|---|
| Un PRD, doc de arquitectura, ADRs, export de flowchart | `generate a roadmap from docs/PRD.md` | el roadmap directamente |
| Nada, y ninguna idea clara todavía | `plan product` / `I don't know what to build yet` | `docs/PROJECT.md` vía entrevista, luego el roadmap |
| Una base de código existente, sin doc de alcance | `map this codebase into a roadmap source` | `docs/CODEBASE-SUMMARY.md`, luego el roadmap |

La salida queda en `docs/` — un `ROADMAP.md` más un `roadmap.txt` legible por máquina con el orden de
build (o un `ROADMAP-INDEX.md` con un roadmap por sección, si eliges el modo multi-sección). Cada
feature lleva un nivel de riesgo — A, B o C, derivado de su tamaño y de lo que toca — que fija
cuánta verificación y cuántos intentos recibe. En los niveles A y B el verificador debe registrar los
fallos que plantó en el código, y en el nivel A debe ser un agente distinto del constructor: una
sesión que no puede iniciar uno marca su informe como `self-verified`, que el gate acepta con un aviso
en los niveles B y C y rechaza en el nivel A. La posición en el backlog vive en un bloque `## Status`
que la skill reescribe en cada seed y mantiene pequeño: lo que las ejecuciones anteriores escribieron
ahí pasa, textual, a `docs/roadmap-history.md`. El seed también escribe dos cosas que Spec Kit lee: la región gestionada de `.specify/memory/constitution.md` (tus decisiones ya cerradas para todo el proyecto, el comando de prueba, las reglas de proceso fijas) y `.specify/feature.json` (la feature a construir a continuación). El texto que escribiste en la constitution fuera de la región nunca se toca.

**Qué necesita Claude Code.** Un "sí" abajo se leyó en el archivo que la fila indica. "no probado" significa que nadie ejecutó esa parte en otra herramienta: no es una promesa de que funcione allí ni una afirmación de que falle allí.

| Parte | Necesita Claude Code | Necesita | Evidencia |
|---|---|---|---|
| La entrevista y el roadmap (`scripts/check-roadmap.py` lo revisa) | no probado | `python3` para el linter | `scripts/check-roadmap.py` |
| El bloque `## Status` y los scripts de gate | no probado | `python3` | `scripts/status-block.py`, `scripts/gate-run.py` |
| El seed de Spec Kit y su preflight | no probado | `python3`, y los comandos de Spec Kit instalados en `.claude/skills/speckit-specify/SKILL.md` | `scripts/speckit-seed.py` |
| Opción A | no probado | una sesión que pueda ejecutar la familia de comandos `/speckit-specify` | `references/speckit-cycle.md` |
| Opción B | no probado | una sesión con un comando `/loop` propio, y sub-agentes para que cada rol corra aparte | `references/handover-prompt.md` |
| Opción C | sí | la herramienta Workflow | `references/handover-prompt.md` |
| Modo gestor | sí | la herramienta Workflow | `references/manager-mode.md` |
| `scripts/write-agents.py` | no probado | `python3`, y una herramienta que lea `.claude/agents/roadmap-*.md` | `scripts/write-agents.py` |
| `scripts/measure-agents.py` | sí | `python3`, y los transcritos de Claude Code del proyecto | `scripts/measure-agents.py` |
| La parte de pago del benchmark | sí | una sesión headless `claude -p` | `benchmark/README.md` |
| Los instaladores | no probado | `curl` y `tar` para `install.sh`, PowerShell para `install.ps1`; los dos escriben en `.claude/skills/spec-driven-roadmap/` | `install.sh`, `install.ps1` |

Al terminar la ejecución, la skill te pregunta cómo quieres construir y te entrega un prompt con los
nombres y rutas ya resueltos. Pégalo en una sesión nueva.

- **A — una feature a la vez.** Dice:

  ```
  Build the feature `<name>` with GitHub Spec Kit. First do the one-time setup of section 2a of
  .claude/skills/spec-driven-roadmap/references/speckit-cycle.md, which starts with
  `python3 .claude/skills/spec-driven-roadmap/scripts/speckit-seed.py preflight --root . --fix-gitignore` and goes on to
  the gate I confirm, the constitution, the commit I make and a second preflight; stop if a step refuses.
  Work in `specs/<name>/` — that exact directory name — with SPECIFY_FEATURE_DIRECTORY=specs/<name> in
  every shell command, and follow .claude/skills/spec-driven-roadmap/references/speckit-cycle.md: /speckit-specify with the
  description printed by `python3 .claude/skills/spec-driven-roadmap/scripts/feature-brief.py <name> --for specify`, then,
  with the human present, /speckit-clarify while questions remain, /speckit-plan with its `--for plan` output,
  /speckit-tasks and /speckit-implement. The `## Cross-Cutting Decisions` of docs/ROADMAP.md are settled and are
  in the project's constitution: do not re-decide what they answer. Tests are required for every acceptance
  scenario. Do not open docs/ROADMAP.md whole; if the script cannot run, read only its `### <name>` entry and
  the lines naming <name>.
  ```

  El constructor lee solo la porción del roadmap de su feature, nunca el archivo entero: cada
  turno de un agente vuelve a leer lo que ya leyó.
- **B — un `/loop` sobre un roadmap**, sin supervisión. La sesión del loop solo coordina: cada
  feature la construye un sub-agente nuevo y la verifica otro, y la skill escribe
  `.claude/agents/roadmap-*.md` para que cada rol tenga su propio ajuste de esfuerzo (`medium` por defecto). Toda pregunta abierta
  de ese roadmap se cierra contigo antes, porque después nadie estará ahí para responder.
- **C — una ejecución en pipeline, solo Claude Code.** Un script de Workflow que la skill incluye
  construye el roadmap con un agente nuevo por rol — constructor, un probador que da a tu gate un
  veredicto por árbol, el verificador, un revisor para el nivel de riesgo A, un integrador, y tu barrera del lote
  (`barrierGate`) si dejas la suite entera para ella — y devuelve una línea por feature.
  Confirmas los comandos de gate una sola vez; un gate más largo que los 10 minutos de un comando se
  ejecuta desacoplado y se espera; `bench-gate.py` puede medir su tiempo por ti. Spec Kit no tiene señal propia de "terminado": la skill incluye `speckit-gate.py`, un gate de solo lectura que rechaza una feature cuyo informe falta, está desactualizado (el código cambió después de escribirlo) o cuyas tareas no están todas marcadas, o donde falta una tarea que un `tasks.md` anterior, ya en un commit, tenía.

**Un principio que escribiste tú ya no detiene una ejecución sin supervisión.** Cuando una entrada del roadmap pide
algo que un principio de tu constitution, fuera de la región gestionada, prohíbe, B, C y el modo gestor construyen lo
que la entrada pide y registran el principio y el motivo en la tabla Complexity Tracking del plan. Esto incluye reglas
de seguridad y de datos. Lee esa tabla. Un principio dentro de la región gestionada sigue deteniendo la feature.

La [guía](guide/HOW-IT-WORKS.es.md) explica qué cede cada opción a cambio.

**Verificación de hardware.** Antes de una ejecución del pipeline, `hardware-probe.py` lee lo que informa la máquina y propone números de workers, límite de memoria y lanes, todos marcados como no medidos hasta que los confirmes; la respuesta vive en la clave `hardware` de `docs/process/pipeline.json`, que es solo tuya. `bench-workers.py` puede cambiar una suposición por un barrido medido, y solo cuando lo inicias en una terminal. El paso de planificación informa si la confirmación sigue valiendo para esta máquina, se niega a imprimir un lanzamiento mientras la clave `hardware` no esté respondida, y nunca decide un número por sí mismo.

**Modo gestor — el backlog entero, sin nadie mirando.** En Claude Code,
puedes pedir el *"manager mode"* (modo gestor): un Workflow recorre cada sección pendiente, en el
orden de build, descompone cada una justo antes de construirla — **decidiendo él mismo las
preguntas abiertas y marcando cada decisión como `Decided by the manager`** para que la revises — y
la construye con el pipeline de la opción C. Solo se ejecuta con tu delegación por escrito
(`manager.delegation` en `docs/process/pipeline.json`), se detiene antes de las secciones que
reserves (`stopAt`), ante una barrera en rojo, y nunca construye sobre una sección que no terminó.
Fuera del modo gestor, la skill nunca decide por ti. Dos niveles, como permisos más estrechos o más
amplios: `decide` te deja lo que se rompe (una barrera en rojo detiene la ejecución; una sección que no termina te
espera, con todo lo que depende de ella); `unblock` también hace el triaje de una
barrera en rojo por script y la repara, con un verificador independiente antes de cualquier merge.
Experimental.

## Actualizar un proyecto que ya usa la skill

Los proyectos nuevos no necesitan nada de esto. Un proyecto que planificó una versión anterior recibe
el comportamiento nuevo en una sola ejecución:

1. Instala la nueva versión en ese proyecto — vuelve a ejecutar el instalador, o `/plugin update` si es un plugin.
   Antes, ejecuta el instalador con `--check` (`-Check` en `install.ps1`): no cambia nada y lista los archivos de tu
   copia instalada que difieren de la versión publicada que dice ser, porque un parche que aplicaste en local se
   reemplaza con una reinstalación simple, y la configuración que dependía de él deja de funcionar.
2. En ese proyecto, pide *"upgrade this project"* (o escribe `/spec-driven-roadmap upgrade this project`).

Entonces la skill guarda una línea base de costos a partir de las transcripciones del propio proyecto
(`docs/process/cost-baseline.json`), revisa el roadmap con el linter, vuelve a ejecutar su seed — que
mueve el `## Status` viejo a `docs/roadmap-history.md` — ofrece reemplazar las
líneas puente antiguas en tu `CLAUDE.md` (solo si dices que sí), revisa `docs/process/pipeline.json`, te dice qué cambió
por defecto desde tu versión y pregunta cómo quieres construir. Nunca regenera el roadmap ni renombra una feature.
Abre una **sesión nueva de Claude Code** entre los dos pasos: una sesión que ya leyó la versión vieja conserva su texto,
así que pedir ambos en una frase (*"reinstall spec-driven-roadmap in this project, then upgrade this project"*) ejecuta la
ruta vieja. Cuando ya
haya algunas features construidas, pide otra vez *"measure my agent cost"*: la comparación con
esa línea base es la única prueba de que la actualización ahorró algo.

Dos cosas a tener en cuenta. Los tipos de sub-agente de `.claude/agents/` se cargan al iniciar una
sesión en el proyecto, así que abre una sesión nueva después de que la opción B los escriba. Y un
`CLAUDE_CODE_EFFORT_LEVEL` definido en tu entorno anula el esfuerzo que fija cada uno de ellos.

## Trabajar en la propia skill

[`CONTRIBUTING.md`](CONTRIBUTING.md) — preparación del entorno, y los dos directorios que un clon no
recibe. [`CLAUDE.md`](CLAUDE.md) — las reglas de trabajo que un agente sigue aquí.
[`benchmark/`](benchmark/) — un fixture congelado con siete ambigüedades plantadas, una clave de
respuestas, y un marcador por versión.

## Cómo encaja con Spec Kit

Las dos son dueñas de archivos distintos y nunca chocan:

- **Esta skill** es dueña de `docs/` — los roadmaps, el orden de build, el estado del backlog, su historial
  (`docs/roadmap-history.md`) y la configuración del pipeline (`docs/process/pipeline.json`: el gate que confirmas y los ajustes de la opción C). Con
  la opción B y sub-agentes, también escribe `.claude/agents/roadmap-*.md`.
- **Spec Kit** es dueño de `specs/` y `.specify/`: specs, planes, tareas, informes de verificación.

Las únicas escrituras en el espacio de nombres de Spec Kit son la región gestionada de la constitution y `feature.json`, hechas por `speckit-seed.py`. Una feature está terminada cuando `speckit-gate.py` lo dice a partir de su `specs/<feature>/verification.md`, nunca controlada a mano.
