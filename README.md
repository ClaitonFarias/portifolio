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
python -m unittest discover -s tools                  # testes
```

`site/src/data/stats.json` e `stack.json` são agregados gerados pelo comando `gerar`; não editar à mão.
