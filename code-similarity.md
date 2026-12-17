# Encontrar código parecido no projeto

## O problema

Um agente que implementa uma tarefa de cada vez tende a escrever código novo em vez de reaproveitar o que já existe. Com o tempo, o projeto acumula funções quase iguais, classes que só diferem num detalhe e várias versões da mesma ideia espalhadas por módulos diferentes. Cada cópia evolui sozinha: uma correção feita numa não chega às outras.

As ferramentas que temos hoje não enxergam isso. O Ruff, as regras do ast-grep e o scb-check olham padrões dentro de uma função ou blocos com estrutura idêntica. Basta uma linha a mais, um comando em outra ordem ou uma classe organizada de outro jeito para o parentesco sumir.

O que falta é uma medida de **quão parecidos** são dois pedaços de código, que funcione mesmo quando eles não são iguais e que não dependa de como as variáveis foram chamadas.

## A ideia

Comparar a **forma** do código, não o texto. Todo código pode ser lido como uma árvore, a AST: uma função tem parâmetros e um corpo, o corpo tem comandos, um `if` tem uma condição e dois ramos, e assim por diante. Duas funções parecidas têm árvores parecidas, mesmo com nomes diferentes.

A solução tem duas etapas, cada uma fazendo o que faz bem:

1. **Achar candidatos depressa.** Cada função vira um vetor de números que resume sua forma. Vetores próximos indicam funções parecidas. Isso roda no repositório inteiro em segundos.
2. **Medir de verdade só os candidatos.** Para cada par suspeito, calcula-se a distância exata entre as duas árvores, com a APTED. Ela diz quanto as duas funções diferem e **onde**.

## Passo 1: ler o código como árvore

Um parser (tree-sitter, que já lê Python e TypeScript) transforma cada arquivo em árvore. Dela saem as unidades que interessam: funções, métodos e classes. Docstrings e comentários são descartados, porque não mudam o que o código faz.

## Passo 2: decidir o que os nomes valem

Este é o ponto central. Nem todo nome tem o mesmo peso:

- **Nomes locais** (variáveis, parâmetros, a variável do laço) são escolha de quem escreveu. Trocar `item` por `row` não muda nada. Esses nomes são substituídos por marcadores na ordem em que aparecem: o primeiro vira `v0`, o segundo `v1`, sempre do mesmo jeito. Assim, `for item in items: total += item.price` e `for row in rows: acc += row.price` ficam idênticos.
- **Nomes externos** (funções e métodos chamados, atributos, tipos) carregam o significado. `repository.save(order)` e `cache.delete(order)` têm a mesma forma, mas fazem coisas diferentes. Esses nomes ficam.
- **Valores literais** viram só o tipo: todo texto vira "texto", todo número vira "número".

Um botão, que vou chamar de **λ**, controla quanto os nomes locais ainda contam: com λ = 0 eles não importam, com λ = 1 importam como a estrutura. O valor certo sai da calibração descrita mais abaixo.

## Passo 3: achar os candidatos

Cada função vira um vetor pelo método de **Weisfeiler–Lehman**. A ideia é simples: cada nó da árvore recebe um rótulo (o tipo do nó e, para os nomes externos, o nome). Esses rótulos são reescritos algumas vezes, combinando cada nó com os filhos. O vetor é a contagem desses rótulos. Duas funções com muitos pedaços de árvore em comum têm vetores parecidos.

Com os vetores prontos, uma busca por vizinhos próximos devolve, para cada função, as mais parecidas no projeto. Um filtro barato ajuda: funções de tamanhos muito diferentes não podem estar próximas, então nem entram na comparação.

Opcionalmente, uma segunda busca usa um modelo de embedding de código treinado (por exemplo, o UniXcoder, que roda localmente). Ele acha o que a forma não acha: **a mesma responsabilidade escrita de jeitos diferentes**. O preço é que esses modelos se apoiam bastante nos nomes, por isso entram como segunda rede e não como a principal.

## Passo 4: medir e explicar

Para cada par candidato, a APTED calcula a **distância de edição em árvore**: o menor número de operações (inserir um nó, apagar um nó, trocar um rótulo) que transforma uma árvore na outra. A distância é dividida pelo tamanho das duas árvores e fica entre 0 (iguais) e 1 (nada em comum).

O mais útil é o que vem junto: a lista das operações. Ela vira uma explicação legível, por exemplo: "estas duas funções são iguais, exceto pela validação do campo `status` na linha 14 e pelo `return` final". É isso que permite a uma pessoa, ou a um revisor, decidir em segundos se o par deve virar uma função só.

### Classes

Classes pedem um cuidado a mais, porque a ordem dos métodos dentro delas é arbitrária. Em vez de comparar a classe inteira como uma árvore, comparam-se os métodos dois a dois e procura-se o melhor pareamento entre os métodos das duas classes. A distância da classe é a soma dos pares, mais o que sobrou sem par. Assim, duas classes que só diferem num método aparecem como muito próximas, e o relatório mostra qual método é o diferente.

## O que sai no final

Uma lista ordenada dos pares mais parecidos, cada um com:

- onde estão as duas funções ou classes;
- a distância, de 0 a 1;
- as diferenças entre elas, em poucas linhas.

## Onde isso entra no fluxo

- **Antes de escrever código novo:** o `/implement-plan` procura funções parecidas com o que vai criar. Se já existe algo que serve, reaproveita ou estende.
- **Depois de escrever:** os pares que envolvem código novo aparecem no relatório da implementação.
- **No `/validate-code`:** os pares acima de um limite viram candidatos a achado, avaliados pelo critério que já usamos na skill `simplify`. Se as duas partes precisam evoluir juntas, devem virar uma só. Se seguem regras independentes, ficam separadas, com o motivo registrado.
- **De tempos em tempos:** uma passada no projeto inteiro alimenta o `/improve-codebase-architecture` com os grupos de código parecido, para virar uma proposta de consolidação.

## Calibração

O λ e o limite de distância não devem ser escolhidos no chute. O jeito certo é rodar a ferramenta nos seus projetos e olhar os primeiros pares que ela aponta. Você marca quais deviam ter sido unificados e quais não, e os dois valores são ajustados até a lista bater com o seu julgamento. Bastam algumas dezenas de pares.

## O que a solução não faz

- **Não decide se deve unificar.** Ela mostra o que é parecido e em que difere. Duas funções quase iguais podem seguir regras de negócio diferentes e devem continuar separadas. A decisão continua sendo de quem revisa.
- **Não pega toda semelhança de significado.** Mesmo com o embedding treinado, duas soluções muito diferentes para o mesmo problema podem passar.
- **Não substitui ler o código.** Ela aponta onde olhar primeiro.

## Próximo passo

Um protótipo pequeno, em Python: tree-sitter para ler o código, normalização dos nomes, vetores de Weisfeiler–Lehman com busca de vizinhos e APTED nos candidatos, com λ e limite ajustáveis. Rodado só para medir no synthetic_dsl e no web-search, sem mexer nos projetos, ele mostra se os pares apontados são os casos que importam antes de qualquer integração com o opencode.
