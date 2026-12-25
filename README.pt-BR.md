# Spec-Driven-Roadmap

🌐 **Disponível em:** [English](README.md) · [Português](README.pt-BR.md) · [Español](README.es.md)

Criador de Roadmap e Plano de Produto para o GitHub Spec Kit.

Uma skill do Claude Code que decide **o que construir e em que ordem**, e então repassa o trabalho.
Ela transforma o escopo de um sistema — um documento existente, uma entrevista quando você não tem
um, ou uma base de código existente — em um backlog de features ordenado por dependência, e semeia o
GitHub Spec Kit para que ele possa começar a construir a feature um.

É uma **prequela** do ciclo de build. Ela nunca escreve specs, planos, tasks ou código.

📖 **Novo por aqui? Leia primeiro o guia de como funciona:**
[English](guide/HOW-IT-WORKS.md) · [Português](guide/HOW-IT-WORKS.pt-BR.md) · [Español](guide/HOW-IT-WORKS.es.md)

## Instalação

### Como plugin (recomendado)

Funciona em todo SO onde o Claude Code roda e é o **único caminho de instalação com atualização
embutida** — o caminho da skill simples, abaixo, não se atualiza sozinho, então subir de versão por
lá significa rodar o instalador de novo. Instale uma vez e o `/plugin update` mantém tudo em dia:

```
/plugin marketplace add fabricandosuaideia/Spec-Driven-Roadmap
/plugin install spec-driven-roadmap@fabricandosuaideia
```

Qualquer um dos dois caminhos de instalação traz só esta skill; o GitHub Spec Kit é instalado por projeto (veja Pré-requisito).

### Como skill simples — macOS, Linux, WSL, Git Bash

> **No Windows, num terminal PowerShell, não use este bloco — vá para [Windows](#windows-powershell).**
> Com o WSL instalado, `bash` no PowerShell é o *lançador do WSL*: o pipe roda dentro do Linux e o
> terminal vira WSL. (E no Windows PowerShell 5.1, `curl` é um alias que rejeita `-fsSL`.)

```bash
curl -fsSL https://raw.githubusercontent.com/fabricandosuaideia/Spec-Driven-Roadmap/main/install.sh | bash
```

Instala em `.claude/skills/spec-driven-roadmap/` no projeto atual.

Com flags — note o `-s --`, que é obrigatório ao usar pipe para o bash:

```bash
curl -fsSL .../install.sh | bash -s -- --global   # instala em ~/.claude/skills/
curl -fsSL .../install.sh | bash -s -- --force    # sobrescreve uma instalação existente
```

### Windows (PowerShell)

`install.sh` precisa de bash. Para PowerShell nativo (5.1+, vem com Windows 10 e posteriores) use
`install.ps1` — não precisa de curl, tar, bash ou WSL, e continua no terminal em que você está:

```powershell
irm https://raw.githubusercontent.com/fabricandosuaideia/Spec-Driven-Roadmap/main/install.ps1 | iex
```

A forma via pipe não aceita parâmetros. Para `-Global` ou `-Force`, baixe o arquivo antes:

```powershell
irm https://raw.githubusercontent.com/fabricandosuaideia/Spec-Driven-Roadmap/main/install.ps1 -OutFile install.ps1
.\install.ps1 -Global -Force
```

A skill em si é markdown mais 21 scripts auxiliares em Python 3 (Python 3.11 ou posterior, só biblioteca padrão). Eles rodam no Linux,
no WSL 2 e no Windows nativo (veja Plataformas abaixo) e devem rodar no macOS (não testado); só o instalador muda por
SO. Eles convertem um projeto de roadmap único
em roadmaps por seção, conferem um roadmap, medem quanto as execuções de agentes custam, imprimem só
o trecho do roadmap que o construtor de uma feature precisa, mantêm pequeno o bloco de status do
roadmap, escrevem as definições de sub-agente que um loop dispara, planejam uma execução da esteira, cronometram o gate completo do projeto, rodam um teste que falha antes e depois de um lote de merges, registram o commit que uma barreira verde provou, listam as edições de testes existentes que o modo gestor exige declarar e recusam o merge de uma branch que alterou o seu `docs/process/pipeline.json` (`config-guard.py`), listam os passos destrutivos que uma delegação do modo gestor não nomeia (`destructive-scan.py`) e mantêm o registro de lições de features anteriores que um construtor seguinte lê (`lessons.py`); também avaliam se uma feature está pronta (`speckit-gate.py`), preparam o projeto para o Spec Kit (`speckit-seed.py`), rodam o seu gate uma vez por árvore (`gate-run.py`), guardam as contagens de testes e a prova da main (`gate-facts.py`) e leem a sua máquina para propor números de workers e de memória que você confirma (`hardware-probe.py`, `bench-workers.py`); `sdrlib.py` é a biblioteca que todos compartilham;
cada um precisa de um `python3` funcionando no PATH. No Windows nativo, esse `python3` precisa iniciar o Python 3.11 ou posterior no Git Bash, onde o Claude Code roda os comandos, e o instalador do python.org cria `python.exe` e `py.exe`, não `python3.exe` (um `python3` na pasta WindowsApps é o atalho da Microsoft Store, ou o alias de um Python instalado pela Store): faça o `python3` iniciar o Python 3.11+ no sh do Git for Windows, por exemplo com o pyenv-win (`pyenv global <version>`) ou com uma cópia ou alias `python3.exe` no PATH do Windows antes do WindowsApps, ou escreva o seu gate com `py -3`; se o `python3` só abre a Microsoft Store, desligue o alias de execução de aplicativo `python3` nas Configurações do Windows. O `install.ps1` confere isso e avisa. Um comando seu que termina com um código de 129 a 192 (ou 124, ou um código negativo) é lido como encerrado por fora, não como teste que falhou: faça o seu comando de teste usar outros códigos de saída para dizer que os testes falharam. No Claude Code a skill também traz dois scripts de
Workflow: um constrói um roadmap com um agente novo por papel — construtor, provador, verificador,
revisor, mesclador — e o outro roda o modo gestor sobre todas as seções; cada um só roda quando você pede. Dentro do WSL 2, use o python3 da distribuição (3.11 ou posterior).

#### Plataformas

| | Linux | WSL 2 | Windows (nativo) | macOS |
|---|---|---|---|---|
| Instalador | `install.sh`: testado | `install.sh`: testado | `install.ps1`: testado no Windows PowerShell 5.1.26100.10248 e no PowerShell 7.6.11 (2026-12-22 e 23), e no PowerShell 7 (Linux); o PowerShell 7 recusa instalar a partir de uma pasta em `\\wsl.localhost` (use o Windows PowerShell 5.1) | `install.sh`: não testado |
| Scripts auxiliares | Python 3.11+ (testado no 3.12) | Python 3.11+ (testado no 3.12) | Python 3.12.10 e 3.13.6: testado (de 2026-12-10 a 2026-12-25); 3.11.9 testado em parte; o gate roda no `sh` do Git for Windows (o Git for Windows é obrigatório); os limites de memória limitam a memória comprometida, não a memória residente; precisa de `python3` no Git Bash (veja acima) | não testado |
| Uma sessão do Claude Code | as sessões reais do benchmark, que o mantenedor rodou no WSL 2 (os resultados: as entradas 5.0.0 e 6.0.0 do [`CHANGELOG.md`](CHANGELOG.md); `benchmark/RESULTS.md`) | as sessões reais do benchmark (os mesmos registros) | testada uma vez: opção A, uma feature, numa árvore anterior do port (2026-12-08, Claude Code 2.1.332) | não testada |

No Windows nativo: não existe load average (a média de carga), então o `bench-gate.py` não consegue dizer se a máquina estava ocupada enquanto cronometrava o seu gate (a linha dele diz `load unmeasured`); a trava do `status-block.py` é um arquivo na pasta temporária do seu usuário, não o próprio diretório, então dois usuários diferentes do Windows escrevendo o mesmo arquivo de status não são impedidos um pelo outro; um link trocado enquanto um script escreve um arquivo é uma condição de corrida que o POSIX não tem; e um processo que um serviço do sistema inicia roda fora do Job Object que contém os comandos de uma execução, então não é encerrado junto com eles. E quando um comando do gate quebra com um estouro de pilha, uma falha rápida (fast fail) ou alguns outros términos anormais, o `sh` do Git for Windows informa isso com o código de saída `127`, que os scripts leem como uma falha comum do gate (um vermelho, definitivo como qualquer outro), não como uma quebra: nada avisa que ele quebrou. O `measure-agents.py` nomeia a pasta de transcritos de um projeto pela regra que o Claude Code usa no Linux, o que não foi conferido com o Claude Code no Windows: ele diz onde procurou, e `--transcripts` acrescenta uma pasta a ler. O `bench-gate.py` e o `hardware-probe.py` leem a contagem de CPUs da máquina, não as CPUs que o processo tem permissão de usar. O worktree temporário que o `speckit-seed.py` usa para o ponteiro da feature é só tão privado quanto a pasta temporária do seu usuário: os bits de permissão POSIX não são conferidos no Windows. A opção C, o modo gestor, o modelo do `/loop` e a caminhada no navegador não rodaram no Windows nativo; os prompts da opção C (que o modo gestor também executa) e os da caminhada no navegador trazem receitas de shell POSIX (`nohup`, `tail --pid`; `set -m`), e o modelo do `/loop` não traz nenhuma. Os caminhos de recusa e de reversão da conversão de roadmap único em roadmaps por seção (`convert-to-multi.py`) só foram testados no Linux: no Windows nativo ele rodou o `--help` e uma conversão.

Alguns casos de teste dos próprios scripts criam links simbólicos, e o Windows só deixa um usuário comum fazer isso com o Modo de Desenvolvedor ligado (Settings > System > Advanced > For developers); sem ele, esses casos imprimem `NOT RUN`. O [`CONTRIBUTING.md`](CONTRIBUTING.md) traz os detalhes para quem mantém o projeto.

Python 3.9 e 3.10 não são suportados (os dois já passaram do fim de vida); uma execução dos testes dos scripts neles está registrada no changelog.

### Meu roadmap está sadio?

Peça — *"confere meu roadmap"* — e a skill roda as próprias sanity checks sobre o que ela gerou,
inclusive um roadmap que cresceu ao longo de várias ondas. Ela reporta o que falhou, o que é aviso e
o que não conseguiu julgar; nada é editado.

Cobre dependências para frente, nomes repetidos, o orçamento de oito tasks, o acordo nos dois
sentidos entre as perguntas abertas de cada feature e o roll-up, uma linha de ledger por tema,
`uncovered: none`, o nível de risco de cada feature no piso dela ou acima, o `.txt` de ordem de build batendo com o roadmap e sem nenhuma feature antes de uma da qual ela depende, os limiares de tamanho, e
unicidade de nome contra todo outro roadmap e todo diretório `specs/` — inclusive uma
feature construída que nenhum roadmap nomeia mais —, e um aviso para dois nomes em `docs/` que só
diferem por maiúsculas, e, em qualquer sistema, um aviso para um nome de feature ou de seção que o Windows não consegue criar como diretório, e, só no Windows nativo, uma saída 2 com uma linha `windows-case:` quando o `.txt` da ordem de construção ou o `ROADMAP-INDEX.md` ao lado de um roadmap existe com outra grafia do nome ou de uma pasta acima dele (outros oito scripts dão a mesma saída 2 para um arquivo que leem por um nome fixo, o `pipeline.json` ou o `spec.md`, por exemplo, sete deles também para uma pasta acima dele). Uma falha é uma pergunta para você, não um veredito.

A Phase 2 roda as mesmas checagens sempre que fecha um roadmap; isto aqui é para perguntar depois.

### Para onde foi minha cota?

Peça — *"mede o custo dos meus agentes"* — e a skill lê os transcritos do Claude Code deste projeto e
mostra para onde os tokens e o tempo foram: por papel, por nova tentativa, quanto tempo os agentes de cada
papel rodaram, quantos rodaram ao mesmo tempo, e quanto de cada conversa é contexto se acumulando turno após turno. Não edita nada e não roda mais nada. Salve uma linha de base antes de
mudar como os agentes rodam, e compare depois: economia que ninguém mediu é chute.

### Qual versão eu tenho?

A versão fica no campo `metadata.version` do frontmatter do próprio `SKILL.md` da skill.

Se você instalou **o plugin**, a resposta é `/plugin update` — o único caminho de instalação que se
atualiza sozinho.

Se você instalou **a skill simples** (`install.sh` ou `install.ps1`), compare sua cópia com a
publicada no `main`:

```bash
gh_version=$(curl -fsSL https://raw.githubusercontent.com/fabricandosuaideia/Spec-Driven-Roadmap/main/SKILL.md | sed -n 's/^ *version: *//p' | head -1 | tr -d '"')
printf 'installed: %s\ngithub:    %s\n' \
  "$(for f in .claude/skills/spec-driven-roadmap/SKILL.md ~/.claude/skills/spec-driven-roadmap/SKILL.md; do [ -f "$f" ] && { sed -n 's/^ *version: *//p' "$f" | head -1 | tr -d '"'; break; }; done || echo 'not installed')" \
  "${gh_version:-unreachable}"
```

Ele imprime duas linhas — por exemplo, uma cópia parada em uma versão antiga:

```
installed: 4.0.1
github:    4.1.0
```

Esses números são ilustrativos. O que diz alguma coisa é a comparação entre as duas linhas, não os
valores em si.

O comando checa primeiro a instalação de **projeto** e cai para a **global** — a mesma precedência
que o Claude Code aplica quando as duas existem — e imprime `not installed` na primeira linha quando
não encontra nenhuma. Uma segunda linha com `unreachable` significa que o download falhou, não que
você está em dia — verifique a rede e rode de novo. No Windows, rode pelo Git Bash ou pelo WSL.
Quando as duas linhas divergirem, siga "Atualizando um projeto que já usa a skill" abaixo: o instalador com
`--check` (`-Check` no `install.ps1`) primeiro, depois `--force` (`-Force`).

A instalação de projeto fica em `.claude/skills/spec-driven-roadmap/` e a global em
`~/.claude/skills/`; as duas podem coexistir em versões diferentes, e a versão que vale é sempre a
da cópia que o Claude Code carregou.

O [`CHANGELOG.md`](CHANGELOG.md) é o registro do que mudou em cada versão.

## Pré-requisito

O roadmap repassa cada feature ao [GitHub Spec Kit](https://github.com/github/spec-kit), que faz a construção de fato. O Spec Kit é um projeto de código aberto (MIT, GitHub, Inc.); esta skill é independente dele. Ele precisa de Python 3.11+ e do [`uv`](https://docs.astral.sh/uv/). O preflight da skill (abaixo) imprime o comando de instalação e pergunta antes de instalar qualquer coisa; nem ele nem o instalador jamais o executam por você. No seu projeto, a versão fixada é:

```bash
uvx --from git+https://github.com/github/spec-kit@v1.4.1 specify init --here --force --non-interactive --integration claude --script sh --ignore-agent-tools
```

Essa é a versão contra a qual esta skill foi construída (v1.4.1). O comando impresso foi executado uma vez, exatamente como impresso, em 2026-11-27, em um projeto git novo dentro de um contêiner: o `specify init` terminou com saída 0, todo arquivo que o snapshot fixado lista (`benchmark/speckit-snapshot/PIN.json`, 29 arquivos) foi escrito idêntico (exceto as datas da instalação e a ordem das chaves), o comando que o `preflight` imprime é o que foi executado, e o `preflight` depois passou; as opções depois de `specify init` são as que ele rodou. Não foi verificado se o `--force` sobrescreve uma constitution que você já escreveu: faça commit de `.specify/memory/constitution.md` antes, ou rode isto em um projeto que não tenha uma. Depois faça commit de `.specify/` e de `.claude/skills/`, junto com os arquivos de roadmap em `docs/` — os worktrees de lane da esteira são cortados de commits e precisam deles versionados; `speckit-seed.py owed` imprime o que o seu commit ainda deve. Para conferir a instalação:

```bash
python3 .claude/skills/spec-driven-roadmap/scripts/speckit-seed.py preflight
```

Se ele recusar com `feature-json-tracked`, o `.specify/feature.json` (o ponteiro para a feature em construção, um por worktree) está commitado ou o git não o ignora; ele precisa ficar fora do versionamento. Rode `python3 .claude/skills/spec-driven-roadmap/scripts/speckit-seed.py preflight --root . --fix-gitignore` para adicioná-lo ao `.gitignore`; a opção só adiciona essa linha. Se o arquivo já estava commitado, rode você mesmo `git rm --cached .specify/feature.json`, e faça o commit das duas mudanças.

Sem o Spec Kit instalado, o roadmap ainda é gerado — só a etapa de seed é pulada, e ele avisa isso.

## Uso

Três pontos de entrada, dependendo do que você já tem:

| Você tem | Diga | Isso produz |
|---|---|---|
| Um PRD, doc de arquitetura, ADRs, export de fluxograma | `generate a roadmap from docs/PRD.md` | o roadmap diretamente |
| Nada, e nenhuma ideia clara ainda | `plan product` / `I don't know what to build yet` | `docs/PROJECT.md` via entrevista, depois o roadmap |
| Uma base de código existente, sem doc de escopo | `map this codebase into a roadmap source` | `docs/CODEBASE-SUMMARY.md`, depois o roadmap |

A saída fica em `docs/` — um `ROADMAP.md` mais um `roadmap.txt` legível por máquina com a ordem de
build (ou um `ROADMAP-INDEX.md` com um roadmap por seção, se você escolher o modo multi-seção). Toda feature
carrega um nível de risco — A, B ou C, derivado do tamanho dela e do que ela toca — que define quanta
verificação e quantas tentativas ela recebe. Nos níveis A e B o verificador precisa registrar as falhas que
plantou no código, e no nível A ele precisa ser um agente diferente do construtor: uma sessão que não
consegue iniciar um marca o relatório como `self-verified`, que o gate aceita com um aviso nos níveis B e C
e recusa no nível A. A posição no backlog fica em um bloco `## Status` que a skill reescreve a cada seed e
mantém pequeno: o que execuções anteriores escreveram nele vai, literal,
para `docs/roadmap-history.md`. O seed também escreve duas coisas que o Spec Kit lê: a região gerenciada de `.specify/memory/constitution.md` (as suas decisões já fechadas para o projeto inteiro, o comando de teste, as regras de processo fixas) e `.specify/feature.json` (a feature a construir em seguida). O texto que você escreveu na constitution fora da região nunca é tocado.

**O que precisa do Claude Code.** Um "sim" abaixo foi lido no arquivo que a linha indica. "não testado" significa que ninguém rodou essa parte em outra ferramenta: não é promessa de que roda lá nem afirmação de que falha lá.

| Parte | Precisa do Claude Code | Precisa de | Evidência |
|---|---|---|---|
| A entrevista e o roadmap (o `scripts/check-roadmap.py` o confere) | não testado | `python3` para o linter | `scripts/check-roadmap.py` |
| O bloco `## Status` e os scripts de gate | não testado | `python3` | `scripts/status-block.py`, `scripts/gate-run.py` |
| O seed do Spec Kit e o preflight dele | não testado | `python3`, e os comandos do Spec Kit instalados em `.claude/skills/speckit-specify/SKILL.md` | `scripts/speckit-seed.py` |
| Opção A | não testado | uma sessão que consiga rodar a família de comandos `/speckit-specify` | `references/speckit-cycle.md` |
| Opção B | não testado | uma sessão com um comando `/loop` próprio, e sub-agentes para cada papel rodar separado | `references/handover-prompt.md` |
| Opção C | sim | a ferramenta Workflow | `references/handover-prompt.md` |
| Modo gestor | sim | a ferramenta Workflow | `references/manager-mode.md` |
| `scripts/write-agents.py` | não testado | `python3`, e uma ferramenta que leia `.claude/agents/roadmap-*.md` | `scripts/write-agents.py` |
| `scripts/measure-agents.py` | sim | `python3`, e os transcritos do Claude Code do projeto | `scripts/measure-agents.py` |
| A parte paga do benchmark | sim | uma sessão headless `claude -p` | `benchmark/README.md` |
| Os instaladores | não testado | `curl` e `tar` para o `install.sh`, PowerShell para o `install.ps1`; os dois escrevem em `.claude/skills/spec-driven-roadmap/` | `install.sh`, `install.ps1` |

Ao fim da execução, a skill pergunta como você quer construir e entrega um prompt com os nomes e os
caminhos já resolvidos. Cole-o em uma sessão nova.

- **A — uma feature por vez.** Ele fica assim:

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

  O construtor lê só a fatia do roadmap que é da sua feature, nunca o arquivo inteiro: a cada turno, um
  agente relê tudo o que já leu.
- **B — um `/loop` sobre um roadmap**, sem supervisão. A sessão do loop só coordena: cada feature é
  construída por um sub-agente novo e verificada por outro, e a skill escreve
  `.claude/agents/roadmap-*.md` para que cada papel tenha a própria configuração de esforço (`medium` por padrão). Toda pergunta aberta
  desse roadmap é fechada com você antes, porque depois não haverá ninguém para responder.
- **C — uma execução da esteira, só no Claude Code.** Um script de Workflow que a skill traz constrói o
  roadmap com um agente novo por papel — construtor, um provador que dá ao seu gate um veredito por árvore, o
  verificador, um revisor para o nível de risco A, um mesclador, e a sua barreira do lote
  (`barrierGate`) se você deixa a suíte inteira para ela — e devolve uma linha por feature. Você
  confirma os comandos de gate uma vez; um gate mais longo que os 10 minutos de um comando roda
  desanexado e é esperado; o `bench-gate.py` pode cronometrá-lo para você. O Spec Kit não tem sinal próprio de "pronto": a skill traz o `speckit-gate.py`, um gate só de leitura que recusa uma feature cujo relatório está ausente, velho (o código mudou depois que ele foi escrito) ou cujas tasks não estão todas marcadas, ou em que falta uma task que um `tasks.md` commitado antes tinha.

**Um princípio que você mesmo escreveu não para mais uma execução sem supervisão.** Quando uma entrada do roadmap pede
algo que um princípio da sua constitution, fora da região gerenciada, proíbe, B, C e o modo gestor constroem o que a
entrada pede e registram o princípio e o motivo na tabela Complexity Tracking do plano. Isso inclui regras de segurança
e de dados. Leia essa tabela. Um princípio dentro da região gerenciada continua parando a feature.

O [guia](guide/HOW-IT-WORKS.pt-BR.md) explica o que cada opção troca.

**Verificação de hardware.** Antes de uma execução da esteira, o `hardware-probe.py` lê o que a máquina informa e propõe números de workers, limite de memória e lanes, todos marcados como não medidos até você confirmar; a resposta fica na chave `hardware` de `docs/process/pipeline.json`, que é só sua. O `bench-workers.py` pode trocar um palpite por uma varredura medida, e só quando você o inicia num terminal. O passo de planejamento informa se a confirmação ainda vale para esta máquina, se recusa a imprimir um lançamento enquanto a chave `hardware` estiver sem resposta, e nunca decide um número sozinho.

**Modo gestor — o backlog inteiro, sem ninguém olhando.** No Claude Code,
você pode pedir o *"manager mode"* (modo gestor): um Workflow percorre toda seção que falta, na ordem
de construção, decompõe cada uma logo antes de construí-la — **decidindo ele mesmo as perguntas
abertas e marcando cada decisão como `Decided by the manager`** para você revisar — e a constrói com
a esteira da opção C. Ele só roda com a sua delegação por escrito (`manager.delegation` em
`docs/process/pipeline.json`), para antes das seções que você reservar (`stopAt`), numa barreira
vermelha, e nunca constrói sobre uma seção que não terminou. Fora do modo gestor, a skill nunca
decide por você. Dois níveis, como permissões mais estreitas ou mais amplas: `decide` deixa com você o
que quebra (uma barreira vermelha para a execução; uma seção que não termina espera por você, com tudo o que
depende dela); `unblock` também faz a triagem de uma barreira vermelha por script e a conserta,
com um conferente independente antes de qualquer merge. Experimental.

## Atualizando um projeto que já usa a skill

Projetos novos não precisam de nada aqui. Um projeto que uma versão anterior planejou recebe o
comportamento novo em uma execução:

1. Instale a versão nova nesse projeto — rode o instalador de novo, ou `/plugin update` no caso de plugin. Antes,
   rode o instalador com `--check` (`-Check` no `install.ps1`): ele não muda nada e lista os arquivos da sua cópia
   instalada que diferem da versão publicada que ela diz ser, porque um remendo que você fez localmente é
   substituído por uma reinstalação simples, e a configuração que dependia dele para de funcionar.
2. Nesse projeto, peça *"atualiza este projeto"* (ou digite `/spec-driven-roadmap upgrade this project`).

A skill então salva uma linha de base de custo a partir dos transcritos do próprio projeto
(`docs/process/cost-baseline.json`), confere o roadmap, roda de novo o seed dela — que move o `## Status`
antigo para `docs/roadmap-history.md` —, oferece trocar as linhas de ponte antigas
no seu `CLAUDE.md` (só com o seu sim), confere o `docs/process/pipeline.json`, diz o que mudou por padrão desde a sua
versão e pergunta como você quer construir. Ela nunca regenera o roadmap nem renomeia uma feature. Abra uma **sessão
nova do Claude Code** entre os dois passos: uma sessão que já leu a versão antiga guarda o texto dela, então pedir os
dois numa frase (*"reinstala o spec-driven-roadmap neste projeto e depois atualiza este projeto"*) roda a rota antiga. Depois que algumas features
estiverem construídas, peça de novo *"mede o custo dos meus agentes"*: a comparação com essa linha de
base é a única prova de que a atualização economizou alguma coisa.

Duas coisas para saber. Os tipos de sub-agente em `.claude/agents/` são carregados quando uma sessão
começa no projeto, então abra uma sessão nova depois que a opção B os escrever. E um
`CLAUDE_CODE_EFFORT_LEVEL` definido no seu ambiente sobrepõe o esforço que cada um deles define.

## Trabalhando na própria skill

[`CONTRIBUTING.md`](CONTRIBUTING.md) — preparação do ambiente, e os dois diretórios que um clone não
recebe. [`CLAUDE.md`](CLAUDE.md) — as regras de trabalho que um agente segue aqui.
[`benchmark/`](benchmark/) — uma fixture congelada com sete ambiguidades plantadas, um gabarito, e um
placar por versão.

## Como se encaixa com o Spec Kit

As duas são donas de arquivos diferentes e nunca colidem:

- **Esta skill** é dona de `docs/` — os roadmaps, a ordem de build, o status do backlog, o histórico dele
  (`docs/roadmap-history.md`) e a configuração da esteira (`docs/process/pipeline.json`: o gate que você confirma e os ajustes da opção C). Com
  a opção B e sub-agentes, ela também escreve `.claude/agents/roadmap-*.md`.
- **O Spec Kit** é dono de `specs/` e `.specify/`: specs, planos, tasks, relatórios de verificação.

As únicas escritas no namespace do Spec Kit são a região gerenciada da constitution e o `feature.json`, feitas pelo `speckit-seed.py`. Uma feature está pronta quando o `speckit-gate.py` diz isso a partir do `specs/<feature>/verification.md` dela, nunca controlada manualmente.
