"""Fila de demandas com trabalho recente e publicação dos números do portfólio.

Fluxo: um hook registra na fila local (dados/fila-registro.local.json) as pastas de demanda em que
houve trabalho; `publicar --simular` mostra o delta contra o ledger; `publicar --confirmar` grava,
regera stats.json/stack.json, faz commit só desses arquivos e push. Nomes aparecem só no terminal.
"""
import copy
import json
import os
import re
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

import apurar

PASTA_DOCUMENTOS = Path.home() / "Documents"
RAIZES_FONTE = {
    "clientes": PASTA_DOCUMENTOS / "Clientes",
    "deliveryservice": PASTA_DOCUMENTOS / "Delivery Service",
    "devcenter": PASTA_DOCUMENTOS / "DevCenter",
    "ideaprojects": PASTA_DOCUMENTOS / "DevCenter" / "IdeaProjects-master",
}
ARQUIVO_FILA = "fila-registro.local.json"
# lista opcional de e-mails de autor aceitos, além do user.email global
ARQUIVO_AUTORES = "autores.local.json"
INDEFINIDO = "indefinido"
ARQUIVOS_PUBLICAVEIS = ("stats.json", "stack.json")
MENSAGEM_COMMIT = "chore(dados): atualiza numeros do portfolio"
PASTA_BACKUP = apurar.RAIZ_REPO.parent / "portifolio-dados-backup"
# arquivos locais com nomes reais; overrides de stack e motivos não entram (têm só tecnologias)
TAMANHO_MINIMO_TERMO = apurar.TAMANHO_MINIMO_PREFIXO_CLIENTE


class PublicacaoAbortada(Exception):
    """Algo impede a publicação; a mensagem diz o que corrigir."""


def _chave(caminho) -> str:
    return os.path.normcase(os.path.abspath(caminho))


def _dentro_de(caminho, raiz) -> bool:
    c, r = _chave(caminho), _chave(raiz)
    return c == r or c.startswith(r + os.sep)


def _fonte_da_pasta(caminho, raizes: dict):
    """(fonte, raiz) da raiz mais específica que contém o caminho."""
    candidatas = [(f, r) for f, r in raizes.items() if _dentro_de(caminho, r)]
    return max(candidatas, key=lambda par: len(_chave(par[1])), default=None)


def _eh_trabalho_relevante(caminho, raiz) -> bool:
    if _dentro_de(caminho, apurar.RAIZ_REPO):
        return False
    relativo = Path(os.path.relpath(_chave(caminho), _chave(raiz)))
    return not any(apurar.nome_excluido(parte) for parte in relativo.parts)


def _entrada(fonte, cliente, demanda, pasta, extras=()) -> dict:
    return {"pasta": str(pasta), "fonte": fonte, "cliente": cliente, "demanda": demanda,
            "extras": [str(e) for e in extras],
            "atualizadoEm": datetime.now().isoformat(timespec="seconds")}


def inferir_entrada(caminho, raizes: dict = RAIZES_FONTE) -> dict | None:
    """Entrada da fila para o caminho, pela mesma descoberta do `lote`; None se não for trabalho
    de demanda; cliente/demanda 'indefinido' se a descoberta não o reconhece."""
    achada = _fonte_da_pasta(caminho, raizes)
    if not achada or not _eh_trabalho_relevante(caminho, achada[1]) or not achada[1].is_dir():
        return None
    fonte, raiz = achada
    demandas, _ = apurar.DESCOBRIDORES[fonte](raiz)
    for cliente, pasta, *detalhe in demandas:
        demanda, extras = detalhe or (apurar._demanda_da_pasta(fonte, pasta), ())
        if any(_dentro_de(caminho, p) for p in (pasta, *extras)):
            return _entrada(fonte, cliente, demanda, pasta, extras)
    primeiro_nivel = Path(os.path.relpath(_chave(caminho), _chave(raiz))).parts[:1]
    return _entrada(fonte, INDEFINIDO, INDEFINIDO, raiz.joinpath(*primeiro_nivel))


def _gravar_atomico(arquivo: Path, dados) -> None:
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    descritor, temporario = tempfile.mkstemp(dir=arquivo.parent, suffix=".tmp")
    with os.fdopen(descritor, "w", encoding="utf-8") as saida:
        json.dump(dados, saida, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(temporario, arquivo)


def _ler_fila(arquivo: Path) -> dict:
    return apurar._ler_json(arquivo, {})


def listar_fila(arquivo: Path) -> list[dict]:
    return sorted(_ler_fila(arquivo).values(), key=lambda e: e["pasta"].lower())


# ponytail: sem trava de arquivo; dois hooks simultâneos podem perder uma entrada (o próximo registro a recupera)
def enfileirar(arquivo: Path, entrada: dict) -> None:
    fila = _ler_fila(arquivo)
    fila[_chave(entrada["pasta"])] = entrada
    _gravar_atomico(arquivo, fila)


def remover_da_fila(arquivo: Path, pasta) -> bool:
    fila = _ler_fila(arquivo)
    if fila.pop(_chave(pasta), None) is None:
        return False
    _gravar_atomico(arquivo, fila)
    return True


def registrar(caminho, pasta_dados: Path, raizes: dict = RAIZES_FONTE) -> dict | None:
    entrada = inferir_entrada(caminho, raizes)
    if entrada:
        enfileirar(Path(pasta_dados) / ARQUIVO_FILA, entrada)
    return entrada


def _git(pasta, *args: str, verificar: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(pasta), *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", check=verificar)


def _emails_aceitos(pasta_dados: Path) -> set[str]:
    global_ = subprocess.run(["git", "config", "--global", "--get", "user.email"],
                             capture_output=True, text=True).stdout.strip().lower()
    extras = apurar._ler_json(Path(pasta_dados) / ARQUIVO_AUTORES, [])
    return {e.lower() for e in (global_, *extras) if e}


def _aviso_autoria(pastas: list[Path], emails: set[str]) -> str | None:
    if not any(_git(p, "rev-parse", "--git-dir", verificar=False).returncode == 0
               for p in pastas if Path(p).is_dir()):
        return "autoria não verificada: a pasta não está em repositório git"
    for pasta in pastas:
        for email in emails:
            achou = _git(pasta, "log", "-1", "-F", "-i", f"--author={email}", "--format=%h", "--",
                         ".", verificar=False).stdout.strip()
            if achou:
                return None
    return "autoria: nenhum commit do usuário nesta pasta (conferir se a demanda é sua)"


def _assinaturas_do_ledger(estado: apurar.Estado) -> dict:
    """chave -> (hashes de código, pacotes Java) das demandas do ledger cujas pastas existem."""
    assinaturas = {}
    for chave in estado.ledger["demandas"]:
        info = estado.nomes["demandas"].get(chave)
        if info and Path(info["caminho"]).exists():
            pastas = apurar._pastas_da_demanda(info)
            assinaturas[chave] = (apurar.hashes_de_codigo(*pastas), apurar.pacotes_java(*pastas))
    return assinaturas


def _avisos_duplicata(estado: apurar.Estado, chave: str, pastas: list[Path],
                      assinaturas: dict) -> list[str]:
    hashes, pacotes = apurar.hashes_de_codigo(*pastas), apurar.pacotes_java(*pastas)
    avisos = []
    for outra, (hashes_outra, pacotes_outra) in assinaturas.items():
        if outra == chave:
            continue
        nome = estado.nomes["demandas"][outra]
        quem = f"{nome['cliente']} / {nome['demanda']}"
        comum = len(hashes & hashes_outra)
        menor = min(len(hashes), len(hashes_outra))
        if comum and comum / menor >= apurar.FRACAO_MINIMA_CONTEUDO_COMUM:
            avisos.append(f"possível duplicata: {comum} de {menor} arquivos idênticos a {quem}")
        if pacotes & pacotes_outra:
            avisos.append(f"possível duplicata: pacote Java {sorted(pacotes & pacotes_outra)[0]} "
                          f"também em {quem}")
    return avisos


def _metricas(ledger: dict) -> dict:
    metricas = apurar._totais(ledger)
    for tipo in apurar.CHAVES_LINHAS:
        metricas[f"linhas.{tipo}"] = sum(r["linhas"].get(tipo, 0) for r in ledger["demandas"].values())
    return metricas


def _diferenca(antes: dict, depois: dict) -> dict:
    return {k: depois[k] - antes[k] for k in depois if depois[k] != antes[k]}


def _tecnologias(ledger: dict) -> set[str]:
    return {t for r in ledger["demandas"].values() for t in r["tecnologias"]}


def _motivo_do_descarte(estado: apurar.Estado, pasta: Path) -> str:
    motivos = [d["motivo"] for d in estado.descartes if d["caminho"] == str(pasta)]
    return motivos[-1] if motivos else "sem motivo registrado"


def _simular_entrada(estado, entrada, emails, assinaturas) -> dict:
    pasta = Path(entrada["pasta"])
    pastas = [pasta, *map(Path, entrada.get("extras", []))]
    item = {"entrada": entrada, "avisos": [], "delta": {}, "tecnologiasNovas": [], "nova": False}
    if entrada["cliente"] == INDEFINIDO:
        item["status"] = INDEFINIDO
        item["avisos"].append("cliente/demanda indefinido: informe com `apurar.py add --cliente`")
        return item
    antes, tecnologias_antes = _metricas(estado.ledger), _tecnologias(estado.ledger)
    item["status"] = apurar.incluir(estado, entrada["cliente"], entrada["demanda"], pasta,
                                    entrada["fonte"], tuple(pastas[1:]))
    depois = _metricas(estado.ledger)
    item["delta"] = _diferenca(antes, depois)
    item["nova"] = depois["demandas"] > antes["demandas"]
    item["tecnologiasNovas"] = sorted(_tecnologias(estado.ledger) - tecnologias_antes)
    if item["status"] in ("descartada", "excluida"):
        item["avisos"].append(f"não conta: {_motivo_do_descarte(estado, pasta)}")
    aviso = _aviso_autoria(pastas, emails)
    item["avisos"] += [aviso] if aviso else []
    chave = next((c for c, i in estado.nomes["demandas"].items() if i["caminho"] == str(pasta)), None)
    if chave:
        item["avisos"] += _avisos_duplicata(estado, chave, pastas, assinaturas())
    return item


def simular(estado: apurar.Estado, entradas: list[dict], pasta_dados: Path) -> dict:
    """Aplica as entradas numa cópia do estado e devolve delta por demanda e totais antes/depois."""
    copia = copy.deepcopy(estado)
    emails = _emails_aceitos(pasta_dados)
    cache = {}

    def assinaturas():  # varredura de todo o ledger só se for preciso e uma única vez
        cache.setdefault("v", _assinaturas_do_ledger(estado))
        return cache["v"]

    totais_antes, tecnologias_antes = apurar._totais(estado.ledger), _tecnologias(estado.ledger)
    itens = [_simular_entrada(copia, e, emails, assinaturas) for e in entradas]
    return {"itens": itens, "totaisAntes": totais_antes, "totaisDepois": apurar._totais(copia.ledger),
            "tecnologiasNovas": sorted(_tecnologias(copia.ledger) - tecnologias_antes)}


def formatar_simulacao(resultado: dict) -> str:
    saida = []
    for item in resultado["itens"]:
        entrada = item["entrada"]
        tipo = "nova" if item["nova"] else "existente"
        saida.append(f"- {entrada['cliente']} / {entrada['demanda']} [{entrada['fonte']}] "
                     f"{tipo}, {item['status']}")
        delta = ", ".join(f"{k} {v:+d}" for k, v in sorted(item["delta"].items())) or "sem mudança"
        saida.append(f"    delta: {delta}")
        if item["tecnologiasNovas"]:
            saida.append(f"    tecnologias novas: {', '.join(item['tecnologiasNovas'])}")
        saida += [f"    AVISO: {aviso}" for aviso in item["avisos"]]
    antes, depois = resultado["totaisAntes"], resultado["totaisDepois"]
    saida.append("Totais do site (antes -> depois):")
    saida += [f"  {k}: {antes[k]} -> {depois[k]}" for k in sorted(depois)]
    return "\n".join(saida)


def termos_sensiveis(pasta_dados: Path) -> list[str]:
    """Nomes reais de clientes e demandas, lidos dos arquivos locais."""
    pasta = Path(pasta_dados)
    termos = set()
    nomes = apurar._ler_json(pasta / "nomes.local.json", {"clientes": {}, "demandas": {}})
    termos |= set(nomes["clientes"].values())
    for info in nomes["demandas"].values():
        termos |= {info["cliente"], info["demanda"]}
    aliases = apurar._ler_json(pasta / "aliases.local.json", {})
    termos |= set(aliases) | set(aliases.values())
    termos |= set(apurar._ler_json(pasta / apurar.ARQUIVO_EXCLUIR_CLIENTES, {}))
    for origem, destino in apurar._ler_json(pasta / apurar.ARQUIVO_ALIASES_DEMANDAS, {}).items():
        destino = destino if isinstance(destino, str) else destino["para"]
        termos |= {*origem.split("|"), *destino.split("|")}
    for override in apurar._ler_json(pasta / apurar.ARQUIVO_OVERRIDES_DEVCENTER, {}).values():
        termos |= {override.get("cliente"), override.get("demanda")}
    return sorted(t for t in termos if t and len(t) >= TAMANHO_MINIMO_TERMO)


def achar_vazamentos(texto: str, termos: list[str]) -> list[str]:
    normalizado = apurar._sem_acento_minusculo(texto)
    return [t for t in termos
            if re.search(rf"(?<!\w){re.escape(apurar._sem_acento_minusculo(t))}(?!\w)", normalizado)]


def _arquivos_alterados(repo: Path) -> list[str]:
    saida = _git(repo, "status", "--porcelain", "-z", "--no-renames").stdout
    return [registro[3:] for registro in saida.split("\0") if registro]


def _exigir_somente(repo: Path, permitidos: set[str]) -> list[str]:
    alterados = _arquivos_alterados(repo)
    outros = [a for a in alterados if a not in permitidos]
    if outros:
        raise PublicacaoAbortada("outros arquivos modificados ou em stage no repositório, "
                                 "resolva antes: " + ", ".join(outros))
    return alterados


def _copiar_backup(pasta_dados: Path, pasta_backup: Path) -> Path:
    destino = Path(pasta_backup) / f"dados-publicar-{datetime.now():%Y%m%d-%H%M%S}"
    destino.mkdir(parents=True, exist_ok=True)
    for arquivo in Path(pasta_dados).glob("*.json"):
        if arquivo.name == "apuracao.json" or ".local." in arquivo.name:
            shutil.copy2(arquivo, destino / arquivo.name)
    return destino


def _publicar_arquivos(repo: Path, arquivos: list[str], pasta_dados: Path) -> str | None:
    """Commit só dos arquivos e push; devolve o erro do push (o commit local é mantido)."""
    vazamentos = achar_vazamentos(_git(repo, "diff", "-U0", "--", *arquivos).stdout,
                                  termos_sensiveis(pasta_dados))
    if vazamentos:
        _git(repo, "checkout", "--", *arquivos)
        raise PublicacaoAbortada(f"vazamento de nomes locais no diff ({len(vazamentos)} termos); "
                                 "arquivos do site restaurados, nada foi commitado")
    _git(repo, "add", "--", *arquivos)
    _git(repo, "commit", "-m", MENSAGEM_COMMIT)
    push = _git(repo, "push", verificar=False)
    return None if push.returncode == 0 else (push.stderr or push.stdout).strip() or "push falhou"


def confirmar(estado: apurar.Estado, entradas: list[dict], repo: Path, saida_site: Path,
              pasta_backup: Path, arquivo_fila: Path) -> dict:
    """Grava no ledger, regera os JSONs do site, faz backup, commit e push."""
    repo = Path(repo)
    relativos = {str(Path(os.path.relpath(Path(saida_site) / n, repo)).as_posix())
                 for n in ARQUIVOS_PUBLICAVEIS}
    _exigir_somente(repo, set())
    definidas = [e for e in entradas if e["cliente"] != INDEFINIDO]
    for entrada in definidas:
        apurar.incluir(estado, entrada["cliente"], entrada["demanda"], Path(entrada["pasta"]),
                       entrada["fonte"], tuple(map(Path, entrada.get("extras", []))))
    estado.salvar()
    apurar.gerar(estado, saida_site)
    backup = _copiar_backup(estado.pasta, pasta_backup)
    alterados = _exigir_somente(repo, relativos)
    erro_push = _publicar_arquivos(repo, alterados, estado.pasta) if alterados else None
    for entrada in definidas:
        remover_da_fila(arquivo_fila, entrada["pasta"])
    return {"commit": bool(alterados), "erroPush": erro_push, "backup": str(backup),
            "indefinidas": len(entradas) - len(definidas)}


def _entradas_do_pedido(args, arquivo_fila: Path) -> list[dict]:
    if not args.pastas:
        return listar_fila(arquivo_fila)
    entradas = [inferir_entrada(Path(p).resolve()) for p in args.pastas]
    if None in entradas:
        raise PublicacaoAbortada("pasta fora das raízes de demanda ou de backup/build")
    return entradas


def executar(args) -> None:
    """Ponto de entrada dos subcomandos `fila` e `publicar` do apurar.py."""
    arquivo_fila = apurar.PASTA_DADOS / ARQUIVO_FILA
    if args.comando == "fila":
        _executar_fila(args, arquivo_fila)
        return
    entradas = _entradas_do_pedido(args, arquivo_fila)
    estado = apurar.Estado(apurar.PASTA_DADOS)
    if args.simular:
        print(formatar_simulacao(simular(estado, entradas, apurar.PASTA_DADOS)))
        return
    resultado = confirmar(estado, entradas, apurar.RAIZ_REPO, apurar.PASTA_SAIDA_SITE, PASTA_BACKUP,
                          arquivo_fila)
    print(_resumo_confirmacao(resultado))


def _resumo_confirmacao(resultado: dict) -> str:
    linhas = [f"backup em {resultado['backup']}"]
    if resultado["indefinidas"]:
        linhas.append(f"{resultado['indefinidas']} entrada(s) indefinida(s) continuam na fila")
    if not resultado["commit"]:
        return "\n".join(linhas + ["números iguais aos publicados: nada commitado"])
    if resultado["erroPush"]:
        return "\n".join(linhas + [f"commit feito, PUSH FALHOU (commit local mantido): "
                                   f"{resultado['erroPush']}"])
    return "\n".join(linhas + ["commit e push feitos; o site atualiza em alguns minutos"])


def _executar_fila(args, arquivo_fila: Path) -> None:
    if args.registrar:
        entrada = registrar(Path(args.registrar), apurar.PASTA_DADOS)
        print("registrado:" if entrada else "ignorado (fora das raízes):", args.registrar)
    elif args.remover:
        print("removido" if remover_da_fila(arquivo_fila, args.remover) else "não estava na fila")
    else:
        for entrada in listar_fila(arquivo_fila):
            print(f"{entrada['cliente']} / {entrada['demanda']} [{entrada['fonte']}] "
                  f"{entrada['pasta']} ({entrada['atualizadoEm']})")
