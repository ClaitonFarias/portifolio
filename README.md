# Portfólio

Site de portfólio de desenvolvimento (tema escuro) feito com Astro e publicado no GitHub Pages.
Os números exibidos são totais apurados dos projetos entregues.

## Site

```bash
cd site
npm install
npm run dev     # desenvolvimento
npm run build   # build estático em site/dist
npm test
```

O deploy roda pelo workflow em `.github/workflows/deploy.yml` a cada push na `main`.

## Apuração local

`tools/apurar.py` varre pastas de projetos e mantém um ledger incremental em `dados/apuracao.json`.
O ledger e os arquivos `*.local.*` ficam **somente na máquina local**, fora do git.

```bash
python tools/apurar.py lote <pasta> --fonte <fonte>   # carga histórica de uma fonte
python tools/apurar.py add <pasta> --cliente <nome>   # inclui ou atualiza uma demanda
python tools/apurar.py gerar                          # ledger -> site/src/data/stats.json e stack.json
python tools/apurar.py fila                           # lista a fila de demandas com trabalho recente
python tools/apurar.py fila --remover <pasta>         # descarta uma entrada da fila
python tools/apurar.py publicar --simular [pasta ...] # delta por demanda e totais antes/depois (sem gravar)
python tools/apurar.py publicar --confirmar [pasta ...] # grava, gera, commit e push dos JSONs do site
python -m unittest discover -s tools                  # testes
```

### Fila e publicação

Um hook do Claude Code (ver `dados/README.md`) enfileira em `dados/fila-registro.local.json` as pastas de
demanda em que houve trabalho. `publicar --simular` aplica as regras de apuração numa cópia do ledger e mostra
o delta, avisos de autoria (git) e de duplicata. `publicar --confirmar` grava no ledger, regera `stats.json` e
`stack.json`, copia o ledger e os `*.local.json` para `../portifolio-dados-backup/`, e só então faz commit
(somente esses dois arquivos, mensagem genérica) e push. Aborta se houver outro arquivo modificado ou em
stage, ou se o diff contiver nomes dos arquivos locais.

`site/src/data/stats.json` e `stack.json` são agregados gerados pelo comando `gerar`; não editar à mão.
