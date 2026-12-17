# Contrato de dados do site

Os componentes importam estes JSON diretamente e toleram campo ausente (viram 0 / lista vazia).
Só agregados: nenhum nome de cliente ou demanda.

## stats.json (gerado por `apurar.py gerar`)
```json
{
  "clientes": 0,
  "demandas": 0,
  "classesJava": 0,
  "arquivosHtml": 0,
  "arquivosJs": 0,
  "relatorios": 0,
  "dashboards": 0,
  "procedures": 0,
  "funcoes": 0,
  "triggers": 0,
  "views": 0
}
```
Só quantidades de objetos, nenhuma linha de código.
- `arquivosHtml` = nº de `.html` + `.jsp`; `arquivosJs` = nº de `.js` (sem `.min.js`).
- `relatorios` = nº de `.jrxml`.
- `dashboards` = nº de arquivos `.xml`, `.html`, `.htm` e `.jsp` dentro de pasta chamada Dash, Dashboard ou Dashboards (qualquer profundidade, sem caixa/acento), com dedup por hash. Os `.html`/`.jsp` também contam em `arquivosHtml`.
- `procedures`, `funcoes`, `triggers`, `views`: criados em `.sql` (Oracle e SQL Server), contados por nome distinto dentro da demanda. Views materializadas contam como view; packages ficam fora.
- Removidos: `linhas`, `linhasCodigo`. Não há campo `placeholder`.

## stack.json (gerado por `apurar.py gerar`)
```json
{ "tecnologias": [ { "tecnologia": "Nome", "demandas": 0 } ] }
```
Nº de demandas que usam a tecnologia. O site ordena do maior para o menor.

## timeline.json (manual)
```json
{ "itens": [ { "periodo": "2020 – 2022", "titulo": "…", "descricao": "…" } ] }
```

## Projetos em destaque (removido)
A seção foi retirada por não ter conteúdo definido. Para reativar: criar `src/data/projetos.json`
(`{ "itens": [ { "titulo": "…", "descricao": "…", "tags": ["…"] } ] }`), um componente `Projetos.astro`
(modelo: `Timeline.astro`, lendo com `lerLista`), incluí-lo em `pages/index.astro` e adicionar
`['projetos', 'Projetos']` em `components/Nav.astro`.

## links.json (ponto de extensão)
Lista vazia = nenhuma seção de links. Para adicionar: `[ { "rotulo": "GitHub", "url": "https://…" } ]`
(o rodapé passa a mostrá-los).
