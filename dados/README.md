# dados/

Esta pasta é local e fica fora do git (ver `.gitignore`), exceto este arquivo.

O ledger `apuracao.json` e os arquivos `*.local.*` (nomes, descartes, aliases, relatórios) são
criados automaticamente por `python tools/apurar.py` na primeira execução. Para regenerar do zero,
rode `lote` para cada fonte e depois `gerar` (ver o README da raiz).

## Fila de publicação

`fila-registro.local.json` guarda as pastas de demanda em que houve trabalho (preenchida pelo hook, ou por
`python tools/apurar.py fila --registrar <pasta>`). Processe com `publicar --simular` e `publicar --confirmar`
(ver o README da raiz). `autores.local.json` (opcional) é uma lista de e-mails de autor aceitos na checagem de
autoria, além do `user.email` global do git.
