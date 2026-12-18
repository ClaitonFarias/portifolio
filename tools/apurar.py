"""Apuração incremental dos números do portfólio.

O ledger (dados/apuracao.json) é local e fica fora do git: guarda só hashes e contagens. Nomes de cliente e
demanda ficam em arquivos *.local.json, fora do repositório.
"""
import argparse
import hashlib
import json
import os
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

RAIZ_REPO = Path(__file__).resolve().parent.parent
PASTA_DADOS = RAIZ_REPO / "dados"
PASTA_SAIDA_SITE = RAIZ_REPO / "site" / "src" / "data"
ARQUIVO_RELATORIO = "relatorio-convergencia.local.md"
# chave da demanda -> motivo; demandas que não são de autoria do usuário
ARQUIVO_EXCLUIR_AUTORIA = "excluir-autoria.local.json"
MOTIVO_AUTORIA = "demanda de autoria de outra pessoa"
# prefixo de cliente ou de pasta (normalizado) -> motivo; vale para todas as fontes
ARQUIVO_EXCLUIR_CLIENTES = "excluir-clientes.local.json"
# pasta -> {"cliente", "demanda"} ou {"descartar": motivo}; DevCenter pelo nome da pasta,
# demais fontes por "<fonte>:<pasta>"
ARQUIVO_OVERRIDES_DEVCENTER = "overrides-devcenter.local.json"
# "cliente|demanda" -> "cliente|demanda" ou {"para": ..., "mesclar": bool}
ARQUIVO_ALIASES_DEMANDAS = "aliases-demandas.local.json"
ARQUIVO_OVERRIDES_STACK = "overrides-stack.local.json"

PRIORIDADE_FONTE = {"clientes": 1, "deliveryservice": 2, "ideaprojects": 3, "devcenter": 4}
TOKENS_BACKUP = {"old", "bkp", "backup", "bak", "copia", "copy", "antigo"}
NOMES_EXCLUIDOS = {"node_modules", "target", "out", "build", "jars", "libs", "lib", "vendor"}
PREFIXO_CAMINHO_LONGO = chr(92) * 2 + "?" + chr(92)
TAMANHO_MAXIMO_ARQUIVO = 5 * 1024 * 1024
TAMANHO_MINIMO_DUPLICATA = 5
TAMANHO_MINIMO_PREFIXO_CLIENTE = 4
FRACAO_MINIMA_CONTEUDO_COMUM = 0.3

PASTAS_IGNORADAS_CLIENTES = {"modelos", "estruturasdepastasparapersonalizacao",
                             "pastamodelodepersonalizacoes", "clientes"}
PASTAS_CUSTOMIZACAO = {"personalizacoes", "personalizacao", "customizacoes", "customizacao",
                       "personalizacoesdeliveryservicetech", "personalizacoesdevcenter",
                       "extensoes", "extensao"}
PASTAS_DE_ESTUDO = {"cursojavainicianteguanabara", "programacao1", "praticaintegradora",
                    "criacaoaplicacoessistemas"}
PASTAS_IGNORADAS_DEVCENTER = {"versoesoriginaissempadraodevcenter"}
PASTA_OUTRA_FONTE = "ideaprojectsmaster"
SEPARADOR_CLIENTE_DEMANDA = {"devcenter": "-", "ideaprojects": "_"}

# Delivery Service: cada pasta é um projeto Gradle de cliente. Três formatos:
# por categoria (Java, Dashboards... com a demanda como subpasta), demandas na raiz e demanda única.
PASTAS_CATEGORIA_DELIVERY = {"javascript", "dashboards", "objetosdebanco", "relatorios",
                             "telasadicionais", "extensoes"}
PASTA_JAVA_DELIVERY = "java"
# addon de demanda única; "src" sozinho é fraco (projetos por categoria também têm src na raiz)
MARCADORES_ADDON = {"model", "datadictionary", "dbscripts", "vc"}
MARCADOR_FRACO_DEMANDA_UNICA = {"src"}
PLACEHOLDERS_DELIVERY = {"nomedemanda", "nomeextensao"}
PASTAS_GENERICAS_DELIVERY = {"html5", "utils", "util", "helper", "helpers", "common", "commons",
                             "shared", "enums"}
PASTAS_INFRAESTRUTURA_DELIVERY = {"agents", "dist", "dot", "gradle", "shared", "docs", "template",
                                  "docker", "jar", "lib", "modules", "standalone", "buildsrc"}
# trecho do nome normalizado que manda ignorar a pasta, e o motivo
TRECHOS_IGNORADOS_DELIVERY = {"sankhya": "nome contém 'sankhya' (regra do usuário)",
                              "precificacao": "extensão precificação (regra do usuário)",
                              "modelo": "pasta-modelo",
                              "template": "pasta-modelo"}
SUFIXO_PROJETO_DELIVERY = "customizacoes"
NIVEL_PACOTE_JAVA_DELIVERY = ("src", "br", "com")  # depois: <empresa>/<produto>/<demanda>

CHAVES_LINHAS = ("java", "sql", "js", "html", "xml", "jrxml")
CHAVES_CODIGO_CONTAVEL = ("java", "sql", "js", "xml", "jrxml")
EXTENSAO_PARA_TIPO = {".java": "java", ".sql": "sql", ".js": "js", ".html": "html",
                      ".jsp": "html", ".xml": "xml", ".jrxml": "jrxml"}
ARQUIVOS_DE_BUILD = {"pom.xml": "Maven", "build.gradle": "Gradle",
                     "build.gradle.kts": "Gradle", "settings.gradle": "Gradle"}

BLOCOS_C = (("/*", "*/"),)
BLOCOS_MARCACAO = (("<!--", "-->"), ("<%--", "--%>"))
ESTILO_COMENTARIO = {
    "java": (BLOCOS_C, ("//",)), "js": (BLOCOS_C, ("//",)), "sql": (BLOCOS_C, ("--",)),
    "html": (BLOCOS_MARCACAO, ()), "xml": (BLOCOS_MARCACAO, ()), "jrxml": (BLOCOS_MARCACAO, ()),
}

# comentários e strings saem; identificadores entre aspas/colchetes são preservados
REGEX_SQL_RUIDO = re.compile(
    r"/\*.*?\*/|--[^\n]*|'(?:[^']|'')*'|\"[^\"]*\"|\[[^\]]*\]", re.DOTALL)
_COMPONENTE_NOME = r"(?:\[[^\]]+\]|\"[^\"]+\"|[\w$#@]+)"
REGEX_OBJETO_SQL = re.compile(
    r"\bCREATE\s+(?:OR\s+(?:REPLACE|ALTER)\s+)?"
    r"(?:(?:NO)?FORCE\s+|EDITIONABLE\s+|NONEDITIONABLE\s+|EDITIONING\s+|MATERIALIZED\s+)*"
    r"(PROCEDURE|PROC|FUNCTION|TRIGGER|VIEW)\s+(?:IF\s+NOT\s+EXISTS\s+)?"
    rf"(?:{_COMPONENTE_NOME}\s*\.\s*)*({_COMPONENTE_NOME})", re.IGNORECASE)
CHAVE_DO_OBJETO_SQL = {"procedure": "procedures", "proc": "procedures", "function": "funcoes",
                       "trigger": "triggers", "view": "views"}
CHAVES_OBJETOS_SQL = ("procedures", "funcoes", "triggers", "views")
CHAVES_CONTAGENS_EXTRAS = ("arquivosHtml", "arquivosJs", "dashboards") + CHAVES_OBJETOS_SQL
PASTAS_DASHBOARD = {"dash", "dashboard", "dashboards"}
EXTENSOES_DASHBOARD = {".xml", ".html", ".htm", ".jsp"}

# Classes Java que não contam: teste e código gerado (vale para todas as fontes).
# Teste: diretório test/tests/androidtest/it (cobre src/test), nome Test*/Mock* ou terminado em
# Test/Tests/IT/TestCase/Mock, ou import de JUnit/TestNG/Mockito. "Test*" exige maiúscula depois
# (Testimonial conta) e "IT" exige minúscula/dígito antes (Submit, AUDIT não casam).
DIRETORIOS_TESTE = {"test", "tests", "androidtest", "it"}
REGEX_NOME_TESTE = re.compile(r"^(?:Test|Mock)(?:[A-Z0-9_].*)?$|(?:Test|Tests|TestCase|Mock)$"
                              r"|(?<=[a-z0-9])IT$|^IT$")
REGEX_IMPORT_TESTE = re.compile(r"^\s*import\s+(?:static\s+)?org\.(?:junit|testng|mockito)(?!\w)",
                                re.MULTILINE)
# Gerado: diretórios típicos de saída de ferramenta; ou marcador no cabeçalho (primeiras linhas),
# ou anotação @Generated em qualquer ponto (indica uso real, não comentário solto).
DIRETORIOS_GERADOS = {"generated", "gen", "jaxb", "wsimport", "stubs", "axis", "metamodel",
                       "ejbsrc"}  # ejbsrc: stubs EJB; também vale qualquer pasta com "generated" no nome
LINHAS_CABECALHO_GERADO = 30
REGEX_ANOTACAO_GERADA = re.compile(r"@(?:javax\.annotation\.(?:processing\.)?)?Generated(?!\w)"
                                   r"|javax\.annotation(?:\.processing)?\.Generated(?!\w)")
REGEX_CABECALHO_GERADO = re.compile(
    r"generated by|auto-?generated|do not edit|this file was generated", re.IGNORECASE)

REGEX_PACOTE_JAVA = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.MULTILINE)

REGEX_CLASSE_JAVA = re.compile(
    r"^\s*(?:(?:public|protected|private|abstract|final|static|strictfp)\s+)*"
    r"(?:class|interface|enum)\s+\w+")

I = re.IGNORECASE
TECNOLOGIAS_POR_TIPO = {
    "java": {
        "JAPE": re.compile(r"br\.com\.sankhya\.jape"),
        "NativeSql": re.compile(r"\bNativeSql\b"),
        "Addon Studio": re.compile(r"^\s*import\s+br\.com\.sankhya\.(?:studio|devcenter)\.", re.M),
        "JasperReports": re.compile(r"net\.sf\.jasperreports"),
        "POI": re.compile(r"org\.apache\.poi"),
        "Gson": re.compile(r"com\.google\.gson"),
        "HttpClient": re.compile(r"org\.apache\.http|java\.net\.http|\bHttpClient\b"),
    },
    "sql": {
        "Oracle PL/SQL": re.compile(
            r"\b(?:nvl|decode|sysdate|varchar2|rownum)\b|\bdbms_\w+|\bfrom\s+dual\b"
            r"|\bcreate\s+or\s+replace\b", I),
        "SQL Server": re.compile(
            r"\b(?:getdate|isnull|datediff)\s*\(|\bnvarchar\b|\bdbo\.|\btop\s+\d+\b"
            r"|\bwith\s*\(nolock\)", I),
    },
    "jrxml": {"JasperReports": re.compile(r"jasperReport")},
}
TECNOLOGIAS_FRONT = {
    "AngularJS": re.compile(r"angular\.module|\bng-(?:app|controller)\b"),
    "jQuery": re.compile(r"jquery|\$\(\s*(?:document|['\"#.])", I),
}
TIPOS_FRONT = ("js", "html")
# 'br.com.sankhya.extensions' sozinho não prova addon: o módulo Java tradicional também o usa
ADDON_STUDIO = "Addon Studio"
PASTAS_ADDON = {"datadictionary", "dbscripts"}
REGEX_ANOTACAO_ADDON = re.compile(r"@(?:ActionButton|Listener|Callback|BusinessRule|Job|BotaoAcao)\b")
REGEX_IMPORT_SANKHYA = re.compile(r"^\s*import\s+br\.com\.sankhya\.", re.M)
REGEX_BUILD_ADDON = re.compile(r"sankhya-addon|br\.com\.sankhya\.(?:studio|devcenter)|SankhyaPlugin"
                               r"|sankhyaw-gradle")


def _sem_acento_minusculo(texto: str) -> str:
    decomposto = unicodedata.normalize("NFD", texto)
    return "".join(c for c in decomposto if not unicodedata.combining(c)).lower()


def normalizar(texto: str) -> str:
    """Sem acento, caixa baixa, só alfanumérico e sem sufixos v2/copia."""
    somente_alfanumerico = re.sub(r"[^a-z0-9]", "", _sem_acento_minusculo(texto))
    return re.sub(r"(?:v\d+|copia|copy)+$", "", somente_alfanumerico)


def _sha1(texto: str) -> str:
    return hashlib.sha1(texto.encode("utf-8")).hexdigest()


def _normalizar_cliente(cliente: str, aliases: dict | None) -> str:
    normalizado = normalizar(cliente)
    return (aliases or {}).get(normalizado, normalizado)


def hash_cliente(cliente: str, aliases: dict | None = None) -> str:
    return _sha1(_normalizar_cliente(cliente, aliases))


def _par_normalizado(par: str) -> str:
    cliente, demanda = par.split("|", 1)
    return f"{normalizar(cliente)}|{normalizar(demanda)}"


def _alias_de_demanda(texto: str, aliases_demandas: dict | None):
    """Devolve (texto canônico, mesclar) conforme o alias; sem alias, o próprio texto."""
    alias = (aliases_demandas or {}).get(texto)
    if alias is None:
        return texto, False
    if isinstance(alias, str):
        return _par_normalizado(alias), False
    return _par_normalizado(alias["para"]), bool(alias.get("mesclar"))


def chave_demanda(cliente: str, demanda: str, aliases: dict | None = None,
                  aliases_demandas: dict | None = None) -> str:
    texto = f"{_normalizar_cliente(cliente, aliases)}|{normalizar(demanda)}"
    return _sha1(_alias_de_demanda(texto, aliases_demandas)[0])


def nome_excluido(nome: str) -> bool:
    if nome.startswith("."):
        return True
    minusculo = _sem_acento_minusculo(nome)
    if minusculo in NOMES_EXCLUIDOS:
        return True
    return any(token in TOKENS_BACKUP for token in re.split(r"[^a-z0-9]+", minusculo))


def _linhas_uteis(texto: str, tipo: str) -> list[str]:
    blocos, prefixos = ESTILO_COMENTARIO[tipo]
    fim_esperado = None
    uteis = []
    for linha in texto.splitlines():
        resto, fim_esperado = _remover_blocos(linha, blocos, fim_esperado)
        resto = resto.strip()
        if resto and not resto.startswith(prefixos):
            uteis.append(resto)
    return uteis


def _remover_blocos(linha: str, blocos, fim_esperado):
    """Devolve o que sobra da linha fora de comentários de bloco e o estado do bloco."""
    resto = ""
    while linha:
        if fim_esperado:
            posicao = linha.find(fim_esperado)
            if posicao < 0:
                return resto, fim_esperado
            linha, fim_esperado = linha[posicao + len(fim_esperado):], None
            continue
        achados = [(linha.find(ini), ini, fim) for ini, fim in blocos if ini in linha]
        if not achados:
            return resto + linha, None
        posicao, ini, fim_esperado = min(achados)
        resto += linha[:posicao]
        linha = linha[posicao + len(ini):]
    return resto, fim_esperado


def _tecnologias_do_arquivo(tipo: str, texto: str) -> set[str]:
    padroes = dict(TECNOLOGIAS_POR_TIPO.get(tipo, {}))
    if tipo in TIPOS_FRONT:
        padroes.update(TECNOLOGIAS_FRONT)
    achadas = {nome for nome, regex in padroes.items() if regex.search(texto)}
    if (tipo == "java" and REGEX_ANOTACAO_ADDON.search(texto)
            and REGEX_IMPORT_SANKHYA.search(texto)):
        achadas.add(ADDON_STUDIO)
    return achadas


def _caminho_longo(pasta: Path) -> str:
    """No Windows, o prefixo de caminho longo evita o limite de 260 caracteres."""
    absoluto = os.path.abspath(pasta)
    return PREFIXO_CAMINHO_LONGO + absoluto if os.name == "nt" else absoluto


def _arquivos_da_demanda(pasta: Path):
    """Gera (arquivo, está dentro de pasta Dash/Dashboard(s) da demanda, pastas relativas).

    A pasta da demanda dentro de uma categoria Dashboards (formato Delivery Service) também conta."""
    base_em_dashboard = normalizar(Path(pasta).parent.name) in PASTAS_DASHBOARD
    for diretorio, subpastas, arquivos in os.walk(_caminho_longo(pasta)):
        subpastas[:] = sorted(d for d in subpastas if not nome_excluido(d))
        relativo = Path(os.path.relpath(diretorio, _caminho_longo(pasta)))
        em_dashboard = base_em_dashboard or any(
            normalizar(parte) in PASTAS_DASHBOARD for parte in relativo.parts)
        for arquivo in sorted(arquivos):
            if not nome_excluido(arquivo):
                yield Path(diretorio) / arquivo, em_dashboard, relativo.parts


def motivo_java_excluido(caminho: Path, pastas_relativas, texto: str) -> str | None:
    """'teste' ou 'gerado' quando o .java não conta como código do usuário; senão None."""
    pastas = {_sem_acento_minusculo(p) for p in pastas_relativas}
    if (pastas & DIRETORIOS_TESTE or REGEX_NOME_TESTE.search(caminho.stem)
            or REGEX_IMPORT_TESTE.search(texto)):
        return "teste"
    cabecalho = "\n".join(texto.splitlines()[:LINHAS_CABECALHO_GERADO])
    if (pastas & DIRETORIOS_GERADOS or any("generated" in p for p in pastas)
            or REGEX_ANOTACAO_GERADA.search(texto)
            or REGEX_CABECALHO_GERADO.search(cabecalho)):
        return "gerado"
    return None


def _tipo_do_arquivo(caminho: Path) -> str | None:
    if caminho.name.lower() in ARQUIVOS_DE_BUILD:
        return None
    if caminho.name.lower().endswith(".min.js"):
        return None
    return EXTENSAO_PARA_TIPO.get(caminho.suffix.lower())


def objetos_sql(texto: str) -> set[tuple[str, str]]:
    """(chave, nome normalizado) de procedures, funções, triggers e views criadas no script."""
    limpo = REGEX_SQL_RUIDO.sub(_substituir_ruido_sql, texto)
    return {(CHAVE_DO_OBJETO_SQL[tipo.lower()], re.sub(r'[\[\]"]', "", nome).lower())
            for tipo, nome in REGEX_OBJETO_SQL.findall(limpo)}


def _substituir_ruido_sql(achado: re.Match) -> str:
    texto = achado.group()
    return texto if texto[0] in '"[' else " "


def varrer_demanda(pasta: Path, *pastas_extras: Path) -> dict:
    """Estimativa: linhas, contagens de objetos e tecnologias de uma demanda.

    Com pastas extras, une os arquivos das pastas (um arquivo idêntico conta uma vez só)."""
    linhas = dict.fromkeys(CHAVES_LINHAS, 0)
    resultado = {"linhas": linhas, "classes": 0, "relatorios": 0, "arquivosHtml": 0,
                 "arquivosJs": 0}
    tecnologias, hashes_vistos, datas, objetos = set(), set(), [], set()
    hashes_dashboard = set()
    arquivos = (a for p in (pasta, *pastas_extras) for a in _arquivos_da_demanda(Path(p)))
    for caminho, em_dashboard, pastas_relativas in arquivos:
        if PASTAS_ADDON & {normalizar(p) for p in pastas_relativas}:
            tecnologias.add(ADDON_STUDIO)
        if caminho.name.lower() in ARQUIVOS_DE_BUILD:
            tecnologias.add(ARQUIVOS_DE_BUILD[caminho.name.lower()])
            if REGEX_BUILD_ADDON.search(caminho.read_text(encoding="utf-8", errors="replace")):
                tecnologias.add(ADDON_STUDIO)
            continue
        tipo = _tipo_do_arquivo(caminho)
        eh_dashboard = em_dashboard and caminho.suffix.lower() in EXTENSOES_DASHBOARD
        if (tipo is None and not eh_dashboard) or caminho.stat().st_size > TAMANHO_MAXIMO_ARQUIVO:
            continue
        conteudo = caminho.read_bytes()
        hash_conteudo = hashlib.sha1(conteudo).hexdigest()
        if eh_dashboard:
            hashes_dashboard.add(hash_conteudo)
        if tipo is None or hash_conteudo in hashes_vistos:
            continue
        hashes_vistos.add(hash_conteudo)
        texto = conteudo.decode("utf-8", errors="replace")
        if tipo == "java" and motivo_java_excluido(caminho, pastas_relativas, texto):
            continue
        _acumular_arquivo(resultado, tipo, texto, tecnologias, objetos)
        datas.append(caminho.stat().st_mtime)
    resultado["dashboards"] = len(hashes_dashboard)
    for chave in CHAVES_OBJETOS_SQL:
        resultado[chave] = sum(1 for c, _ in objetos if c == chave)
    resultado["tecnologias"] = sorted(tecnologias)
    resultado["data"] = datetime.fromtimestamp(max(datas)).date().isoformat() if datas else None
    return resultado


def hashes_de_codigo(*pastas: Path) -> set[str]:
    """Hashes dos arquivos de código contáveis das pastas (evidência de demanda repetida)."""
    hashes = set()
    for pasta in pastas:
        for caminho, _, pastas_relativas in _arquivos_da_demanda(Path(pasta)):
            tipo = _tipo_do_arquivo(caminho)
            if not tipo or caminho.stat().st_size > TAMANHO_MAXIMO_ARQUIVO:
                continue
            conteudo = caminho.read_bytes()
            texto = conteudo.decode("utf-8", errors="replace") if tipo == "java" else ""
            if tipo == "java" and motivo_java_excluido(caminho, pastas_relativas, texto):
                continue
            hashes.add(hashlib.sha1(conteudo).hexdigest())
    return hashes


def pacotes_java(*pastas: Path) -> set[str]:
    """Pacotes declarados nos .java contáveis das pastas (mesmo pacote = mesma demanda)."""
    pacotes = set()
    for pasta in pastas:
        for caminho, _, pastas_relativas in _arquivos_da_demanda(Path(pasta)):
            if _tipo_do_arquivo(caminho) != "java" or caminho.stat().st_size > TAMANHO_MAXIMO_ARQUIVO:
                continue
            texto = caminho.read_bytes().decode("utf-8", errors="replace")
            if motivo_java_excluido(caminho, pastas_relativas, texto):
                continue
            pacotes.update(REGEX_PACOTE_JAVA.findall(_sem_comentarios_java(texto)))
    return pacotes


def _sem_comentarios_java(texto: str) -> str:
    return os.linesep.join(_linhas_uteis(texto, "java"))


def classes_excluidas(*pastas: Path) -> dict:
    """Quantas declarações de classe saíram da contagem, por motivo (diagnóstico)."""
    contagem = {"teste": 0, "gerado": 0}
    vistos = set()
    for pasta in pastas:
        for caminho, _, pastas_relativas in _arquivos_da_demanda(Path(pasta)):
            if _tipo_do_arquivo(caminho) != "java" or caminho.stat().st_size > TAMANHO_MAXIMO_ARQUIVO:
                continue
            conteudo = caminho.read_bytes()
            texto = conteudo.decode("utf-8", errors="replace")
            motivo = motivo_java_excluido(caminho, pastas_relativas, texto)
            if motivo and hashlib.sha1(conteudo).hexdigest() not in vistos:
                vistos.add(hashlib.sha1(conteudo).hexdigest())
                contagem[motivo] += sum(
                    1 for linha in _linhas_uteis(texto, "java") if REGEX_CLASSE_JAVA.match(linha))
    return contagem


def _acumular_arquivo(resultado: dict, tipo: str, texto: str, tecnologias: set,
                      objetos: set) -> None:
    uteis = _linhas_uteis(texto, tipo)
    resultado["linhas"][tipo] += len(uteis)
    if tipo == "html":
        resultado["arquivosHtml"] += 1
    if tipo == "js":
        resultado["arquivosJs"] += 1
    if tipo == "sql":
        objetos |= objetos_sql(texto)
    if tipo == "java":
        resultado["classes"] += sum(1 for linha in uteis if REGEX_CLASSE_JAVA.match(linha))
    if tipo == "jrxml":
        resultado["relatorios"] += 1
    tecnologias |= _tecnologias_do_arquivo(tipo, texto)


def _tem_codigo(resultado: dict) -> bool:
    return any(resultado["linhas"][tipo] for tipo in CHAVES_CODIGO_CONTAVEL)


def _ler_json(caminho: Path, padrao):
    if not caminho.exists():
        return padrao
    return json.loads(caminho.read_text(encoding="utf-8"))


def _gravar_json(caminho: Path, dados) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(json.dumps(dados, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                       encoding="utf-8")


class Estado:
    """Ledger público e arquivos locais (nomes, descartes, aliases)."""

    def __init__(self, pasta_dados: Path):
        self.pasta = Path(pasta_dados)
        self.ledger = _ler_json(self.pasta / "apuracao.json", {"demandas": {}})
        self.nomes = _ler_json(self.pasta / "nomes.local.json", {"clientes": {}, "demandas": {}})
        self.descartes = _ler_json(self.pasta / "descartes.local.json", [])
        self.aliases = _ler_json(self.pasta / "aliases.local.json", {})
        self.excluidas = _ler_json(self.pasta / ARQUIVO_EXCLUIR_AUTORIA, {})
        self.overrides_devcenter = _ler_json(self.pasta / ARQUIVO_OVERRIDES_DEVCENTER, {})
        self.clientes_excluidos = {
            normalizar(prefixo): motivo
            for prefixo, motivo in _ler_json(self.pasta / ARQUIVO_EXCLUIR_CLIENTES, {}).items()}
        self.aliases_demandas = {
            _par_normalizado(origem): destino
            for origem, destino in _ler_json(self.pasta / ARQUIVO_ALIASES_DEMANDAS, {}).items()}
        # o destino de um alias "mesclar" também mescla quando chega pelo nome canônico
        self.destinos_mesclados = {
            _alias_de_demanda(origem, self.aliases_demandas)[0]
            for origem, destino in self.aliases_demandas.items()
            if _alias_de_demanda(origem, self.aliases_demandas)[1]}
        self.ajustes_stack = {
            chave_demanda(*par.split("|", 1), self.aliases, self.aliases_demandas): ajuste
            for par, ajuste in _ler_json(self.pasta / ARQUIVO_OVERRIDES_STACK, {}).items()}
        self._remover_excluidas_por_autoria()
        self._remover_clientes_excluidos()
        self._remover_descartadas_por_override()
        for chave in self.ledger["demandas"]:
            self.ajustar_tecnologias(chave)

    def motivo_cliente_excluido(self, cliente: str, pasta: Path) -> str | None:
        candidatos = (normalizar(cliente), normalizar(Path(pasta).name))
        for prefixo, motivo in self.clientes_excluidos.items():
            if any(c.startswith(prefixo) for c in candidatos):
                return motivo
        return None

    def _remover_clientes_excluidos(self) -> None:
        for chave, info in list(self.nomes["demandas"].items()):
            motivo = self.motivo_cliente_excluido(info["cliente"], Path(info["caminho"]))
            if not motivo:
                continue
            self.ledger["demandas"].pop(chave, None)
            self.nomes["demandas"].pop(chave)
            self.nomes["clientes"].pop(hash_cliente(info["cliente"], self.aliases), None)
            self.registrar_descarte("excluida", info["caminho"], motivo)

    def _remover_descartadas_por_override(self) -> None:
        for chave, info in list(self.nomes["demandas"].items()):
            fonte = self.ledger["demandas"].get(chave, {}).get("fonte", "")
            motivo = _aplicar_override(self, fonte, Path(info["caminho"]))
            if not isinstance(motivo, str):
                continue
            self.ledger["demandas"].pop(chave, None)
            self.nomes["demandas"].pop(chave)
            self.registrar_descarte(fonte, info["caminho"], motivo)
            if not any(d["cliente"] == info["cliente"] for d in self.nomes["demandas"].values()):
                self.nomes["clientes"].pop(hash_cliente(info["cliente"], self.aliases), None)

    def salvar(self) -> None:
        _gravar_json(self.pasta / "apuracao.json", self.ledger)
        _gravar_json(self.pasta / "nomes.local.json", self.nomes)
        _gravar_json(self.pasta / "descartes.local.json", self.descartes)

    def _remover_excluidas_por_autoria(self) -> None:
        for chave in self.excluidas:
            self.ledger["demandas"].pop(chave, None)
            info = self.nomes["demandas"].pop(chave, None)
            if info:
                self.registrar_descarte("autoria", info["caminho"], MOTIVO_AUTORIA)

    def ajustar_tecnologias(self, chave: str) -> None:
        """Aplica o override local de stack depois da detecção; idempotente."""
        ajuste = self.ajustes_stack.get(chave)
        if not ajuste:
            return
        registro = self.ledger["demandas"][chave]
        tecnologias = set(registro["tecnologias"]) | set(ajuste.get("adicionar", []))
        registro["tecnologias"] = sorted(tecnologias - set(ajuste.get("remover", [])))

    def registrar_descarte(self, fonte: str, caminho, motivo: str) -> None:
        self.remover_descarte(fonte, caminho)
        self.descartes.append({"fonte": fonte, "caminho": str(caminho), "motivo": motivo})

    def remover_descarte(self, fonte: str, caminho) -> None:
        self.descartes = [d for d in self.descartes
                          if (d["fonte"], d["caminho"]) != (fonte, str(caminho))]


def _chave_e_mesclar(estado: Estado, cliente: str, demanda: str):
    texto = f"{_normalizar_cliente(cliente, estado.aliases)}|{normalizar(demanda)}"
    canonico, mesclar = _alias_de_demanda(texto, estado.aliases_demandas)
    return _sha1(canonico), mesclar or canonico in estado.destinos_mesclados


def _aplicar_override(estado: Estado, fonte: str, pasta: Path):
    """Devolve (cliente, demanda) do override ou None; 'descartar' vira o motivo (str)."""
    chave = pasta.name if fonte == "devcenter" else f"{fonte}:{pasta.name}"
    override = estado.overrides_devcenter.get(chave)
    if not override:
        return None
    return override["descartar"] if "descartar" in override else (override["cliente"],
                                                                 override["demanda"])


def incluir(estado: Estado, cliente: str, demanda: str, pasta: Path, fonte: str,
            extras: tuple = ()) -> str:
    """Inclui ou atualiza uma demanda. Devolve incluida, atualizada, substituida, descartada ou excluida.

    Pastas extras fazem parte da mesma demanda (varridas juntas, arquivo idêntico conta uma vez)."""
    pasta = Path(pasta)
    override = _aplicar_override(estado, fonte, pasta)
    if isinstance(override, str):
        estado.registrar_descarte(fonte, pasta, override)
        return "excluida"
    if override:
        cliente, demanda = override
    motivo_cliente = estado.motivo_cliente_excluido(cliente, pasta)
    if motivo_cliente:
        estado.registrar_descarte(fonte, pasta, motivo_cliente)
        return "excluida"
    chave, mesclar = _chave_e_mesclar(estado, cliente, demanda)
    if chave in estado.excluidas:
        estado.registrar_descarte("autoria", pasta, MOTIVO_AUTORIA)
        return "excluida"
    existente = estado.ledger["demandas"].get(chave)
    if existente and mesclar:
        return _incluir_mesclando(estado, chave, existente, cliente, demanda, pasta, fonte,
                                  extras)
    resultado = varrer_demanda(pasta, *extras)
    if not _tem_codigo(resultado):
        if existente and estado.nomes["demandas"][chave]["caminho"] == str(pasta):
            estado.ledger["demandas"].pop(chave)
            estado.nomes["demandas"].pop(chave)
        estado.registrar_descarte(fonte, pasta, "sem código contável (pasta vazia ou só telas)")
        return "descartada"
    motivo = _motivo_de_nao_prevalecer(estado, chave, existente, pasta, fonte, resultado)
    if motivo:
        estado.registrar_descarte(fonte, pasta, motivo)
        return "descartada"
    status = _status_da_inclusao(estado, chave, existente, pasta, fonte)
    _gravar_demanda(estado, chave, cliente, demanda, pasta, fonte, resultado)
    if extras:
        estado.nomes["demandas"][chave]["caminhos_extra"] = [str(e) for e in extras]
    estado.remover_descarte(fonte, pasta)
    return status


def _total_linhas(linhas: dict) -> int:
    return sum(linhas.values())


def _motivo_de_nao_prevalecer(estado, chave, existente, pasta, fonte, resultado):
    if not existente:
        return None
    if PRIORIDADE_FONTE[existente["fonte"]] > PRIORIDADE_FONTE[fonte]:
        return f"demanda já existe em fonte de maior prioridade ({existente['fonte']})"
    mesma_pasta = estado.nomes["demandas"][chave]["caminho"] == str(pasta)
    if existente["fonte"] == fonte and not mesma_pasta             and _total_linhas(existente["linhas"]) >= _total_linhas(resultado["linhas"]):
        return "demanda duplicada na mesma fonte com mais linhas"
    return None


def _status_da_inclusao(estado: Estado, chave: str, existente, pasta: Path, fonte: str) -> str:
    if not existente:
        return "incluida"
    caminho_antigo = estado.nomes["demandas"][chave]["caminho"]
    if existente["fonte"] == fonte and caminho_antigo == str(pasta):
        return "atualizada"
    if existente["fonte"] == fonte:
        estado.registrar_descarte(fonte, caminho_antigo, "substituída por duplicata com mais linhas")
        return "atualizada"
    estado.registrar_descarte(existente["fonte"], caminho_antigo,
                              f"substituída por fonte de maior prioridade ({fonte})")
    return "substituida"


def _incluir_mesclando(estado, chave, existente, cliente, demanda, pasta, fonte,
                       extras_da_chegada=()) -> str:
    """Une por hash as pastas da mesma demanda; a pasta de fonte prioritária é a principal."""
    info = estado.nomes["demandas"][chave]
    principal, fonte_principal = Path(info["caminho"]), existente["fonte"]
    extras = [Path(c) for c in info.get("caminhos_extra", [])]
    if pasta not in (principal, *extras):
        if PRIORIDADE_FONTE[fonte] > PRIORIDADE_FONTE[fonte_principal]:
            principal, fonte_principal, pasta = pasta, fonte, principal
        extras.append(pasta)
    extras += [Path(e) for e in extras_da_chegada if Path(e) not in (principal, *extras)]
    resultado = varrer_demanda(principal, *extras)
    _gravar_demanda(estado, chave, cliente, demanda, principal, fonte_principal, resultado)
    estado.nomes["demandas"][chave]["caminhos_extra"] = [str(e) for e in extras]
    for extra in extras:
        estado.registrar_descarte("mesclada", extra, "mesclada em demanda unificada por alias")
    return "atualizada"


def _gravar_demanda(estado, chave, cliente, demanda, pasta, fonte, resultado) -> None:
    hash_do_cliente = hash_cliente(cliente, estado.aliases)
    estado.ledger["demandas"][chave] = {
        "cliente": hash_do_cliente, "fonte": fonte, "data": resultado["data"],
        "linhas": resultado["linhas"], "classes": resultado["classes"],
        "relatorios": resultado["relatorios"], "tecnologias": resultado["tecnologias"],
        **{chave: resultado[chave] for chave in CHAVES_CONTAGENS_EXTRAS},
    }
    estado.ajustar_tecnologias(chave)
    estado.nomes["clientes"].setdefault(hash_do_cliente, cliente)
    estado.nomes["demandas"][chave] = {"cliente": cliente, "demanda": demanda,
                                       "caminho": str(pasta)}


def _subpastas(pasta: Path) -> list[Path]:
    return sorted(p for p in Path(pasta).iterdir() if p.is_dir())


def _descarte(fonte: str, caminho: Path, motivo: str) -> dict:
    return {"fonte": fonte, "caminho": str(caminho), "motivo": motivo}


def descobrir_clientes(raiz: Path):
    """Cliente > pasta de customização > demanda. Devolve ([(cliente, pasta)], descartes)."""
    demandas, descartes = [], []
    for pasta_cliente in _subpastas(raiz):
        nome = pasta_cliente.name
        if nome.startswith(".") or normalizar(nome) in PASTAS_IGNORADAS_CLIENTES:
            continue
        achadas, motivos = _demandas_do_cliente(pasta_cliente)
        demandas += [(nome, pasta) for pasta in achadas]
        descartes += [_descarte("clientes", caminho, motivo) for caminho, motivo in motivos]
    return demandas, descartes


def _demandas_do_cliente(pasta_cliente: Path):
    subpastas = _subpastas(pasta_cliente)
    if not subpastas:
        return [], [(pasta_cliente, "cliente sem subpasta")]
    customizacoes = [p for p in subpastas if normalizar(p.name) in PASTAS_CUSTOMIZACAO]
    if not customizacoes:
        return [], [(pasta_cliente, "cliente sem pasta de customização ou de demanda")]
    achadas, motivos = [], []
    for customizacao in customizacoes:
        for demanda in _subpastas(customizacao):
            if nome_excluido(demanda.name):
                motivos.append((demanda, "pasta de backup ou versão antiga"))
            else:
                achadas.append(demanda)
    return achadas, motivos


def _descobrir_por_separador(raiz: Path, fonte: str, ignoradas: set):
    separador = SEPARADOR_CLIENTE_DEMANDA[fonte]
    demandas, descartes = [], []
    for pasta in _subpastas(raiz):
        normalizado = normalizar(pasta.name)
        if normalizado == PASTA_OUTRA_FONTE:
            continue
        motivo = _motivo_de_ignorar(pasta, normalizado, ignoradas, separador)
        if motivo:
            descartes.append(_descarte(fonte, pasta, motivo))
        else:
            demandas.append((pasta.name.split(separador, 1)[0], pasta))
    return demandas, descartes


def _motivo_de_ignorar(pasta: Path, normalizado: str, ignoradas: set, separador: str):
    if nome_excluido(pasta.name):
        return "pasta de backup, cópia ou saída de build"
    if normalizado in PASTAS_DE_ESTUDO:
        return "pasta de estudo/curso"
    if normalizado in ignoradas:
        return "pasta ignorada pela regra da fonte"
    if separador not in pasta.name:
        return f"fora do padrão cliente{separador}demanda (use add com --cliente)"
    return None


def descobrir_devcenter(raiz: Path):
    return _descobrir_por_separador(raiz, "devcenter", PASTAS_IGNORADAS_DEVCENTER)


def descobrir_ideaprojects(raiz: Path):
    return _descobrir_por_separador(raiz, "ideaprojects", set())


def _motivo_de_ignorar_delivery(nome: str) -> str | None:
    if nome_excluido(nome):
        return "pasta de backup, cópia ou saída de build"
    normalizado = normalizar(nome)
    for trecho, motivo in TRECHOS_IGNORADOS_DELIVERY.items():
        if trecho in normalizado:
            return motivo
    return None


def _motivo_de_nao_ser_demanda(nome: str) -> str | None:
    normalizado = normalizar(nome)
    if normalizado in PLACEHOLDERS_DELIVERY:
        return "pasta de exemplo do modelo (nomeDemanda)"
    if normalizado in PASTAS_GENERICAS_DELIVERY:
        return "pasta compartilhada genérica, não é demanda"
    return _motivo_de_ignorar_delivery(nome)


def _tem_filho(pasta: Path, nomes_normalizados: set) -> bool:
    return any(normalizar(p.name) in nomes_normalizados for p in _subpastas(pasta))


def _demandas_por_categoria(projeto: Path):
    """Agrupa pelo nome normalizado as subpastas de Java (pacote) e das categorias."""
    grupos, nomes, motivos = defaultdict(list), {}, []
    candidatas = []
    for categoria in _subpastas(projeto):
        normalizada = normalizar(categoria.name)
        if normalizada == PASTA_JAVA_DELIVERY:
            candidatas += _demandas_de_pacotes_java(categoria)
        elif normalizada in PASTAS_CATEGORIA_DELIVERY:
            candidatas += _subpastas(categoria)
    for pasta in candidatas:
        motivo = _motivo_de_nao_ser_demanda(pasta.name)
        if motivo:
            motivos.append((pasta, motivo))
            continue
        chave = normalizar(pasta.name)
        grupos[chave].append(pasta)
        nomes.setdefault(chave, pasta.name)
    return [(nomes[c], pastas[0], tuple(pastas[1:])) for c, pastas in grupos.items()], motivos


def _demandas_de_pacotes_java(pasta_java: Path) -> list[Path]:
    atual = [pasta_java]
    for nivel in NIVEL_PACOTE_JAVA_DELIVERY:
        atual = [p for pai in atual for p in _subpastas(pai) if normalizar(p.name) == nivel]
    for _ in range(2):
        atual = [p for pai in atual for p in _subpastas(pai)]
    return [p for pai in atual for p in _subpastas(pai)]


def _demandas_na_raiz(projeto: Path):
    achadas, motivos = [], []
    for pasta in _subpastas(projeto):
        if pasta.name.startswith(".") or normalizar(pasta.name) in PASTAS_INFRAESTRUTURA_DELIVERY:
            continue
        motivo = _motivo_de_ignorar_delivery(pasta.name)
        if motivo:
            motivos.append((pasta, motivo))
        else:
            achadas.append((pasta.name, pasta, ()))
    return achadas, motivos


def _demanda_unica(nome: str, projeto: Path):
    cliente, _, demanda = nome.partition("-")
    return cliente, projeto, demanda or nome, ()


def _demandas_do_projeto_delivery(projeto: Path):
    """Devolve ([(cliente, pasta, demanda, extras)], [(caminho, motivo)])."""
    nome = projeto.name
    if _tem_filho(projeto, MARCADORES_ADDON):
        return [_demanda_unica(nome, projeto)], []
    if _tem_filho(projeto, PASTAS_CATEGORIA_DELIVERY | {PASTA_JAVA_DELIVERY}):
        achadas, motivos = _demandas_por_categoria(projeto)
    elif _tem_filho(projeto, MARCADOR_FRACO_DEMANDA_UNICA):
        return [_demanda_unica(nome, projeto)], []
    else:
        achadas, motivos = _demandas_na_raiz(projeto)
    cliente = re.sub(rf"-?{SUFIXO_PROJETO_DELIVERY}$", "", nome, flags=re.IGNORECASE)
    return [(cliente, pasta, demanda, extras) for demanda, pasta, extras in achadas], motivos


def _demandas_de_extensoes(pasta_extensoes: Path):
    """Extensões > cliente > demanda (cada demanda é um projeto de demanda única)."""
    achadas, motivos = [], []
    for cliente in _subpastas(pasta_extensoes):
        motivo = _motivo_de_ignorar_delivery(cliente.name)
        if motivo or normalizar(cliente.name) in PASTAS_INFRAESTRUTURA_DELIVERY:
            motivos.append((cliente, motivo or "infraestrutura do servidor, não é cliente"))
            continue
        if _tem_filho(cliente, MARCADORES_ADDON):
            achadas.append(_demanda_unica(cliente.name, cliente))
            continue
        for demanda in _subpastas(cliente):
            motivo_demanda = _motivo_de_ignorar_delivery(demanda.name)
            if normalizar(demanda.name).endswith(SUFIXO_PROJETO_DELIVERY):
                motivos.append((demanda, "projeto duplicado (já é uma pasta de primeiro nível)"))
            elif motivo_demanda:
                motivos.append((demanda, motivo_demanda))
            else:
                achadas.append((cliente.name, demanda, demanda.name, ()))
    return achadas, motivos


def descobrir_deliveryservice(raiz: Path):
    """Projetos de cliente do setor. Devolve ([(cliente, pasta, demanda, extras)], descartes)."""
    demandas, descartes = [], []
    for projeto in _subpastas(raiz):
        if projeto.name.startswith("."):
            continue
        if normalizar(projeto.name).startswith("extens"):
            achadas, motivos = _demandas_de_extensoes(projeto)
        elif (motivo := _motivo_de_ignorar_delivery(projeto.name)):
            achadas, motivos = [], [(projeto, motivo)]
        else:
            achadas, motivos = _demandas_do_projeto_delivery(projeto)
        demandas += achadas
        descartes += [_descarte("deliveryservice", caminho, motivo) for caminho, motivo in motivos]
    return demandas, descartes


DESCOBRIDORES = {"clientes": descobrir_clientes, "devcenter": descobrir_devcenter,
                 "ideaprojects": descobrir_ideaprojects,
                 "deliveryservice": descobrir_deliveryservice}


def _demanda_da_pasta(fonte: str, pasta: Path) -> str:
    separador = SEPARADOR_CLIENTE_DEMANDA.get(fonte)
    return pasta.name.split(separador, 1)[1] if separador else pasta.name


def lote(estado: Estado, fonte: str, raiz: Path) -> Counter:
    """Carga histórica única de uma fonte. Devolve contagem por status."""
    demandas, descartes = DESCOBRIDORES[fonte](Path(raiz))
    for descarte in descartes:
        estado.registrar_descarte(descarte["fonte"], descarte["caminho"], descarte["motivo"])
    contagem = Counter(descartada=len(descartes))
    for cliente, pasta, *detalhe in demandas:
        demanda, extras = detalhe or (_demanda_da_pasta(fonte, pasta), ())
        contagem[incluir(estado, cliente, demanda, pasta, fonte, extras)] += 1
    return contagem


def _totais(ledger: dict) -> dict:
    registros = ledger["demandas"].values()
    return {
        "clientes": len({r["cliente"] for r in registros}),
        "demandas": len(ledger["demandas"]),
        "classesJava": sum(r["classes"] for r in registros),
        "relatorios": sum(r["relatorios"] for r in registros),
        **{chave: sum(r.get(chave, 0) for r in registros) for chave in CHAVES_CONTAGENS_EXTRAS},
    }


def _stack_pares(ledger: dict) -> list[tuple[str, int]]:
    contagem = Counter(t for r in ledger["demandas"].values() for t in r["tecnologias"])
    return sorted(contagem.items(), key=lambda item: (-item[1], item[0]))


def _stack(ledger: dict) -> dict:
    return {"tecnologias": [{"tecnologia": t, "demandas": n} for t, n in _stack_pares(ledger)]}


def gerar(estado: Estado, pasta_saida: Path) -> None:
    pasta_saida = Path(pasta_saida)
    _gravar_json(pasta_saida / "stats.json", _totais(estado.ledger))
    pasta_saida.joinpath("stack.json").write_text(
        json.dumps(_stack(estado.ledger), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def _possiveis_duplicatas(estado: Estado) -> list[tuple[str, str, str]]:
    por_cliente = defaultdict(list)
    for chave, info in estado.nomes["demandas"].items():
        if chave in estado.ledger["demandas"]:
            por_cliente[estado.ledger["demandas"][chave]["cliente"]].append(
                (normalizar(info["demanda"]), info["cliente"], info["demanda"]))
    pares = []
    for itens in por_cliente.values():
        for i, (norm_a, cliente, nome_a) in enumerate(itens):
            for norm_b, _, nome_b in itens[i + 1:]:
                menor, maior = sorted((norm_a, norm_b), key=len)
                if len(menor) >= TAMANHO_MINIMO_DUPLICATA and menor in maior:
                    pares.append((cliente, nome_a, nome_b))
    return pares


def _clientes_parecidos(estado: Estado) -> list[tuple[str, str]]:
    nomes = sorted(estado.nomes["clientes"].values(), key=lambda n: len(normalizar(n)))
    pares = []
    for i, curto in enumerate(nomes):
        for longo in nomes[i + 1:]:
            n_curto, n_longo = normalizar(curto), normalizar(longo)
            if (len(n_curto) >= TAMANHO_MINIMO_PREFIXO_CLIENTE and n_curto != n_longo
                    and n_longo.startswith(n_curto)):
                pares.append((curto, longo))
    return pares


def montar_relatorio(estado: Estado) -> str:
    """Relatório LOCAL (contém nomes): nunca commitar."""
    totais = _totais(estado.ledger)
    por_fonte = Counter(r["fonte"] for r in estado.ledger["demandas"].values())
    saida = ["# Relatório de convergência (LOCAL, contém nomes, não commitar)", "",
             f"Clientes: {totais['clientes']} | Demandas: {totais['demandas']} | "
             f"Classes Java: {totais['classesJava']} | Relatórios: {totais['relatorios']} | "
             f"HTML/JSP: {totais['arquivosHtml']} | JS: {totais['arquivosJs']} | "
             f"Dashboards: {totais['dashboards']}",
             f"Procedures: {totais['procedures']} | Funções: {totais['funcoes']} | "
             f"Triggers: {totais['triggers']} | Views: {totais['views']}",
             f"Demandas por fonte: {dict(por_fonte)}",
             ""]
    saida += _secao_incluidas(estado) + _secao_descartes(estado)
    saida += _secao_duplicatas(estado) + _secao_conteudo_repetido(estado) + _secao_stack(estado)
    return "\n".join(saida) + "\n"


def _secao_incluidas(estado: Estado) -> list[str]:
    saida = ["## Demandas incluídas", "",
             "| cliente | demanda | fonte | classes | html | js | relatórios | dashboards | procs "
             "| funções | triggers | views | linhas sql |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    linhas = []
    for chave, reg in estado.ledger["demandas"].items():
        nome = estado.nomes["demandas"].get(chave, {"cliente": "?", "demanda": "?"})
        valores = [reg["classes"], reg["arquivosHtml"], reg["arquivosJs"], reg["relatorios"],
                   reg.get("dashboards", 0), *(reg[c] for c in CHAVES_OBJETOS_SQL), reg["linhas"]["sql"]]
        linhas.append((nome["cliente"].lower(), nome["demanda"].lower(),
                       f"| {nome['cliente']} | {nome['demanda']} | {reg['fonte']} | "
                       + " | ".join(map(str, valores)) + " |"))
    return saida + [texto for _, _, texto in sorted(linhas)] + [""]


def _secao_descartes(estado: Estado) -> list[str]:
    por_motivo = defaultdict(list)
    for descarte in estado.descartes:
        por_motivo[descarte["motivo"]].append(f"{descarte['fonte']}: {descarte['caminho']}")
    saida = ["## Descartados, por motivo", ""]
    for motivo, itens in sorted(por_motivo.items()):
        saida += [f"### {motivo} ({len(itens)})"] + [f"- {item}" for item in sorted(itens)] + [""]
    return saida


def _secao_duplicatas(estado: Estado) -> list[str]:
    saida = ["## Demandas com possíveis duplicatas (revisar)", "",
             "Mesmo cliente, nome de demanda contido no outro. Nada foi descartado automaticamente.",
             ""]
    saida += [f"- {c}: '{a}' ~ '{b}'" for c, a, b in sorted(_possiveis_duplicatas(estado))]
    saida += ["", "## Clientes possivelmente iguais (prefixo)",
              "", "Se forem o mesmo, crie dados/aliases.local.json: {\"curto\": \"longo\"} (normalizados).",
              ""]
    saida += [f"- '{curto}' ~ '{longo}'" for curto, longo in sorted(_clientes_parecidos(estado))]
    return saida + [""]


def _pastas_da_demanda(info: dict) -> list[Path]:
    return [Path(info["caminho"]), *map(Path, info.get("caminhos_extra", []))]


def duplicatas_por_conteudo(estado: Estado, fonte: str):
    """Demandas da fonte com arquivos idênticos aos de demandas de outras fontes.

    Devolve [(info da fonte, fonte do par, info do par, compartilhados, menor total)], sem fundir."""
    hashes = {}
    for chave, registro in estado.ledger["demandas"].items():
        info = estado.nomes["demandas"].get(chave)
        if info and Path(info["caminho"]).exists():
            hashes[chave] = hashes_de_codigo(*_pastas_da_demanda(info))
    pares = []
    for chave, registro in estado.ledger["demandas"].items():
        if registro["fonte"] != fonte or chave not in hashes:
            continue
        for outra, outro_registro in estado.ledger["demandas"].items():
            if outro_registro["fonte"] == fonte or outra not in hashes:
                continue
            comum = len(hashes[chave] & hashes[outra])
            menor = min(len(hashes[chave]), len(hashes[outra]))
            if comum and comum / menor >= FRACAO_MINIMA_CONTEUDO_COMUM:
                pares.append((estado.nomes["demandas"][chave], outro_registro["fonte"],
                              estado.nomes["demandas"][outra], comum, menor))
    return sorted(pares, key=lambda p: (-p[3] / p[4], p[0]["cliente"].lower(), p[0]["demanda"]))


def _secao_conteudo_repetido(estado: Estado) -> list[str]:
    saida = ["## Delivery Service com arquivos idênticos a outra fonte (revisar)", "",
             "Nada foi fundido. Funda com aliases-demandas.local.json se for a mesma demanda.", ""]
    for info, fonte_par, par, comum, menor in duplicatas_por_conteudo(estado, "deliveryservice"):
        saida.append(f"- {info['cliente']} / {info['demanda']} ~ {par['cliente']} / "
                     f"{par['demanda']} ({fonte_par}): {comum} de {menor} arquivos idênticos")
    return saida + [""]


def _secao_stack(estado: Estado) -> list[str]:
    saida = ["## Stack detectada (tecnologia: nº de demandas)", ""]
    return saida + [f"- {tec}: {n}" for tec, n in _stack_pares(estado.ledger)]


def escrever_relatorio(estado: Estado) -> Path:
    caminho = estado.pasta / ARQUIVO_RELATORIO
    caminho.write_text(montar_relatorio(estado), encoding="utf-8")
    return caminho


def _criar_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Apuração incremental do portfólio")
    sub = parser.add_subparsers(dest="comando", required=True)
    fontes = sorted(PRIORIDADE_FONTE)
    p_lote = sub.add_parser("lote", help="carga histórica única de uma fonte")
    p_lote.add_argument("pasta", type=Path)
    p_lote.add_argument("--fonte", choices=fontes, required=True)
    p_add = sub.add_parser("add", help="inclui ou atualiza uma demanda")
    p_add.add_argument("pasta", type=Path)
    p_add.add_argument("--cliente", required=True)
    p_add.add_argument("--demanda", help="padrão: nome da pasta")
    p_add.add_argument("--fonte", choices=fontes, default="clientes")
    sub.add_parser("gerar", help="ledger -> site/src/data/stats.json e stack.json")
    sub.add_parser("relatorio", help="regera o relatório local de convergência")
    p_fila = sub.add_parser("fila", help="lista a fila de demandas com trabalho recente")
    grupo_fila = p_fila.add_mutually_exclusive_group()
    grupo_fila.add_argument("--registrar", metavar="PASTA", help="enfileira a demanda da pasta")
    grupo_fila.add_argument("--remover", metavar="PASTA", help="descarta a entrada da fila")
    p_publicar = sub.add_parser("publicar", help="simula ou confirma a publicação dos números")
    grupo_modo = p_publicar.add_mutually_exclusive_group(required=True)
    grupo_modo.add_argument("--simular", action="store_true", help="mostra o delta sem gravar")
    grupo_modo.add_argument("--confirmar", action="store_true",
                            help="grava, gera, faz commit e push")
    p_publicar.add_argument("pastas", nargs="*", type=Path, help="padrão: toda a fila")
    return parser


def main(argv=None) -> None:
    args = _criar_parser().parse_args(argv)
    if args.comando in ("fila", "publicar"):
        import publicar  # importação tardia: publicar importa este módulo
        publicar.executar(args)
        return
    estado = Estado(PASTA_DADOS)
    if args.comando == "lote":
        print("lote:", dict(lote(estado, args.fonte, args.pasta)))
    elif args.comando == "add":
        demanda = args.demanda or args.pasta.name
        print("add:", incluir(estado, args.cliente, demanda, args.pasta, args.fonte))
    elif args.comando == "gerar":
        estado.salvar()
        gerar(estado, PASTA_SAIDA_SITE)
        print("gerado em", PASTA_SAIDA_SITE)
        return
    estado.salvar()
    print("relatório local:", escrever_relatorio(estado))


if __name__ == "__main__":
    main()
