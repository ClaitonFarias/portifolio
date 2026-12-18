"""Hook PostToolUse do Claude Code: enfileira a demanda em que houve edição ou git commit/add.

Lê o JSON do hook no stdin. Silencioso e nunca falha o fluxo: erros vão para
dados/hook-fila.local.log. Só escreve em dados/fila-registro.local.json. Não toca em git.
"""
import json
import re
import sys
import traceback
from datetime import datetime
from pathlib import Path

PASTA_DADOS = Path(__file__).resolve().parent.parent / "dados"
ARQUIVO_LOG = PASTA_DADOS / "hook-fila.local.log"
FERRAMENTAS_DE_EDICAO = {"Edit": "file_path", "Write": "file_path", "MultiEdit": "file_path",
                         "NotebookEdit": "notebook_path"}
REGEX_GIT_COMMIT_OU_ADD = re.compile(r"\bgit\b[^&|;\n]*\b(?:commit|add)\b")
REGEX_GIT_C = re.compile(r"\bgit\s+-C\s+(\"[^\"]+\"|'[^']+'|\S+)")
REGEX_CD = re.compile(r"\bcd\s+(\"[^\"]+\"|'[^']+'|[^\s&|;]+)")


def _sem_aspas(texto: str) -> str:
    return texto.strip("\"'")


def caminhos_do_payload(payload: dict) -> list[str]:
    ferramenta = payload.get("tool_name")
    entrada = payload.get("tool_input") or {}
    if ferramenta in FERRAMENTAS_DE_EDICAO:
        caminho = entrada.get(FERRAMENTAS_DE_EDICAO[ferramenta])
        return [caminho] if caminho else []
    comando = entrada.get("command", "")
    if ferramenta != "Bash" or not REGEX_GIT_COMMIT_OU_ADD.search(comando):
        return []
    candidatos = [payload.get("cwd"), *map(_sem_aspas, REGEX_GIT_C.findall(comando)),
                  *map(_sem_aspas, REGEX_CD.findall(comando))]
    return [c for c in candidatos if c]


def processar(payload: dict, pasta_dados: Path = PASTA_DADOS, raizes: dict | None = None) -> None:
    import publicar  # importação tardia: só quando o payload é relevante
    for caminho in caminhos_do_payload(payload):
        publicar.registrar(caminho, pasta_dados, raizes or publicar.RAIZES_FONTE)


def _registrar_erro() -> None:
    ARQUIVO_LOG.parent.mkdir(parents=True, exist_ok=True)
    with ARQUIVO_LOG.open("a", encoding="utf-8") as log:
        log.write(f"{datetime.now().isoformat(timespec='seconds')}\n{traceback.format_exc()}\n")


def main() -> int:
    try:
        processar(json.load(sys.stdin))
    except Exception:  # o hook nunca pode atrapalhar a ferramenta; o erro fica no log local
        try:
            _registrar_erro()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
