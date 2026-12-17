# dados/

Esta pasta é local e fica fora do git (ver `.gitignore`), exceto este arquivo.

O ledger `apuracao.json` e os arquivos `*.local.*` (nomes, descartes, aliases, relatórios) são
criados automaticamente por `python tools/apurar.py` na primeira execução. Para regenerar do zero,
rode `lote` para cada fonte e depois `gerar` (ver o README da raiz).
