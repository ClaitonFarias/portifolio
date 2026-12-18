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

## Hook de registro e comando /portfolio (escopo do usuário)

- Hook: entrada `PostToolUse` (matcher `Edit|Write|MultiEdit|NotebookEdit|Bash`) em `~/.claude/settings.json`,
  executando `python tools/hook_registrar_fila.py`. Só enfileira pastas dentro das raízes Clientes, DevCenter
  e Delivery Service (ignora backup/old/build/node_modules/.git e este repositório). Silencioso; erros vão
  para `dados/hook-fila.local.log`. Não toca em git.
- Comando: `~/.claude/commands/portfolio.md` (`/portfolio`) conduz simular, confirmar e publicar.
- Backup das configurações de antes da instalação: `../portifolio-dados-backup/config-claude-antes-do-mod/`.

Desinstalar: remover de `~/.claude/settings.json` o item de `hooks.PostToolUse` que aponta para
`hook_registrar_fila.py` (ou restaurar o `settings.json` do backup) e apagar `~/.claude/commands/portfolio.md`.
