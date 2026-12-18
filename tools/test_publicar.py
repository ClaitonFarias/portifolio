import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import apurar
import publicar
from test_apurar import escrever

CLASSE = "package br.com.x;\npublic class {nome} {{\n  int a;\n}}\n"


def git(pasta: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(pasta), *args], check=True, capture_output=True,
                          text=True, encoding="utf-8").stdout


class BaseTemporaria(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.raizes = {
            "clientes": self.base / "Clientes", "deliveryservice": self.base / "Delivery Service",
            "devcenter": self.base / "DevCenter",
            "ideaprojects": self.base / "DevCenter" / "IdeaProjects-master"}
        self.dados = self.base / "dados"
        self.dados.mkdir()
        self.fila = self.dados / publicar.ARQUIVO_FILA

    def tearDown(self):
        self.tmp.cleanup()

    def demanda_clientes(self, demanda="Pedido", cliente="Alfa") -> Path:
        return self.raizes["clientes"] / cliente / "Personalizações" / demanda

    def estado(self) -> apurar.Estado:
        return apurar.Estado(self.dados)


class TesteInferencia(BaseTemporaria):
    def inferir(self, caminho):
        return publicar.inferir_entrada(caminho, self.raizes)

    def test_clientes(self):
        arquivo = escrever(self.demanda_clientes(), "src/A.java", "class A {}")
        e = self.inferir(arquivo)
        self.assertEqual((e["fonte"], e["cliente"], e["demanda"]), ("clientes", "Alfa", "Pedido"))
        self.assertEqual(Path(e["pasta"]), self.demanda_clientes())

    def test_devcenter_e_ideaprojects(self):
        dev = escrever(self.raizes["devcenter"], "Alfa-Pedido/A.java", "class A {}").parent
        idea = escrever(self.raizes["ideaprojects"], "Beta_Frete/B.java", "class B {}").parent
        self.assertEqual(self.inferir(dev / "A.java")["fonte"], "devcenter")
        e = self.inferir(idea / "B.java")
        self.assertEqual((e["fonte"], e["cliente"], e["demanda"]), ("ideaprojects", "Beta", "Frete"))

    def test_delivery_service_com_extras(self):
        projeto = self.raizes["deliveryservice"] / "gama-customizacoes"
        escrever(projeto, "Java/src/br/com/emp/prod/pesagem/A.java", "class A {}")
        tela = escrever(projeto, "Telas Adicionais/pesagem/t.xml", "<a/>")
        e = self.inferir(tela)
        self.assertEqual((e["fonte"], e["cliente"], e["demanda"]), ("deliveryservice", "gama", "pesagem"))
        self.assertTrue(e["pasta"].endswith("pesagem"))
        self.assertEqual(len(e["extras"]), 1)

    def test_nao_inferivel_vira_indefinido(self):
        solto = escrever(self.raizes["clientes"], "Alfa/leia-me.txt", "x")
        e = self.inferir(solto)
        self.assertEqual(e["cliente"], publicar.INDEFINIDO)
        self.assertEqual(Path(e["pasta"]), self.raizes["clientes"] / "Alfa")

    def test_fora_das_raizes_e_backup_e_git_sao_ignorados(self):
        fora = escrever(self.base, "outro/A.java", "class A {}")
        backup = escrever(self.demanda_clientes(), "old/A.java", "class A {}")
        git_interno = escrever(self.demanda_clientes(), ".git/x.java", "class A {}")
        for caminho in (fora, backup, git_interno):
            self.assertIsNone(self.inferir(caminho), caminho)


class TesteFila(BaseTemporaria):
    def test_registrar_e_idempotente_por_pasta(self):
        a = escrever(self.demanda_clientes(), "src/A.java", "class A {}")
        b = escrever(self.demanda_clientes(), "src/B.java", "class B {}")
        publicar.registrar(a, self.dados, self.raizes)
        publicar.registrar(b, self.dados, self.raizes)
        self.assertEqual(len(publicar.listar_fila(self.fila)), 1)

    def test_caminho_fora_nao_gera_entrada(self):
        self.assertIsNone(publicar.registrar(self.base / "x.java", self.dados, self.raizes))
        self.assertEqual(publicar.listar_fila(self.fila), [])

    def test_remover_entrada(self):
        arquivo = escrever(self.demanda_clientes(), "A.java", "class A {}")
        publicar.registrar(arquivo, self.dados, self.raizes)
        self.assertTrue(publicar.remover_da_fila(self.fila, self.demanda_clientes()))
        self.assertFalse(publicar.remover_da_fila(self.fila, self.demanda_clientes()))
        self.assertEqual(publicar.listar_fila(self.fila), [])


class TesteSimulacao(BaseTemporaria):
    def simular(self, estado=None, caminho=None):
        entrada = publicar.inferir_entrada(caminho or self.demanda_clientes(), self.raizes)
        return publicar.simular(estado or self.estado(), [entrada], self.dados)

    def delta(self, resultado):
        return resultado["itens"][0]["delta"]

    def test_demanda_nova_conta_tudo(self):
        escrever(self.demanda_clientes(), "A.java", CLASSE.format(nome="A"))
        resultado = self.simular()
        item = resultado["itens"][0]
        self.assertTrue(item["nova"])
        self.assertEqual(item["status"], "incluida")
        self.assertEqual(item["delta"]["classesJava"], 1)
        self.assertEqual(item["delta"]["demandas"], 1)
        self.assertEqual(resultado["totaisAntes"]["classesJava"], 0)
        self.assertEqual(resultado["totaisDepois"]["classesJava"], 1)

    def test_simular_nao_altera_o_estado(self):
        escrever(self.demanda_clientes(), "A.java", CLASSE.format(nome="A"))
        estado = self.estado()
        self.simular(estado)
        self.assertEqual(estado.ledger["demandas"], {})

    def test_demanda_existente_so_traz_o_acrescimo(self):
        escrever(self.demanda_clientes(), "A.java", CLASSE.format(nome="A"))
        estado = self.estado()
        apurar.incluir(estado, "Alfa", "Pedido", self.demanda_clientes(), "clientes")
        escrever(self.demanda_clientes(), "B.java", CLASSE.format(nome="B"))
        item = self.simular(estado)["itens"][0]
        self.assertFalse(item["nova"])
        self.assertEqual(item["status"], "atualizada")
        self.assertEqual(item["delta"]["classesJava"], 1)
        self.assertNotIn("demandas", item["delta"])

    def test_classes_de_teste_e_geradas_nao_entram_no_delta(self):
        escrever(self.demanda_clientes(), "A.java", CLASSE.format(nome="A"))
        escrever(self.demanda_clientes(), "test/ATest.java", CLASSE.format(nome="ATest"))
        escrever(self.demanda_clientes(), "generated/G.java", CLASSE.format(nome="G"))
        self.assertEqual(self.delta(self.simular())["classesJava"], 1)

    def test_cada_tipo_de_arquivo_aparece_no_delta(self):
        d = self.demanda_clientes()
        escrever(d, "A.java", CLASSE.format(nome="A"))
        escrever(d, "p.html", "<p>a</p>")
        escrever(d, "p.jsp", "<p>b</p>")
        escrever(d, "a.js", "var a = 1;")
        escrever(d, "r.jrxml", "<jasperReport/>")
        escrever(d, "o.sql", "create procedure p_um as begin null; end;\n"
                             "create function f_um return number is begin return 1; end;\n"
                             "create trigger t_um before insert on x begin null; end;\n"
                             "create view v_um as select 1 from dual;")
        escrever(d, "Dash/painel.xml", "<dash/>")
        escrever(d, "cfg.xml", "<cfg/>")
        delta = self.delta(self.simular())
        esperado = {"classesJava": 1, "arquivosHtml": 2, "arquivosJs": 1, "relatorios": 1,
                    "procedures": 1, "funcoes": 1, "triggers": 1, "views": 1, "dashboards": 1}
        for chave, valor in esperado.items():
            self.assertEqual(delta[chave], valor, chave)
        self.assertGreaterEqual(delta["linhas.xml"], 2)

    def test_tecnologia_nova_da_stack(self):
        escrever(self.demanda_clientes(), "A.java",
                 "import com.google.gson.Gson;\npublic class A {}\n")
        item = self.simular()["itens"][0]
        self.assertIn("Gson", item["tecnologiasNovas"])

    def test_aviso_de_autoria_sem_repositorio_e_sem_commit_do_usuario(self):
        escrever(self.demanda_clientes(), "A.java", CLASSE.format(nome="A"))
        avisos = self.simular()["itens"][0]["avisos"]
        self.assertTrue(any("autoria" in a.lower() for a in avisos))

    def test_sem_aviso_quando_ha_commit_do_usuario(self):
        escrever(self.demanda_clientes(), "A.java", CLASSE.format(nome="A"))
        repo = self.demanda_clientes()
        git(repo, "init", "-q")
        git(repo, "config", "user.email", "dev@exemplo.com")
        git(repo, "config", "user.name", "Dev")
        git(repo, "add", ".")
        git(repo, "commit", "-qm", "x")
        (self.dados / publicar.ARQUIVO_AUTORES).write_text(json.dumps(["dev@exemplo.com"]))
        avisos = self.simular()["itens"][0]["avisos"]
        self.assertFalse(any("autoria" in a.lower() for a in avisos))

    def test_aviso_de_duplicata_por_conteudo_e_pacote(self):
        escrever(self.demanda_clientes("Original"), "A.java", CLASSE.format(nome="A"))
        estado = self.estado()
        apurar.incluir(estado, "Alfa", "Original", self.demanda_clientes("Original"), "clientes")
        escrever(self.demanda_clientes("Copiada"), "B.java", CLASSE.format(nome="A"))
        avisos = self.simular(estado, self.demanda_clientes("Copiada"))["itens"][0]["avisos"]
        self.assertTrue(any("duplicata" in a.lower() for a in avisos), avisos)

    def test_cliente_indefinido_nao_e_simulado_e_avisa(self):
        solto = escrever(self.raizes["clientes"], "Alfa/leia-me.txt", "x")
        item = self.simular(caminho=solto)["itens"][0]
        self.assertEqual(item["status"], publicar.INDEFINIDO)
        self.assertTrue(any("indefinido" in a.lower() for a in item["avisos"]))

    def test_formatacao_mostra_delta_e_totais(self):
        escrever(self.demanda_clientes(), "A.java", CLASSE.format(nome="A"))
        texto = publicar.formatar_simulacao(self.simular())
        self.assertIn("classesJava", texto)
        self.assertIn("+1", texto)
        self.assertIn("Alfa", texto)


class TesteConfirmacao(BaseTemporaria):
    def setUp(self):
        super().setUp()
        self.repo = self.base / "repo"
        self.remoto = self.base / "remoto.git"
        self.saida = self.repo / "site" / "src" / "data"
        subprocess.run(["git", "init", "-q", "--bare", str(self.remoto)], check=True)
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.email", "pessoal@exemplo.com")
        git(self.repo, "config", "user.name", "Pessoal")
        git(self.repo, "config", "core.autocrlf", "false")
        escrever(self.saida, "stats.json", "{}\n")
        escrever(self.saida, "stack.json", "{}\n")
        escrever(self.repo, "outro.txt", "x\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "inicial")
        git(self.repo, "remote", "add", "origin", str(self.remoto))
        git(self.repo, "push", "-q", "-u", "origin", "main")
        self.backup = self.base / "backup"
        escrever(self.demanda_clientes(), "A.java", CLASSE.format(nome="A"))
        self.entrada = publicar.inferir_entrada(self.demanda_clientes(), self.raizes)
        publicar.enfileirar(self.fila, self.entrada)

    def confirmar(self, estado=None):
        return publicar.confirmar(estado or self.estado(), [self.entrada], self.repo, self.saida,
                                  self.backup, self.fila)

    def test_publica_com_mensagem_generica_e_so_os_dois_arquivos(self):
        resultado = self.confirmar()
        self.assertTrue(resultado["commit"])
        self.assertIsNone(resultado["erroPush"])
        self.assertEqual(git(self.repo, "log", "-1", "--format=%s").strip(),
                         "chore(dados): atualiza numeros do portfolio")
        arquivos = set(git(self.repo, "show", "--name-only", "--format=").split())
        self.assertEqual(arquivos, {"site/src/data/stats.json", "site/src/data/stack.json"})
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"),
                         git(self.remoto, "rev-parse", "main"))
        self.assertEqual(json.loads((self.saida / "stats.json").read_text())["classesJava"], 1)

    def test_grava_ledger_backup_e_limpa_a_fila(self):
        self.confirmar()
        self.assertEqual(len(apurar.Estado(self.dados).ledger["demandas"]), 1)
        copias = list(self.backup.glob("*/apuracao.json"))
        self.assertEqual(len(copias), 1)
        self.assertEqual(publicar.listar_fila(self.fila), [])

    def test_sem_diferenca_nos_numeros_nao_commita(self):
        self.confirmar()
        antes = git(self.repo, "rev-parse", "HEAD")
        resultado = self.confirmar()
        self.assertFalse(resultado["commit"])
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), antes)

    def test_aborta_se_outro_arquivo_esta_modificado(self):
        escrever(self.repo, "outro.txt", "mudou\n")
        with self.assertRaises(publicar.PublicacaoAbortada) as erro:
            self.confirmar()
        self.assertIn("outro.txt", str(erro.exception))
        self.assertEqual(self.estado().ledger["demandas"], {})
        self.assertEqual(len(publicar.listar_fila(self.fila)), 1)

    def test_aborta_se_ha_arquivo_em_stage(self):
        escrever(self.repo, "novo.txt", "n\n")
        git(self.repo, "add", "novo.txt")
        with self.assertRaises(publicar.PublicacaoAbortada) as erro:
            self.confirmar()
        self.assertIn("novo.txt", str(erro.exception))

    def test_aborta_em_vazamento_de_nome_e_restaura_os_arquivos(self):
        (self.dados / apurar.ARQUIVO_OVERRIDES_STACK).write_text(
            json.dumps({"Alfa|Pedido": {"adicionar": ["Alfa Industrial"]}}))
        estado = apurar.Estado(self.dados)
        antes = git(self.repo, "rev-parse", "HEAD")
        with self.assertRaises(publicar.PublicacaoAbortada) as erro:
            self.confirmar(estado)
        self.assertIn("vazamento", str(erro.exception).lower())
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), antes)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_push_falho_mantem_o_commit_local(self):
        git(self.repo, "remote", "set-url", "origin", str(self.base / "inexistente.git"))
        resultado = self.confirmar()
        self.assertTrue(resultado["commit"])
        self.assertTrue(resultado["erroPush"])
        self.assertEqual(git(self.repo, "log", "-1", "--format=%s").strip(),
                         "chore(dados): atualiza numeros do portfolio")
        self.assertEqual(publicar.listar_fila(self.fila), [])

    def test_entrada_indefinida_fica_na_fila(self):
        solto = escrever(self.raizes["clientes"], "Alfa/leia-me.txt", "x")
        indefinida = publicar.inferir_entrada(solto, self.raizes)
        publicar.enfileirar(self.fila, indefinida)
        publicar.confirmar(self.estado(), [self.entrada, indefinida], self.repo, self.saida,
                           self.backup, self.fila)
        restantes = publicar.listar_fila(self.fila)
        self.assertEqual([e["cliente"] for e in restantes], [publicar.INDEFINIDO])


class TesteVazamento(unittest.TestCase):
    def test_termos_vem_dos_arquivos_locais_e_ignoram_tecnologias(self):
        with tempfile.TemporaryDirectory() as tmp:
            dados = Path(tmp)
            (dados / "nomes.local.json").write_text(json.dumps(
                {"clientes": {"h": "Cliente Exemplo"},
                 "demandas": {"k": {"cliente": "Cliente Exemplo", "demanda": "Rotina Secreta",
                                    "caminho": "C:/x/y"}}}))
            (dados / apurar.ARQUIVO_OVERRIDES_STACK).write_text(
                json.dumps({"A|B": {"adicionar": ["Addon Studio"]}}))
            termos = publicar.termos_sensiveis(dados)
        self.assertIn("Cliente Exemplo", termos)
        self.assertIn("Rotina Secreta", termos)
        self.assertNotIn("Addon Studio", termos)

    def test_detecta_termo_sem_acento_e_sem_caixa(self):
        self.assertEqual(publicar.achar_vazamentos('+ "Ação Gama": 1', ["acao gama"]), ["acao gama"])
        self.assertEqual(publicar.achar_vazamentos('+ "classesJava": 1', ["acao gama"]), [])


if __name__ == "__main__":
    unittest.main()
