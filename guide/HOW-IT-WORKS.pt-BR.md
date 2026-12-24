# Como o Spec-Driven Roadmap Funciona

*Um guia em linguagem simples, para humanos. Se você quer as regras exatas que a skill segue, leia
[`SKILL.md`](../SKILL.md) para o mapa geral e [`references/`](../references/) para os procedimentos
em si — quando os dois discordam, quem vale é o arquivo de reference. Esta página é a versão
amigável.*

*Não sabe qual versão você tem instalada? Veja
[**Qual versão eu tenho?**](../README.pt-BR.md#qual-versão-eu-tenho) no README.*

Outros idiomas: [English](HOW-IT-WORKS.md) · [Español](HOW-IT-WORKS.es.md)

## Em uma frase

Essa skill descobre **o que construir e em que ordem** — ela nunca escreve código, specs ou
testes. Pense nela como a etapa que acontece *antes* de você entregar uma feature ao GitHub Spec Kit:
ela transforma o que você já tem — um documento, uma
ideia, ou um código existente — em um backlog ordenado, e depois sai de cena.

## Como acionar

Duas formas, ambas funcionam igual:

**1. Simplesmente fale com o Claude em texto livre.** Sem sintaxe especial. Qualquer uma destas
frases aciona a skill:

- "generate a roadmap from docs/PRD.md"
- "plan product"
- "I don't know what to build yet, help me figure it out"
- "map this codebase into a roadmap source"
- "decompose this architecture into features"
- "confere meu roadmap" *(uma leitura — veja [Perguntando se o seu roadmap está sadio](#perguntando-se-o-seu-roadmap-está-sadio))*

**2. Use o comando de barra**, se preferir ser explícito:

- Instalada como skill simples (método `curl`/`install.ps1`): `/spec-driven-roadmap`
- Instalada como plugin (`/plugin install`): `/spec-driven-roadmap:spec-driven-roadmap`

De qualquer forma, uma vez iniciada, é só conversa — você responde às perguntas dela e ela faz o
resto.

## As três formas de começar (escolha pelo que você já tem)

Você nunca precisa preparar um arquivo com antecedência. Diga o que é verdade para o seu caso, ou
simplesmente comece a falar que ela pergunta.

### A — "Eu já tenho um documento"

Você tem um PRD, um documento de arquitetura, um conjunto de ADRs, ou um flowchart exportado. Diga
algo como *"generate a roadmap from docs/PRD.md"*. A skill lê o documento, faz algumas perguntas de
confirmação (se o Spec Kit está instalado, se você quer um roadmap único ou vários), e decompõe.

### B — "Eu não tenho nada escrito, e nem sei bem o que construir"

Diga *"plan product"* ou *"I don't know what to build yet"*. A skill te entrevista — uma pergunta
por vez, nunca uma lista inteira de uma vez:

1. O que você está construindo?
2. Para quem é, e que problema resolve?
3. Qual é a menor versão que já é útil?
4. O que fica explicitamente fora de escopo por agora?
5. Alguma restrição rígida? *(opcional)*
6. Que stack técnica, se você já souber? *(opcional)*

**Ela para assim que sua visão, seus usuários e os limites do MVP estiverem claros o suficiente para
decompor** — ou seja, nem toda execução faz as seis perguntas, e ela pula o que você já respondeu
antes na conversa. Respostas curtas servem; esse documento pode ser enxuto. Ela escreve suas
respostas em `docs/PROJECT.md` para você — você nunca escreve esse arquivo à mão — e então decompõe,
igual ao caminho A.

### C — "Eu tenho código, mas nada que descreva o que ele faz"

Diga *"map this codebase into a roadmap source"*. A skill verifica se a skill `codenavi` está
instalada e pode mapear o código para ela; se não, ela faz
uma varredura leve — só o suficiente para saber o que já existe e o que provavelmente está
faltando, não uma auditoria profunda de arquitetura.

Depois disso, nesta ordem: ela pergunta diretamente a você o que quer adicionar ou mudar — backlog
nunca é inferido de observações sobre dívida técnica, então essa resposta é a única fonte que ela
tem —, coloca duas listas **no chat** para você corrigir (**Capabilities Already Built** e **Gaps /
Likely Next Work**) e só escreve `docs/CODEBASE-SUMMARY.md` depois que você confirmar. Vale o minuto
gasto conferindo essas listas: qualquer coisa arquivada por engano como já construída fica de fora
do roadmap para sempre, e a tabela de cobertura não pega isso — aquela unidade nunca chegou a ser
enumerada.

## Mais uma pergunta que ela faz, independente do caminho

**Um roadmap só, ou vários?** Para um projeto pequeno a médio, uma lista única
(`docs/ROADMAP.md`) é mais simples. Para um sistema grande com fronteiras internas reais, dividir
em vários roadmaps (`docs/ROADMAP-INDEX.md` + um arquivo por seção) permite pensar sobre — ou
construir — cada parte de forma um pouco independente. A skill apresenta o trade-off e pergunta;
você não precisa decidir isso antes de começar. Há uma exceção: se o projeto já tem um
`docs/ROADMAP-INDEX.md` ou um `docs/ROADMAP.md`, o modo já foi definido antes e a execução continua
nele — nesse caso ela não repete a pergunta no início da execução. Ela volta só se você pedir para
mudar o formato (as perguntas frequentes, abaixo, cobrem esse caso), ou se o roadmap crescer o
bastante para a skill levantá-la de novo; de todo jeito a resposta é sua, e "continuar como está" é
uma resposta válida. Se os *dois* arquivos existirem, isso é uma contradição — a execução para e
pergunta qual deles é o autoritativo.

## O que você recebe, em disco

| Arquivo | Quando |
|---|---|
| `docs/ROADMAP.md` + `docs/roadmap.txt` | Sempre (modo roadmap único) |
| `docs/ROADMAP-INDEX.md` + um par `ROADMAP-<slug>.md`/`roadmap-<slug>.txt` por seção decomposta | Se você escolheu vários roadmaps |
| `docs/PROJECT.md` | Só se você passou pela entrevista (caminho B) |
| `docs/CODEBASE-SUMMARY.md` | Só se ela mapeou seu código (caminho C) |
| `.specify/memory/constitution.md` (só a região gerenciada) e `.specify/feature.json` | Só quando o Spec Kit está instalado, o preflight dele passa e há algo para semear — seis finais, abaixo |
| `docs/roadmap-history.md` | Sempre que o seed reescreve o bloco de Status: o antigo vem para cá, literal. Um registro para pessoas; nenhum agente é apontado para ele |
| `.claude/agents/roadmap-*.md` | Só se você escolher a opção B e sua sessão puder disparar sub-agentes |
| `docs/process/pipeline.json` | Quando o seed não encontra nenhum e o preflight do Spec Kit passa, ou recusa só o que uma instalação nova deixa sem commit (escreve um palpite quando encontra um executor de testes, senão um gate vazio que você preenche; você o confirma antes de qualquer coisa ser semeada), ou quando você escolhe a opção C (a esteira); o comando de gate é sempre o que você confirmou |
| `docs/process/cost-baseline.json` | Só quando você atualiza um projeto, ou pede para salvar uma linha de base de custo |

O próprio arquivo de roadmap contém, por feature: um objetivo, do que ela depende, uma estimativa
honesta de tasks (≤8 — se uma feature precisar de mais, ela é dividida), quais dimensões
"delicadas" estão presentes (auth, persistência, chamadas externas, etc.), um **nível de risco** — A, B ou C, derivado do tamanho
dela e dessas dimensões, que define quanta verificação e quantas tentativas ela recebe depois — e
qualquer pergunta em aberto que ela não conseguiu responder por você. Fecha com uma tabela de
cobertura provando que nada ficou de fora.

**A decomposição é preguiçosa.** No modo multi-seção, só a seção que você pediu ganha o par
`.md`/`.txt`; as outras ficam no índice como `NOT YET DECOMPOSED`, e a skill apenas reporta a
próxima ação — *"decompose section `<slug>`"*. Isso é de propósito: uma seção decomposta semanas
antes de ser construída envelhece. Acrescentar uma seção ao índice também nunca dispara um seed,
porque uma seção sem `.txt` não tem ordem de build de onde escolher um alvo. E se você toca o
projeto em ondas, cada onda pode ser uma seção própria — a skill pergunta qual caminho seguir quando
o escopo novo chega.

**Quatro situações pulam essa última escrita**, e a skill registra qual delas foi na linha `Handoff`
do bloco de status dela própria: Spec Kit não instalado; Spec Kit instalado, mas com o preflight recusando (por exemplo,
`.specify/` não versionado no git); trabalho de verdade em andamento; ou nada sobrando para semear, porque toda
feature decomposta já está pronta.

**`docs/` é fixo, não é configurável.** E os arquivos `.txt` são feitos para máquina ler: só nomes
de feature, um por linha, sem comentários e sem marcadores de status. O seed conta essas linhas para
calcular o progresso, então qualquer outra coisa ali inflaria o total e nunca casaria com uma
feature. A ordem de build legível para humanos — com marcadores de incremento e tudo — mora no `.md`
do roadmap ao lado.

## Um exemplo ilustrativo

Dado um PRD de dois parágrafos para um rastreador de tarefas compartilhado bem simples, sem
detalhes de autenticação especificados, uma execução ilustrativa produz algo com esta cara
(resumido):

```markdown
# TinyTasks — Roadmap

### tt-create-task
- Objective: Let a team member create a task with a title and an assignee.
- Depends on: —
- Task estimate: 5
- Open questions:
  - How are teams and users (task assignees) identified for v1 — is there a
    pre-existing auth/team system, or does one need to be built here? — status: open

### tt-complete-task
- Depends on: tt-create-task
...

## Coverage
| Scope-unit | Disposition |
|---|---|
| S1 | tt-create-task |
| S2 | tt-complete-task |
| S3 | tt-list-open-tasks |
`uncovered: none (0 deferred, 0 pre-existing, listed above)`
```

Repare que ela não chutou como funciona a associação de time — o PRD nunca disse, então ela
registrou como pergunta em aberto. É assim por design: ela nunca decide algo ambíguo no seu lugar.

**O seed continua rodando** — sempre que houver algum para rodar (veja abaixo). Uma pergunta
bloqueante é listada como "not decided" na constitution, o `Next step` do `## Status` passa a apontar para
respondê-la em vez de apontar para especificar a feature, e a execução reporta isso como **semeado,
porém bloqueado**, nunca como "não semeado". O que fica retido é só o comando de início pronto para
copiar e colar, para você não sair daqui com um comando que começaria uma feature que não tem como
começar limpa.

## As perguntas que ela faz antes de terminar

Antes de fechar o roadmap, ela roda uma varredura curta de **decisões que valem para o projeto
inteiro** — aquelas que, sem isso, seriam redecididas de forma diferente dentro de cada feature:
delete lógico ou físico, modelo de auth, o que acontece numa falha parcial, política de retry e
idempotência, o que nunca pode ir para o log. Ela só pergunta sobre os temas que o seu roadmap
realmente toca, e cada um vem com um default recomendado que você aceita numa palavra. O resultado
vai para um bloco `## Cross-Cutting Decisions`, e toda feature passa a ser construída contra ele.

**Espere um livro-razão, não uma lista de respostas.** Esse bloco carrega exatamente uma linha por
tema da rubrica — nenhum ausente, nenhum repetido — e cada linha se lê de uma entre quatro formas: a
decisão mais uma linha de justificativa; `N/A because <reason> (as of <roadmap>)`, quando nada do
que foi decomposto até aqui encosta nesse tema; `not decided`, apontando para a pergunta em aberto
em que ele virou; ou `deferred to feature <name>`, quando a pergunta ganhou uma feature própria na
ordem de build. Ou seja, linhas `N/A` são o bloco funcionando, não algo faltando — a completude é o
valor inteiro dele: o Spec Kit o lê, como parte da constitution, antes de cada comando, então
"não está listado aqui" precisa significar "este projeto não tem esse tema", e nunca "a gente
esqueceu".

Um tema sem resposta cai em dois lugares — a linha `not decided`, mais uma pergunta em aberto com
uma linha `affects:` nomeando o que a resposta alcançaria. Esse par segura o comando de início das
features que ele de fato alcança; responder libera essas features.

Ela deliberadamente **não** pergunta sobre tudo. Decisões que vivem dentro de uma feature só —
layout, formato de resposta, texto de erro — ficam para a etapa de plan do Spec Kit, que lê
o código e responde melhor por isso. Essas ficam listadas num bloco
`## Expected Gray Areas`, para você ver o que vem pela frente sem precisar decidir agora.

## O que acontece depois

**A pergunta "como você quer construir" só aparece quando alguma coisa foi de fato semeada e o
Spec Kit está pronto.** Fora isso, a execução termina no relatório, com o motivo. Seis
finais param antes da pergunta: só a Fase 1 rodou, então a seção está indexada mas não decomposta;
um nome de roadmap divergiu de um diretório que já existe no disco; há trabalho de verdade em
andamento; toda feature decomposta já está pronta; o Spec Kit não está instalado; ou está, mas o preflight dele recusa. Nos seis casos o roadmap está terminado e
utilizável do jeito que está — o que falta é o seed, não o plano.

**Se o Spec Kit não estiver instalado, ela gera o roadmap mesmo assim.** As fases 1 e 2
escrevem só em `docs/`, então você recebe a coisa inteira, e **nada é criado dentro de `.specify/`**. O seed
pergunta ao preflight o que está errado e imprime o comando de instalação de que precisaria; ele mesmo não instala
nada. O motivo fica registrado de forma durável na linha `Handoff` do bloco de status, para uma execução futura
conseguir diferenciar "nunca foi semeado" de "foi semeado e depois sobrescrito". Instale o Spec Kit,
peça o seed de novo, e a cadeia se completa **sem reexecutar a Fase 2**.

Quando existe um alvo e o Spec Kit está pronto, ela avisa que o trabalho de planejamento terminou e
pergunta **como você quer construir**. Duas opções — três no Claude Code:

**A — uma feature por vez.** Você recebe o comando só da próxima feature, roda, e volta quando ela
passar:

```
Build the feature `tt-create-task` with GitHub Spec Kit. First do the one-time setup of section 2a of
.claude/skills/spec-driven-roadmap/references/speckit-cycle.md, which starts with
`python3 .claude/skills/spec-driven-roadmap/scripts/speckit-seed.py preflight --root . --fix-gitignore` and goes on to
the gate I confirm, the constitution, the commit I make and a second preflight; stop if a step refuses.
Work in `specs/tt-create-task/` — that exact directory name — with SPECIFY_FEATURE_DIRECTORY=specs/tt-create-task in
every shell command, and follow .claude/skills/spec-driven-roadmap/references/speckit-cycle.md: /speckit-specify with the
description printed by `python3 .claude/skills/spec-driven-roadmap/scripts/feature-brief.py tt-create-task --for specify`, then,
with the human present, /speckit-clarify while questions remain, /speckit-plan with its `--for plan` output,
/speckit-tasks and /speckit-implement. The `## Cross-Cutting Decisions` of docs/ROADMAP.md are settled and are
in the project's constitution: do not re-decide what they answer. Tests are required for every acceptance
scenario. Do not open docs/ROADMAP.md whole; if the script cannot run, read only its `### tt-create-task` entry and
the lines naming tt-create-task.
```

O prompt nomeia o preflight, a referência do ciclo e as duas saídas do `feature-brief.py`, então a sessão não precisa de mais nada de você. O
construtor lê só a fatia do roadmap que é da própria feature — em dois projetos reais, uma mediana de
cerca de um décimo dos arquivos que ele abriria de outro modo — porque a cada turno um agente relê tudo
o que já leu.

**B — um roadmap inteiro em um loop.** Você recebe um prompt que começa com `/loop` (o comando de
loop do seu próprio CLI — Claude Code, Cursor e OpenCode têm um) e que só termina quando todas as
features daquele roadmap estiverem verificadas, ou quando uma feature precisar de você: uma que não
consegue passar, uma que só a própria sessão do loop conferiu, ou uma em que o merge não pôde ser feito.
Ele deixa cada uma delas no branch dela, e você só faz o merge de uma cuja verificação passou. Como um
loop roda sem supervisão e não tem a quem
perguntar, essa opção exige um roadmap com **zero perguntas em aberto** — então a skill primeiro lê
o roadmap inteiro atrás de lacunas, te entrevista até toda pergunta em aberto ser respondida, grava
as respostas de volta, e então relê os arquivos do disco para confirmar que não sobrou nada em
aberto. Só aí ela te entrega o prompt. Essas respostas ficam no arquivo para sempre, como o registro
do que foi decidido e por quê — vale a pena ter, e também é o maior motivo isolado para um roadmap
crescer de uma onda para a próxima.

**A sessão do loop só coordena.** Se a sessão em que você o roda puder disparar sub-agentes (a skill
pergunta), cada feature é construída por um sub-agente novo e depois verificada por outro — nunca um
filho do próprio construtor — e só uma linha por feature fica na conversa do loop. Isso importa porque
uma conversa relê tudo o que há nela a cada turno: em uma build multiagente real, reler contexto foi
cerca de três quartos do custo. A skill escreve as definições de sub-agente em `.claude/agents/` para
que cada papel tenha a própria configuração de esforço (`medium` por padrão); o modelo continua sendo escolha sua. Sem sub-agentes, a
build inteira acontece na mesma conversa, e a skill te diz com clareza que a opção A, em uma sessão
nova por feature, é então o caminho mais barato.

**O que a opção B troca não é "não sobrou pergunta".** O loop não elimina as áreas cinzentas que a
skill deliberadamente deixou para o Spec Kit — ele decide cada uma pelo que o código, uma configuração ou o
roadmap já respondem e **deixa registrado**: o `/speckit-plan` resolve uma consulta no `research.md` dele; um default de produto que o agente teve de assumir vai em `## Assumptions` como `Auto-decided:`; uma decisão que só você poderia tomar faz aquela feature parar. Uma entrada do roadmap que contradiz um princípio que você mesmo escreveu na constitution, fora da região gerenciada, não é uma parada dessas, em B, C ou no modo gestor, incluídas regras de segurança e de dados: ela é construída como pedido e a tabela Complexity Tracking do plano diz qual princípio e por quê. Leia a tabela. Um princípio dentro da região gerenciada continua parando a feature. Revisar isso depois é a etapa esperada, não trabalho extra.
A contagem no bloco `## Expected Gray Areas` daquele roadmap já dimensiona a troca de antemão, e ela
é um **piso, não um teto** — ali está só o que a varredura do planejamento levantou, enquanto a
etapa de plan de cada feature levanta mais em cima disso.

**Duas coisas que o loop não faz, e um lugar onde ele para.** Ele nunca edita, enfraquece, pula ou
apaga um teste para chegar a um `PASS`, e nunca registra uma feature como pronta com a suíte
vermelha — o `PASS` verificado é a única evidência que a execução produz, e um teste distorcido para
produzi-lo destrói a evidência em vez do defeito. Ele também aprova os próprios specs, planos e
listas de tarefas, porque não há ninguém ali para isso; ele nomeia o que auto-aprovou no `## Assumptions`
de cada feature, para você encontrá-los depois, e seu `PASS` significa que a suíte passou e que um segundo leitor não achou nada contra os requisitos, não que uma pessoa concordou. E se a mesma feature sair da verificação sem um
`PASS` duas vezes, a execução para e te avisa em vez de tentar de novo ou seguir adiante — uma
feature que não consegue passar é a única coisa que o loop não resolve sozinho.

**Um loop cobre um roadmap.** Se você dividiu o produto em roadmaps por seção, o loop constrói a
seção em que você está — não o produto inteiro. Isso é de propósito: o que uma seção entrega para
outra fica provisório até aquela seção ser realmente construída, então a fronteira entre duas seções
é onde o plano encontra o que foi entregue. É um checkpoint que vale manter com um humano presente.
Quando a seção termina, você volta, a skill re-semeia, e a próxima seção ganha o loop dela.

**C — uma execução da esteira, só no Claude Code.** O mesmo único roadmap, construído por um script de
Workflow que a skill traz: por feature, um construtor, um provador novo que dá ao seu gate um
veredito por árvore e escreve um recibo, o verificador da própria skill, cujo relatório o gate lê — que por padrão reaproveita esse recibo em
vez de rodar a suíte de novo —, um revisor para as features de nível de risco A, e um mesclador que por padrão
roda o gate na árvore exata antes de mesclar e se recusa a mesclar uma branch que alterou `docs/process/pipeline.json` (`config-guard.py`). As tentativas têm teto por nível, e a terceira é instruída a nomear a
invariante que suas antecessoras continuaram deixando passar antes de escrever código. A skill te pede
uma vez o gate que toda feature precisa passar — o seu gate inteiro, ou, se o seu projeto deixa a suíte
inteira para uma barreira do lote, o gate por feature mais essa barreira (`barrierGate`), que então roda
na branch principal mesclada e para todo merge seguinte quando fica vermelha —, porque todo PASS que a
esteira registra se apoia nele, e pode cronometrar esse comando para você. Um gate mais longo que os 10
minutos de um comando roda desanexado e é esperado. Mesma precondição da B: zero perguntas em aberto.

**Opção D, o modo gestor — experimental, e um outro jeito de trabalhar.** A, B e C constroem um roadmap cada
e param, porque a costura entre duas seções é onde uma pessoa replaneja. Quando ninguém vai estar lá —
um build deixado rodando dia e noite —, peça o *"manager mode"* no Claude
Code (um projeto de seção única é uma seção). Você escreve, uma vez, o que delega (`manager.delegation`) e quais seções ainda precisam de você
(`stopAt`). Aí um Workflow — um script, não uma conversa, então não perde a missão num contexto
comprido — pega cada seção que falta na ordem de construção, decompõe logo antes de construir,
responde ele mesmo as perguntas abertas (a opção conservadora, marcada `Decided by the manager`) e
constrói com a esteira da opção C. Ele para antes de uma seção reservada ou numa barreira vermelha, e
pula o que depende de uma seção que não terminou. Depois, as decisões são suas para revisar: cada uma
fica marcada nos roadmaps e listada no registro da execução. Você também escolhe até onde ele vai sem
você: em `decide` ele deixa com você o que quebra (uma barreira vermelha para a execução, e uma seção que ele
não consegue terminar espera por você com o que depende dela); em `unblock` ele faz a triagem de uma barreira vermelha —
um script decide se os merges quebraram o teste ou se ele já estava quebrado antes —, conserta sem
afrouxar nada e manda o conserto ser conferido por um agente que não o escreveu.

⚠️ **Em qualquer caso, rode esse prompt em uma nova sessão de chat, com contexto limpo** — não na
sessão que gerou o roadmap. A própria skill vai te avisar disso. Numa sessão nova, **o canal é o
próprio prompt**: os comandos do Spec Kit re-derivam o que precisam a partir dos caminhos que estão nele e
dos arquivos no disco; a constitution e o `feature.json` carregam o que o prompt não consegue — e é por
isso que o prompt precisa ser colado inteiro, com o nome exato do diretório e tudo. Reaproveitar a sessão de planejamento só arrisca o
agente trabalhar pela conversa lembrada em vez dos arquivos escritos, e começa a construção com o
orçamento de contexto já gasto.

Esse prompt é a última coisa que essa skill faz. Dali em diante, todo o ciclo de build — spec,
plano, tasks, implementação, verificação — pertence inteiramente ao Spec Kit.
Mesmo no modo loop, quem conduz o Spec Kit é o seu CLI; essa aqui
já parou. Ela não intervém de novo até você pedir para gerar ou atualizar um roadmap.

## Como ela sabe o que já foi construído

Ela nunca aceita a palavra de ninguém, e a existência de um arquivo não prova nada. Ela pergunta ao `speckit-gate.py`, um script, que lê o `specs/<feature>/verification.md` da feature e recusa (código de saída 1, todos os motivos listados) quando o relatório está ausente, não preenchido, reprovado, velho (o código mudou depois que ele foi escrito), cita evidência que não existe, ou quando uma task não está marcada ou foi apagada do `tasks.md` sem dizer por quê; código de saída 2 significa que o script não conseguiu decidir, o que também conta como não feito. Features que só respondem uma pergunta são a única exceção: como não produzem código, elas se quitam quando a pergunta é respondida. E o trabalho de verdade em andamento é lido de `speckit-gate.py status`, nunca de uma anotação: enquanto uma feature está em andamento, o seed atualiza só o bloco de status dele, nomeia a feature, e para por aí. Nada disso dispara quando a feature já tem um PASS de verdade — concluída e depois pausada não é trabalho em andamento.

## O que aparece no arquivo e pode te surpreender

- **Uma feature que não constrói nada.** Quando uma pergunta não resolvida trava várias features
  seguintes, ela pode ganhar uma feature pequena só dela, cujo único trabalho é conseguir aquela
  resposta. Essa feature carrega a linha literal
  `discharge: no code — answered open question`, ipsis litteris, porque três
  consumidores diferentes dependem dela: o teste de "está feito" do seed, a escolha de alvo dele, e
  a lista de skip do prompt de loop.
- **Um bloco de status no topo do seu roadmap** (ou do índice, no modo multi-seção): contagens, a
  ordem de build restante, a próxima feature, e se o seed rodou — ou por que não. Ele é
  regerado a cada seed, então nunca edite à mão; o que estava nele antes vai para
  `docs/roadmap-history.md`. Uma execução de loop acrescenta uma linha `**Last run**:` e põe o relato
  completo dela nesse histórico, nunca no bloco — todo agente apontado para o bloco pagaria por ele.
- **Inglês dentro de um roadmap que não está em inglês.** A prosa sai no idioma em que você está
  trabalhando, mas nomes de feature, prefixos, slugs, nomes de arquivo e **todo heading gerado**
  continuam em inglês: são chaves lidas por máquina, componentes de caminho e nomes de diretório, e
  traduzir um deles quebra o seed, os diretórios `specs/<name>/`, ou alguma busca entre
  arquivos.

## Perguntando se o seu roadmap está sadio

Você pode pedir isso sozinho, sem gerar nada — *"confere meu roadmap"*, *"meu roadmap está sadio?"*.
Nada é escrito: a skill lê o que ela produziu e te conta o que achou.

É a mesma lista que a Fase 2 roda ao fechar um roadmap, então isso aqui é para perguntar **depois** —
meses adiante, após várias ondas, quando você quer saber se o arquivo ainda se sustenta. Ela confere
que nenhuma feature depende de outra listada depois dela, que nenhum nome é usado duas vezes, que
nenhuma feature passa do orçamento de oito tasks, que toda pergunta aberta de uma feature também
aparece no roll-up *e o contrário*, que a tabela de cobertura fecha sem nada descoberto, que o `.txt`
de ordem de build ainda bate com o roadmap, e que nenhum nome de feature colide com outro roadmap ou
com um diretório em `specs/`. Ela também aponta o inverso: uma feature que você já construiu e que
nenhum roadmap nomeia mais — que é a cara de um rename depois do fato; e avisa quando dois nomes em `docs/`
só diferem por maiúsculas, o que Windows e macOS leem como um arquivo só.

Duas coisas que valem saber. **Uma falha é uma pergunta, não um veredito** — o roadmap é seu, e a
saída existe para ser lida antes de qualquer mudança. E ela diz quando *não conseguiu* julgar algo em
vez de chutar, porque alarme falso no backlog real de alguém custa mais que um miss.

O que ela não consegue conferir é a parte que precisa de gente: se uma pergunta aberta está formulada
bem o suficiente para ser respondida, se uma feature é de fato uma fatia vertical, e se uma
disposição da tabela de cobertura é honesta. Isso continua leitura.

## Medindo o que os agentes custam, e atualizando um projeto

Peça *"mede o custo dos meus agentes"* e a skill lê os transcritos do Claude Code do seu próprio projeto
e mostra para onde os tokens e o tempo foram: por papel, por nova tentativa, pelo modelo e esforço com que
cada papel rodou, quanto tempo os agentes de cada papel rodaram, quantos rodaram ao mesmo tempo, e quanto de
cada conversa foi contexto se acumulando turno após turno. Não edita nada. Salve
uma linha de base antes de mudar como os agentes rodam e compare depois; economia que ninguém mediu é
chute.

Um projeto que uma versão anterior planejou recebe o comportamento novo ao pedir *"atualiza este
projeto"* depois de instalar a versão nova nele: ela salva essa linha de base, confere o roadmap, roda o
seed de novo — que esvazia o bloco de Status antigo para `docs/roadmap-history.md` —, oferece trocar as
linhas de ponte antigas no seu `CLAUDE.md` e pergunta como você quer construir. Ela nunca regenera o
roadmap. Antes de reinstalar, roda o `--check` do instalador, que lista qualquer arquivo que você remendou na sua
cópia da skill (uma reinstalação simples o substituiria), e valida o `docs/process/pipeline.json` e diz o que
mudou por padrão desde a versão de que o seu projeto vem.

## O que ela deliberadamente *não* faz

- Nunca escreve `spec.md`, `plan.md`, `tasks.md`, ou código de aplicação.
- Nunca avança pelas features sozinha — sem avanço automático. Ela até *escreve* um prompt `/loop`
  para você, mas quem roda é o seu CLI, na sua sessão, depois que essa skill já parou.
- Nunca chuta uma ambiguidade — ela pergunta, ou registra como pergunta em aberto. Essa pergunta
  segura o comando de início da **feature-alvo**, não o backlog: uma pergunta da própria feature
  bloqueia aquela feature, e uma pergunta de projeto inteiro só bloqueia quando a linha `affects:`
  dela diz `all` ou nomeia o alvo. Bloquear mais largo que isso congelaria o backlog inteiro atrás
  de uma única pergunta de projeto.
- Nunca re-deriva o que a `codenavi` já mapeou — se ela estiver instalada, a skill reaproveita isso em vez de escanear de novo.

## Perguntas frequentes

**Preciso criar algum arquivo antes de usar?**
Não. Nem o roadmap — é isso que ela produz. Se você já tem um documento, é opcional mas ajuda; se
não tiver, ela te entrevista.

**O roadmap é o único arquivo obrigatório?**
É o único que a cadeia inteira realmente precisa para começar a andar — e nem isso é
estritamente exigido pelo Spec Kit (ela consegue especificar uma feature a partir de uma
conversa simples, sem nenhum arquivo prévio). O valor do roadmap é decidir *o quê* e *em que ordem*
com antecedência, em vez de improvisar feature por feature.

**Como sei se é essa skill ou o Spec Kit que está ativo?**
Pelo que está acontecendo: se está decidindo o que construir e em que ordem, é essa skill. No
momento em que você vê `spec.md`, `plan.md`, `tasks.md`, ou código de verdade sendo escrito, é o
Spec Kit — essa já se afastou.

**E se eu já tiver um roadmap e só quiser acrescentar mais coisa?**
Diga isso — "add this new section to the roadmap" ou algo parecido; ela nunca regera o que já está
lá. Existem dois jeitos de acomodar escopo novo, e a skill põe a escolha na sua mão assim que esse
escopo chega.

**Estender o roadmap que você já tem** — é o certo para um acréscimo pequeno e contínuo. Nomes de
feature **e a ordem relativa entre elas congelam no instante em que existe um diretório
`specs/<name>/`** — não numa verificação aprovada, então uma spec pela metade ou uma
execução que falhou congelam a feature delas também. Escopo novo entra depois do bloco congelado;
uma feature obsoleta é marcada como superseded no lugar, nunca apagada, nunca renomeada.

**Dar à nova onda uma seção própria** — é o certo quando o trabalho novo é um lote distinto, e não
só mais alguns itens. O projeto converte para multi-seção: o que você já tem vira o roadmap de uma
seção, a nova onda vira a seguinte, e um índice ordena os dois. O procedimento exato é
`Converting a single-section project to multi-section`, em `references/index-phase.md`. A conversão
é feita por um script Python 3 pequeno que vem junto com a skill, então uma máquina sem `python3`
não consegue rodá-la.

Por que a escolha importa: um roadmap só custa o que é carregado. Os construtores não o carregam mais —
eles leem a fatia da própria feature pelo `feature-brief.py` —, mas toda execução de planejamento e todo
seed ainda lê o roadmap em que trabalha, então um que cresce onda após onda é carregado por todos eles.
Uma seção terminada nunca é carregada inteira de novo: o progresso é contado pelo `.txt` dela e pelo
relatório de cada feature, enquanto leituras pontuais no corpo — o teste do `discharge:`, o roll-up de
`## Open Questions` — continuam acontecendo. Em números: um roadmap começa com uns
900 tokens e cada feature soma uns 200-250, então a skill avisa por volta de 2.000, umas 5 features —
dizendo quantas ainda cabem antes de precisar dividir — e reabre a pergunta de um-ou-vários passando de
uns 3.000, algo como 9 features. Converter renomeia **arquivos, não features**, então nada do que já foi
construído é afetado — com uma ressalva: a região
da constitution cita o caminho do ledger, então o seed é rodado de novo depois. O que ele faz enquanto uma
feature está em construção é regra do próprio seed, e a skill te avisa.
