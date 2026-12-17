import json
import tempfile
import unittest
from pathlib import Path

import apurar


def escrever(base: Path, relativo: str, conteudo: str = "") -> Path:
    caminho = base / relativo
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(conteudo, encoding="utf-8")
    return caminho


class TesteNormalizacao(unittest.TestCase):
    def test_remove_acento_caixa_e_separadores(self):
        self.assertEqual(apurar.normalizar("Ação Pedido-Nova_X"), "acaopedidonovax")

    def test_remove_sufixos_de_versao_e_copia(self):
        self.assertEqual(apurar.normalizar("EmitirNotaV2"), "emitirnota")
        self.assertEqual(apurar.normalizar("Cadastro v2"), "cadastro")
        self.assertEqual(apurar.normalizar("Frete - Copia"), "frete")

    def test_chave_e_estavel_e_ignora_formatacao(self):
        a = apurar.chave_demanda("Empresa Exemplo", "Alterar Descrição")
        b = apurar.chave_demanda("EmpresaExemplo", "alterar_descricao v2")
        self.assertEqual(a, b)
        self.assertEqual(len(a), 40)

    def test_alias_unifica_clientes(self):
        a = apurar.hash_cliente("Alfa", {"alfa": "alfaservicos"})
        b = apurar.hash_cliente("Alfa Serviços", {})
        self.assertEqual(a, b)


class TesteExclusao(unittest.TestCase):
    def test_nomes_de_backup_sao_excluidos(self):
        for nome in ["old", "Backup", "src_bkp", "Foo - Copia", "antigo", "x.bak", "Copy of a",
                     ".git", "node_modules", "target", "out", "build", "jars", "libs"]:
            self.assertTrue(apurar.nome_excluido(nome), nome)

    def test_nomes_normais_nao_sao_excluidos(self):
        for nome in ["src", "Pedido", "holder", "outbound", "builder"]:
            self.assertFalse(apurar.nome_excluido(nome), nome)


class TesteVarredura(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_conta_linhas_uteis_ignorando_brancas_e_comentarios(self):
        escrever(self.base, "A.java", "// c\n\n/* b\n b */\nclass A {\n  int x; // ok\n}\n")
        escrever(self.base, "q.sql", "-- c\nselect 1\n/* x */\n\nfrom dual\n")
        r = apurar.varrer_demanda(self.base)
        self.assertEqual(r["linhas"]["java"], 3)
        self.assertEqual(r["linhas"]["sql"], 2)

    def test_conta_classes_interfaces_enums(self):
        escrever(self.base, "A.java",
                 "public class A {}\ninterface B {}\npublic enum C {A}\n"
                 "// class Falsa {}\n/* class Outra {} */\nabstract class D {}\n")
        self.assertEqual(apurar.varrer_demanda(self.base)["classes"], 4)

    def test_exclui_backup_e_pastas_de_build(self):
        escrever(self.base, "src/A.java", "class A {}\n")
        escrever(self.base, "old/B.java", "class B {}\n")
        escrever(self.base, "bkp/C.java", "class C {}\n")
        escrever(self.base, "target/D.java", "class D {}\n")
        escrever(self.base, "E - Copia.java", "class E {}\n")
        r = apurar.varrer_demanda(self.base)
        self.assertEqual(r["classes"], 1)

    def test_dedup_por_hash_de_conteudo(self):
        escrever(self.base, "A.java", "class A {}\n")
        escrever(self.base, "src/Outro.java", "class A {}\n")
        r = apurar.varrer_demanda(self.base)
        self.assertEqual(r["classes"], 1)
        self.assertEqual(r["linhas"]["java"], 1)

    def test_separa_html_jsp_xml_jrxml_e_conta_relatorios(self):
        escrever(self.base, "a.html", "<!-- c -->\n<p/>\n")
        escrever(self.base, "b.jsp", "<%-- c --%>\n<p/>\n<b/>\n")
        escrever(self.base, "d.xml", "<a>\n</a>\n")
        escrever(self.base, "r1.jrxml", "<r>\n</r>\n")
        escrever(self.base, "r2.jrxml", "<r>\n<x/>\n</r>\n")
        r = apurar.varrer_demanda(self.base)
        self.assertEqual(r["linhas"]["html"], 3)
        self.assertEqual(r["linhas"]["xml"], 2)
        self.assertEqual(r["linhas"]["jrxml"], 5)
        self.assertEqual(r["relatorios"], 2)

    def test_pom_nao_infla_xml(self):
        escrever(self.base, "pom.xml", "<project>\n</project>\n")
        r = apurar.varrer_demanda(self.base)
        self.assertEqual(r["linhas"]["xml"], 0)
        self.assertIn("Maven", r["tecnologias"])


class TesteStack(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_detecta_imports_java(self):
        escrever(self.base, "A.java",
                 "import br.com.sankhya.jape.core.JapeSession;\n"
                 "import br.com.sankhya.studio.annotations.ActionButton;\n"
                 "import org.apache.poi.ss.usermodel.Workbook;\n"
                 "import com.google.gson.Gson;\n"
                 "import org.apache.http.client.HttpClient;\n"
                 "import net.sf.jasperreports.engine.JasperPrint;\n"
                 "class A { void f(){ NativeSql.getInt(\"x\"); } }\n")
        t = apurar.varrer_demanda(self.base)["tecnologias"]
        for esperado in ["JAPE", "NativeSql", "Addon Studio", "POI", "Gson", "HttpClient", "JasperReports"]:
            self.assertIn(esperado, t)

    def test_detecta_dialetos_sql(self):
        escrever(self.base, "o.sql", "select nvl(a,0) from dual;\n")
        escrever(self.base, "s.sql", "select isnull(a,0), getdate() from dbo.t\n")
        t = apurar.varrer_demanda(self.base)["tecnologias"]
        self.assertIn("Oracle PL/SQL", t)
        self.assertIn("SQL Server", t)

    def test_detecta_js_e_gradle(self):
        escrever(self.base, "a.js", "angular.module('x', []);\n$(document).ready(f);\n")
        escrever(self.base, "build.gradle", "apply plugin: 'java'\n")
        t = apurar.varrer_demanda(self.base)["tecnologias"]
        self.assertIn("AngularJS", t)
        self.assertIn("jQuery", t)
        self.assertIn("Gradle", t)

    def test_tecnologias_so_guardam_nome_de_tecnologia(self):
        escrever(self.base, "A.java", "import br.com.sankhya.jape.X;\n")
        t = apurar.varrer_demanda(self.base)["tecnologias"]
        self.assertEqual(t, sorted(t))


class TesteAddonStudio(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def tecnologias(self):
        return apurar.varrer_demanda(self.base)["tecnologias"]

    def test_pasta_datadictionary_ou_dbscripts_indica_addon(self):
        for pasta in ["src/main/resources/datadictionary", "dbscripts"]:
            with self.subTest(pasta=pasta):
                escrever(self.base, pasta + "/01.xml", "<a/>\n")
                self.assertIn("Addon Studio", self.tecnologias())
                (self.base / pasta / "01.xml").unlink()

    def test_datadictionary_dentro_de_build_nao_conta(self):
        escrever(self.base, "build/dist/datadictionary/01.xml", "<a/>\n")
        self.assertNotIn("Addon Studio", self.tecnologias())

    def test_import_do_studio_ou_devcenter_indica_addon(self):
        for importacao in ["br.com.sankhya.studio.annotations.Job",
                           "br.com.sankhya.devcenter.sankhyaw.services.boot.BotaoAcao"]:
            with self.subTest(importacao=importacao):
                escrever(self.base, "A.java", f"import {importacao};\nclass A {{}}\n")
                self.assertIn("Addon Studio", self.tecnologias())

    def test_anotacao_de_addon_com_import_sankhya_indica_addon(self):
        escrever(self.base, "A.java",
                 "import br.com.sankhya.extensions.actionbutton.ContextoAcao;\n"
                 "@ActionButton(name = \"x\")\nclass A {}\n")
        self.assertIn("Addon Studio", self.tecnologias())

    def test_anotacao_sem_import_sankhya_nao_conta(self):
        escrever(self.base, "A.java", "import org.quartz.Job;\n@Job\nclass A {}\n")
        self.assertNotIn("Addon Studio", self.tecnologias())

    def test_modulo_java_tradicional_nao_e_addon(self):
        escrever(self.base, "A.java",
                 "import br.com.sankhya.jape.core.JapeSession;\n"
                 "import br.com.sankhya.extensions.actionbutton.AcaoRotinaJava;\n"
                 "class A implements AcaoRotinaJava {}\n")
        self.assertNotIn("Addon Studio", self.tecnologias())

    def test_build_gradle_com_plugin_de_addon_indica_addon(self):
        for arquivo, conteudo in [
                ("build.gradle.kts", "apply<br.com.sankhya.devcenter.SankhyaPlugin>()\n"),
                ("build.gradle", "classpath 'br.com.sankhya.studio:plugin:1'\n"),
                ("build.gradle", "id 'sankhya-addon' version '1'\n")]:
            with self.subTest(conteudo=conteudo):
                escrever(self.base, arquivo, conteudo)
                t = self.tecnologias()
                self.assertIn("Addon Studio", t)
                self.assertIn("Gradle", t)
                (self.base / arquivo).unlink()

    def test_build_gradle_comum_nao_e_addon(self):
        escrever(self.base, "build.gradle", "apply plugin: 'java'\n")
        self.assertNotIn("Addon Studio", self.tecnologias())


class TesteDescoberta(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_descobre_clientes_e_descarta_sem_customizacao(self):
        escrever(self.base, "Acme/Personalizações/Dem1/A.java", "class A {}\n")
        escrever(self.base, "Acme/Customização/Dem2/B.java", "class B {}\n")
        escrever(self.base, "Beta/Extensões/Dem3/C.java", "class C {}\n")
        escrever(self.base, "Gama/Migração/x.txt", "x")
        escrever(self.base, "Delta/arquivo.docx", "x")
        escrever(self.base, "MODELOS/Personalizações/Dem9/Z.java", "class Z {}\n")
        escrever(self.base, "solto.pdf", "x")
        demandas, descartes = apurar.descobrir_clientes(self.base)
        achadas = sorted((c, d.name) for c, d in demandas)
        self.assertEqual(achadas, [("Acme", "Dem1"), ("Acme", "Dem2"), ("Beta", "Dem3")])
        motivos = {d["motivo"] for d in descartes}
        self.assertTrue(any("customização" in m for m in motivos))

    def test_devcenter_separa_cliente_por_hifen_e_ignora_excluidas(self):
        escrever(self.base, "acme-fazercoisa/A.java", "class A {}\n")
        escrever(self.base, "Backup/x/A.java", "class A {}\n")
        escrever(self.base, "IdeaProjects-master/Acme_Outra/A.java", "class A {}\n")
        escrever(self.base, "SemPadrao/A.java", "class A {}\n")
        demandas, descartes = apurar.descobrir_devcenter(self.base)
        self.assertEqual([(c, d.name) for c, d in demandas], [("acme", "acme-fazercoisa")])
        self.assertTrue(any("padrão" in d["motivo"] for d in descartes))

    def test_ideaprojects_ignora_pastas_de_estudo(self):
        escrever(self.base, "Acme_Coisa/A.java", "class A {}\n")
        escrever(self.base, "CursoJavaInicianteGuanabara/A.java", "class A {}\n")
        escrever(self.base, "Programacao_1/A.java", "class A {}\n")
        escrever(self.base, "out/A.java", "class A {}\n")
        demandas, _ = apurar.descobrir_ideaprojects(self.base)
        self.assertEqual([c for c, _ in demandas], ["Acme"])


class TesteLedger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.estado = apurar.Estado(self.base / "dados")
        self.pasta1 = self.base / "a" / "Dem"
        escrever(self.pasta1, "A.java", "class A {}\nclass B {}\n")
        self.pasta2 = self.base / "b" / "Dem"
        escrever(self.pasta2, "A.java", "class A {}\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_e_idempotente(self):
        apurar.incluir(self.estado, "Acme", "Dem", self.pasta1, "clientes")
        apurar.incluir(self.estado, "Acme", "Dem", self.pasta1, "clientes")
        self.assertEqual(len(self.estado.ledger["demandas"]), 1)

    def test_add_atualiza_demanda_da_mesma_fonte(self):
        apurar.incluir(self.estado, "Acme", "Dem", self.pasta1, "clientes")
        escrever(self.pasta1, "C.java", "class C {}\n")
        apurar.incluir(self.estado, "Acme", "Dem", self.pasta1, "clientes")
        (reg,) = self.estado.ledger["demandas"].values()
        self.assertEqual(reg["classes"], 3)

    def test_fonte_de_maior_prioridade_vence(self):
        apurar.incluir(self.estado, "Acme", "Dem", self.pasta1, "clientes")
        apurar.incluir(self.estado, "Acme", "Dem", self.pasta2, "devcenter")
        (reg,) = self.estado.ledger["demandas"].values()
        self.assertEqual(reg["fonte"], "devcenter")
        self.assertEqual(reg["classes"], 1)

    def test_fonte_de_menor_prioridade_e_descartada(self):
        apurar.incluir(self.estado, "Acme", "Dem", self.pasta2, "devcenter")
        status = apurar.incluir(self.estado, "Acme", "Dem", self.pasta1, "clientes")
        (reg,) = self.estado.ledger["demandas"].values()
        self.assertEqual(reg["fonte"], "devcenter")
        self.assertEqual(status, "descartada")
        self.assertTrue(any("prioridade" in d["motivo"] for d in self.estado.descartes))

    def test_demanda_sem_codigo_e_descartada(self):
        vazia = self.base / "vazia"
        escrever(vazia, "leia.txt", "x")
        status = apurar.incluir(self.estado, "Acme", "Vazia", vazia, "clientes")
        self.assertEqual(status, "descartada")
        self.assertEqual(self.estado.ledger["demandas"], {})

    def test_demanda_que_ficou_so_com_teste_sai_do_ledger(self):
        pasta = self.base / "soteste"
        escrever(pasta, "A.java", "class A {}\n")
        apurar.incluir(self.estado, "Acme", "SoTeste", pasta, "clientes")
        self.assertEqual(len(self.estado.ledger["demandas"]), 1)
        (pasta / "A.java").rename(pasta / "ATest.java")
        self.assertEqual(apurar.incluir(self.estado, "Acme", "SoTeste", pasta, "clientes"),
                         "descartada")
        self.assertEqual(self.estado.ledger["demandas"], {})
        self.assertEqual(self.estado.nomes["demandas"], {})

    def test_ledger_nao_contem_nomes(self):
        apurar.incluir(self.estado, "Acme Secreta", "DemandaSecreta", self.pasta1, "clientes")
        self.estado.salvar()
        texto = (self.base / "dados" / "apuracao.json").read_text(encoding="utf-8").lower()
        self.assertNotIn("secreta", texto)
        self.assertNotIn("acme", texto)
        nomes = (self.base / "dados" / "nomes.local.json").read_text(encoding="utf-8")
        self.assertIn("DemandaSecreta", nomes)

    def test_estado_persiste_e_recarrega(self):
        apurar.incluir(self.estado, "Acme", "Dem", self.pasta1, "clientes")
        self.estado.salvar()
        novo = apurar.Estado(self.base / "dados")
        self.assertEqual(novo.ledger, self.estado.ledger)


class TesteExclusaoPorAutoria(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.pasta = self.base / "src" / "Acme" / "Personalizações" / "Dem"
        escrever(self.pasta, "A.java", "class A {}" + chr(10))
        self.chave = apurar.chave_demanda("Acme", "Dem")

    def _excluir(self, chave):
        escrever(self.base / "dados", "excluir-autoria.local.json",
                 json.dumps({chave: "autoria de outra pessoa"}))

    def test_incluir_ignora_demanda_excluida(self):
        self._excluir(self.chave)
        estado = apurar.Estado(self.base / "dados")
        status = apurar.incluir(estado, "Acme", "Dem", self.pasta, "clientes")
        self.assertEqual(status, "excluida")
        self.assertEqual(estado.ledger["demandas"], {})
        self.assertTrue(any("autoria" in d["motivo"] for d in estado.descartes))

    def test_estado_remove_do_ledger_demanda_ja_incluida(self):
        estado = apurar.Estado(self.base / "dados")
        apurar.incluir(estado, "Acme", "Dem", self.pasta, "clientes")
        estado.salvar()
        self._excluir(self.chave)
        recarregado = apurar.Estado(self.base / "dados")
        self.assertEqual(recarregado.ledger["demandas"], {})
        self.assertNotIn(self.chave, recarregado.nomes["demandas"])

    def test_lote_nao_reintroduz_excluida(self):
        self._excluir(self.chave)
        estado = apurar.Estado(self.base / "dados")
        contagem = apurar.lote(estado, "clientes", self.base / "src")
        self.assertEqual(contagem["excluida"], 1)
        self.assertEqual(estado.ledger["demandas"], {})

    def test_exclusao_e_idempotente(self):
        self._excluir(self.chave)
        estado = apurar.Estado(self.base / "dados")
        apurar.lote(estado, "clientes", self.base / "src")
        apurar.lote(estado, "clientes", self.base / "src")
        self.assertEqual(len([d for d in estado.descartes if "autoria" in d["motivo"]]), 1)


class TesteOverridesEAliasesDeDemanda(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.dev = self.base / "dev" / "alfa-beta-gama"
        escrever(self.dev, "A.java", "class A {}" + chr(10))
        self.cli = self.base / "cli" / "Demanda Gama"
        escrever(self.cli, "A.java", "class A {}" + chr(10) + "class B {}" + chr(10))

    def _local(self, nome, conteudo):
        escrever(self.base / "dados", nome, json.dumps(conteudo))
        return apurar.Estado(self.base / "dados")

    def test_override_devcenter_troca_cliente_e_demanda(self):
        estado = self._local("overrides-devcenter.local.json",
                             {"alfa-beta-gama": {"cliente": "Alfa Beta", "demanda": "Gama"}})
        apurar.incluir(estado, "alfa", "beta-gama", self.dev, "devcenter")
        (nome,) = estado.nomes["demandas"].values()
        self.assertEqual((nome["cliente"], nome["demanda"]), ("Alfa Beta", "Gama"))
        self.assertEqual(list(estado.ledger["demandas"]),
                         [apurar.chave_demanda("Alfa Beta", "Gama")])

    def test_override_descartar_nao_entra_no_ledger(self):
        estado = self._local("overrides-devcenter.local.json",
                             {"alfa-beta-gama": {"descartar": "decisão do usuário"}})
        status = apurar.incluir(estado, "alfa", "beta-gama", self.dev, "devcenter")
        self.assertEqual(status, "excluida")
        self.assertEqual(estado.ledger["demandas"], {})
        self.assertTrue(any(d["motivo"] == "decisão do usuário" for d in estado.descartes))

    def test_override_so_vale_para_devcenter(self):
        estado = self._local("overrides-devcenter.local.json",
                             {"alfa-beta-gama": {"descartar": "x"}})
        status = apurar.incluir(estado, "alfa", "beta-gama", self.dev, "ideaprojects")
        self.assertEqual(status, "incluida")

    def test_override_de_outra_fonte_usa_chave_com_prefixo_da_fonte(self):
        estado = self._local("overrides-devcenter.local.json",
                             {"ideaprojects:alfa-beta-gama": {"descartar": "decisão do usuário"}})
        self.assertEqual(apurar.incluir(estado, "alfa", "beta-gama", self.dev, "ideaprojects"),
                         "excluida")
        self.assertEqual(apurar.incluir(estado, "alfa", "beta-gama", self.dev, "devcenter"),
                         "incluida")

    def test_override_descartar_remove_demanda_ja_gravada_no_ledger(self):
        estado = apurar.Estado(self.base / "dados")
        apurar.incluir(estado, "alfa", "beta-gama", self.dev, "ideaprojects")
        estado.salvar()
        estado = self._local("overrides-devcenter.local.json",
                             {"ideaprojects:alfa-beta-gama": {"descartar": "decisão do usuário"}})
        self.assertEqual(estado.ledger["demandas"], {})
        self.assertEqual(estado.nomes["clientes"], {})
        self.assertTrue(any(d["motivo"] == "decisão do usuário" for d in estado.descartes))

    def test_alias_de_demanda_unifica_e_fonte_prioritaria_vence(self):
        estado = self._local("aliases-demandas.local.json", {"Acme|Demanda Gama": "Acme|Gama"})
        apurar.incluir(estado, "Acme", "Demanda Gama", self.cli, "clientes")
        apurar.incluir(estado, "Acme", "Gama", self.dev, "devcenter")
        (reg,) = estado.ledger["demandas"].values()
        self.assertEqual((reg["fonte"], reg["classes"]), ("devcenter", 1))

    def test_alias_na_mesma_fonte_mantem_a_de_mais_linhas(self):
        estado = self._local("aliases-demandas.local.json", {"Acme|Gama": "Acme|Demanda Gama"})
        apurar.incluir(estado, "Acme", "Demanda Gama", self.cli, "clientes")
        status = apurar.incluir(estado, "Acme", "Gama", self.dev, "clientes")
        (reg,) = estado.ledger["demandas"].values()
        self.assertEqual((status, reg["classes"]), ("descartada", 2))

    def test_alias_na_mesma_fonte_substitui_se_nova_tem_mais_linhas(self):
        estado = self._local("aliases-demandas.local.json", {"Acme|Demanda Gama": "Acme|Gama"})
        apurar.incluir(estado, "Acme", "Gama", self.dev, "clientes")
        apurar.incluir(estado, "Acme", "Demanda Gama", self.cli, "clientes")
        (reg,) = estado.ledger["demandas"].values()
        self.assertEqual(reg["classes"], 2)

    def test_alias_mesclar_une_arquivos_por_hash(self):
        escrever(self.cli, "A.java", "class A {}" + chr(10))
        escrever(self.cli, "R.jrxml", "<jasperReport/>")
        estado = self._local("aliases-demandas.local.json",
                             {"Acme|Demanda Gama": {"para": "Acme|Gama", "mesclar": True}})
        apurar.incluir(estado, "Acme", "Demanda Gama", self.cli, "clientes")
        apurar.incluir(estado, "Acme", "Gama", self.dev, "devcenter")
        (reg,) = estado.ledger["demandas"].values()
        self.assertEqual((reg["fonte"], reg["relatorios"]), ("devcenter", 1))
        self.assertEqual(reg["classes"], 1)  # A.java idêntico nas duas pastas não conta 2x

    def test_mesclar_e_idempotente_ao_reincluir(self):
        escrever(self.cli, "A.java", "class A {}" + chr(10))
        escrever(self.cli, "R.jrxml", "<jasperReport/>")
        estado = self._local("aliases-demandas.local.json",
                             {"Acme|Demanda Gama": {"para": "Acme|Gama", "mesclar": True}})
        for _ in range(2):
            apurar.incluir(estado, "Acme", "Demanda Gama", self.cli, "clientes")
            apurar.incluir(estado, "Acme", "Gama", self.dev, "devcenter")
        (reg,) = estado.ledger["demandas"].values()
        self.assertEqual((reg["relatorios"], reg["classes"]), (1, 1))

    def test_mesclar_inclui_pastas_extras_da_demanda_que_chega(self):
        extra = self.dev.parent / "extra"
        escrever(self.cli, "A.java", "class A {}" + chr(10))
        escrever(extra, "R.jrxml", "<jasperReport/>")
        estado = self._local("aliases-demandas.local.json",
                             {"Acme|Demanda Gama": {"para": "Acme|Gama", "mesclar": True}})
        apurar.incluir(estado, "Acme", "Gama", self.dev, "clientes")
        apurar.incluir(estado, "Acme", "Demanda Gama", self.cli, "clientes", (extra,))
        (reg,) = estado.ledger["demandas"].values()
        self.assertEqual(reg["relatorios"], 1)


SQL_ORACLE = """
-- CREATE PROCEDURE comentada
/* CREATE FUNCTION em bloco */
CREATE OR REPLACE PROCEDURE esquema.Proc_A (p NUMBER) IS BEGIN NULL; END;
/
CREATE OR REPLACE FUNCTION "Func_B" RETURN NUMBER IS BEGIN RETURN 1; END;
/
CREATE OR REPLACE EDITIONABLE TRIGGER trg_c BEFORE INSERT ON t FOR EACH ROW BEGIN NULL; END;
CREATE OR REPLACE FORCE VIEW vw_d AS SELECT 1 FROM dual;
CREATE MATERIALIZED VIEW mv_e AS SELECT 1 FROM dual;
CREATE TABLE tabela_f (x NUMBER);
CREATE OR REPLACE PACKAGE pkg_g IS END;
CREATE OR REPLACE PACKAGE BODY pkg_g IS END;
BEGIN EXECUTE IMMEDIATE 'CREATE PROCEDURE em_string AS BEGIN NULL; END'; END;
"""
SQL_SERVER = """
CREATE OR ALTER PROCEDURE [dbo].[Proc_H] AS SELECT 1
GO
CREATE PROC dbo.proc_i AS SELECT 1
GO
CREATE FUNCTION [dbo].[Func_J]() RETURNS INT AS BEGIN RETURN 1 END
GO
CREATE TRIGGER [trg_k] ON dbo.t AFTER INSERT AS SELECT 1
GO
CREATE VIEW dbo.vw_l AS SELECT 1 AS x
"""


class TesteObjetosSql(unittest.TestCase):
    def test_oracle_conta_tipos_certos_e_ignora_ruido(self):
        achados = apurar.objetos_sql(SQL_ORACLE)
        self.assertEqual(achados, {("procedures", "proc_a"), ("funcoes", "func_b"),
                                   ("triggers", "trg_c"), ("views", "vw_d"), ("views", "mv_e")})

    def test_sql_server_com_colchetes_schema_e_create_or_alter(self):
        achados = apurar.objetos_sql(SQL_SERVER)
        self.assertEqual(achados, {("procedures", "proc_h"), ("procedures", "proc_i"),
                                   ("funcoes", "func_j"), ("triggers", "trg_k"),
                                   ("views", "vw_l")})

    def test_nome_repetido_em_arquivos_diferentes_conta_uma_vez(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            escrever(base, "v1.sql", "CREATE PROCEDURE dbo.Proc_X AS SELECT 1\n")
            escrever(base, "v2.sql", "create or replace procedure PROC_X as begin null; end;\n")
            escrever(base, "v3.sql", "CREATE VIEW proc_x AS SELECT 1 FROM dual\n")
            r = apurar.varrer_demanda(base)
            self.assertEqual((r["procedures"], r["views"]), (1, 1))

    def test_varredura_expoe_as_quatro_contagens(self):
        with tempfile.TemporaryDirectory() as tmp:
            escrever(Path(tmp), "o.sql", SQL_ORACLE)
            r = apurar.varrer_demanda(Path(tmp))
            self.assertEqual((r["procedures"], r["funcoes"], r["triggers"], r["views"]),
                             (1, 1, 1, 2))


class TesteContagemHtmlEJs(unittest.TestCase):
    def test_conta_arquivos_html_jsp_e_js_sem_min(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            escrever(base, "a.html", "<p>a</p>\n")
            escrever(base, "b.jsp", "<p>b</p>\n")
            escrever(base, "c.js", "var c = 1;\n")
            escrever(base, "d.min.js", "var d=1;")
            escrever(base, "e.js", "var c = 1;\n")  # idêntico a c.js
            r = apurar.varrer_demanda(base)
            self.assertEqual((r["arquivosHtml"], r["arquivosJs"]), (2, 1))


class TesteContagemDashboards(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)

    def dashboards(self) -> int:
        return apurar.varrer_demanda(self.base)["dashboards"]

    def test_conta_pasta_dash_dashboard_e_dashboards_sem_caixa_nem_acento(self):
        escrever(self.base, "Dash/a.xml", "<a/>\n")
        escrever(self.base, "DASHBOARD/b.html", "<p>b</p>\n")
        escrever(self.base, "dashboards/c.jsp", "<p>c</p>\n")
        escrever(self.base, "Dashboard/d.htm", "<p>d</p>\n")
        self.assertEqual(self.dashboards(), 4)

    def test_arquivo_em_subpasta_profunda_conta(self):
        escrever(self.base, "src/web/Dash/sub/mais/a.xml", "<a/>\n")
        self.assertEqual(self.dashboards(), 1)

    def test_extensao_nao_considerada_ou_fora_de_pasta_dash_nao_conta(self):
        escrever(self.base, "Dash/a.png", "x")
        escrever(self.base, "Dash/A.java", "class A {}\n")
        escrever(self.base, "Dash/b.js", "var b = 1;\n")
        escrever(self.base, "outra/c.xml", "<c/>\n")
        escrever(self.base, "DashboardX/d.xml", "<d/>\n")
        self.assertEqual(self.dashboards(), 0)

    def test_dedup_por_hash_conta_uma_vez(self):
        escrever(self.base, "Dash/a.xml", "<a/>\n")
        escrever(self.base, "Dash/b.xml", "<a/>\n")
        escrever(self.base, "Dashboard/c.xml", "<a/>\n")
        self.assertEqual(self.dashboards(), 1)

    def test_backup_e_build_excluidos(self):
        escrever(self.base, "old/Dash/a.xml", "<a/>\n")
        escrever(self.base, "Dash/bkp/b.xml", "<b/>\n")
        escrever(self.base, "build/Dash/c.xml", "<c/>\n")
        self.assertEqual(self.dashboards(), 0)

    def test_html_de_dashboard_continua_em_arquivos_html_e_xml_em_linhas(self):
        escrever(self.base, "Dash/a.html", "<p>a</p>\n")
        escrever(self.base, "Dash/b.xml", "<b/>\n")
        r = apurar.varrer_demanda(self.base)
        self.assertEqual((r["dashboards"], r["arquivosHtml"], r["linhas"]["xml"]), (2, 1, 1))

    def test_pasta_da_demanda_com_nome_dash_nao_conta_por_si_so(self):
        pasta = self.base / "Dash"
        escrever(pasta, "a.xml", "<a/>\n")
        self.assertEqual(apurar.varrer_demanda(pasta)["dashboards"], 0)

    def test_idempotencia_e_agregacao_em_gerar(self):
        estado = apurar.Estado(self.base / "dados")
        pasta = self.base / "src" / "D1"
        escrever(pasta, "A.java", "class A {}\n")
        escrever(pasta, "Dash/a.xml", "<a/>\n")
        for _ in range(2):
            apurar.incluir(estado, "Acme", "D1", pasta, "clientes")
        saida = self.base / "out"
        apurar.gerar(estado, saida)
        stats = json.loads((saida / "stats.json").read_text(encoding="utf-8"))
        self.assertEqual(stats["dashboards"], 1)


class TesteExclusaoDeClientes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        escrever(self.base / "dados", "excluir-clientes.local.json",
                 json.dumps({"zeta": "decisão do usuário"}))
        self.raiz = self.base / "dev"
        escrever(self.raiz, "Zeta-Um/A.java", "class A {}\n")
        escrever(self.raiz, "Zeta2-Dois/A.java", "class B {}\n")
        escrever(self.raiz, "acme-tres/A.java", "class C {}\n")

    def test_lote_exclui_cliente_e_variacoes_e_persiste(self):
        estado = apurar.Estado(self.base / "dados")
        for _ in range(2):
            apurar.lote(estado, "devcenter", self.raiz)
        self.assertEqual(len(estado.ledger["demandas"]), 1)
        self.assertEqual(len([d for d in estado.descartes if d["motivo"] == "decisão do usuário"]), 2)

    def test_add_exclui_cliente_pelo_nome_do_cliente(self):
        estado = apurar.Estado(self.base / "dados")
        status = apurar.incluir(estado, "Zeta", "X", self.raiz / "acme-tres", "clientes")
        self.assertEqual(status, "excluida")

    def test_estado_remove_do_ledger_cliente_ja_incluido(self):
        (self.base / "dados" / "excluir-clientes.local.json").rename(
            self.base / "dados" / "x.tmp")
        estado = apurar.Estado(self.base / "dados")
        apurar.lote(estado, "devcenter", self.raiz)
        estado.salvar()
        (self.base / "dados" / "x.tmp").rename(self.base / "dados" / "excluir-clientes.local.json")
        recarregado = apurar.Estado(self.base / "dados")
        self.assertEqual(len(recarregado.ledger["demandas"]), 1)
        self.assertEqual(len(recarregado.nomes["clientes"]), 1)


class TesteDeliveryService(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)

    def descobrir(self):
        demandas, descartes = apurar.descobrir_deliveryservice(self.base)
        return {(c, d): (p, extras) for c, p, d, extras in demandas}, descartes

    def test_projeto_por_categoria_agrupa_pelo_nome_da_demanda(self):
        escrever(self.base, "acme-customizacoes/Java/src/br/com/x/dstech/pedido/A.java", "class A {}\n")
        escrever(self.base, "acme-customizacoes/Javascript/Pedido/a.js", "var a;\n")
        escrever(self.base, "acme-customizacoes/Dashboards/pedido/d.xml", "<d/>\n")
        escrever(self.base, "acme-customizacoes/Telas Adicionais/outra/t.xml", "<t/>\n")
        achadas, _ = self.descobrir()
        self.assertEqual(sorted(achadas), [("acme", "outra"), ("acme", "pedido")])
        pasta, extras = achadas[("acme", "pedido")]
        self.assertEqual(len(extras), 2)
        self.assertEqual(pasta.name, "pedido")

    def test_placeholders_e_pastas_genericas_sao_descartados(self):
        escrever(self.base, "acme-customizacoes/Javascript/nomeDemanda/a.js", "var a;\n")
        escrever(self.base, "acme-customizacoes/Dashboards/html5/d.html", "<p>d</p>\n")
        escrever(self.base, "acme-customizacoes/Java/src/br/com/x/dstech/utils/U.java", "class U {}\n")
        achadas, descartes = self.descobrir()
        self.assertEqual(achadas, {})
        self.assertEqual(len(descartes), 3)

    def test_projeto_com_marcador_de_addon_e_dashboards_na_raiz_e_demanda_unica(self):
        escrever(self.base, "delta-pagamentos/dashboards/d.xml", "<d/>\n")
        escrever(self.base, "delta-pagamentos/datadictionary/t.xml", "<t/>\n")
        achadas, _ = self.descobrir()
        self.assertEqual(sorted(achadas), [("delta", "pagamentos")])

    def test_projeto_com_demanda_na_raiz_ignora_pastas_de_infraestrutura(self):
        escrever(self.base, "beta-customizacoes/id1fazer/Java/A.java", "class A {}\n")
        escrever(self.base, "beta-customizacoes/shared/Z.java", "class Z {}\n")
        escrever(self.base, "beta-customizacoes/gradle/w.jar", "x")
        achadas, _ = self.descobrir()
        self.assertEqual(sorted(achadas), [("beta", "id1fazer")])

    def test_projeto_por_categoria_com_src_na_raiz_continua_por_categoria(self):
        escrever(self.base, "eps-customizacoes/src/main/Z.java", "class Z {}\n")
        escrever(self.base, "eps-customizacoes/Javascript/tela/a.js", "var a;\n")
        achadas, _ = self.descobrir()
        self.assertEqual(sorted(achadas), [("eps", "tela")])

    def test_extensoes_aceita_projeto_de_addon_direto_na_pasta(self):
        escrever(self.base, "Extensões/omega-fazer/model/src/A.java", "class A {}\n")
        achadas, _ = self.descobrir()
        self.assertEqual(sorted(achadas), [("omega", "fazer")])

    def test_projeto_de_demanda_unica_separa_cliente_no_primeiro_hifen(self):
        escrever(self.base, "gama-fazercoisa/src/main/A.java", "class A {}\n")
        escrever(self.base, "pix/model/src/B.java", "class B {}\n")
        achadas, _ = self.descobrir()
        self.assertEqual(sorted(achadas), [("gama", "fazercoisa"), ("pix", "pix")])

    def test_ignora_nome_sankhya_precificacao_modelo_e_backup(self):
        escrever(self.base, "sankhya-plugin/src/A.java", "class A {}\n")
        escrever(self.base, "Extensões/precificacao/model/src/A.java", "class A {}\n")
        escrever(self.base, "modelo-escopo/src/A.java", "class A {}\n")
        escrever(self.base, "acme-fazer_old/src/A.java", "class A {}\n")
        escrever(self.base, "acme-customizacoes/Java/src/br/com/x/dstech/sankhyaisso/A.java",
                 "class A {}\n")
        achadas, descartes = self.descobrir()
        self.assertEqual(achadas, {})
        self.assertTrue(len(descartes) >= 4)

    def test_ignora_pasta_template_como_modelo(self):
        escrever(self.base, "template/src/A.java", "class A {}" + chr(10))
        escrever(self.base, "acme-customizacoes/Java/src/br/com/x/dstech/template/A.java",
                 "class A {}" + chr(10))
        achadas, descartes = self.descobrir()
        self.assertEqual(achadas, {})
        self.assertTrue(all(d["motivo"] == "pasta-modelo" for d in descartes))
        self.assertEqual(len(descartes), 2)

    def test_extensoes_usa_subpasta_como_cliente_e_demanda(self):
        escrever(self.base, "Extensões/Delta/dem1/model/src/A.java", "class A {}\n")
        escrever(self.base, "Extensões/Delta/zeta-customizacoes/Java/A.java", "class A {}\n")
        escrever(self.base, "Extensões/modules/system/x.jar", "x")
        achadas, descartes = self.descobrir()
        self.assertEqual(sorted(achadas), [("Delta", "dem1")])
        self.assertTrue(any("duplicad" in d["motivo"] for d in descartes))

    def test_lote_inclui_com_dashboards_das_pastas_extras_e_e_idempotente(self):
        escrever(self.base, "acme-customizacoes/Java/src/br/com/x/dstech/pedido/A.java", "class A {}\n")
        escrever(self.base, "acme-customizacoes/Dashboards/pedido/d.xml", "<d/>\n")
        estado = apurar.Estado(self.base / "dados")
        apurar.lote(estado, "deliveryservice", self.base)
        primeiro = json.dumps(estado.ledger, sort_keys=True)
        apurar.lote(estado, "deliveryservice", self.base)
        self.assertEqual(json.dumps(estado.ledger, sort_keys=True), primeiro)
        (registro,) = estado.ledger["demandas"].values()
        self.assertEqual((registro["fonte"], registro["classes"], registro["dashboards"]),
                         ("deliveryservice", 1, 1))

    def test_prioridade_devcenter_ideaprojects_deliveryservice_clientes(self):
        ordem = sorted(apurar.PRIORIDADE_FONTE, key=apurar.PRIORIDADE_FONTE.get)
        self.assertEqual(ordem, ["clientes", "deliveryservice", "ideaprojects", "devcenter"])


    def test_relatorio_lista_conteudo_identico_entre_delivery_e_outra_fonte(self):
        for pasta in ("a/Dem", "b/Dem"):
            escrever(self.base, pasta + "/A.java", "class A {}\n")
            escrever(self.base, pasta + "/B.java", "class B {}\n")
        escrever(self.base, "b/Dem/C.java", "class C {}\n")
        escrever(self.base, "c/Outra/Z.java", "class Z {}\n")
        estado = apurar.Estado(self.base / "dados")
        apurar.incluir(estado, "Acme", "Dem Um", self.base / "a" / "Dem", "deliveryservice")
        apurar.incluir(estado, "Acme", "Dem Dois", self.base / "b" / "Dem", "clientes")
        apurar.incluir(estado, "Acme", "Outra", self.base / "c" / "Outra", "clientes")
        (par,) = apurar.duplicatas_por_conteudo(estado, "deliveryservice")
        self.assertEqual((par[2]["demanda"], par[3], par[4]), ("Dem Dois", 2, 2))
        self.assertIn("2 de 2 arquivos idênticos", apurar.montar_relatorio(estado))

class TesteGerar(unittest.TestCase):
    def test_agrega_clientes_demandas_linhas_e_stack_sem_nomes(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            estado = apurar.Estado(base / "dados")
            for cliente, demanda in [("Acme", "D1"), ("Acme", "D2"), ("Beta", "D3")]:
                pasta = base / "src" / cliente / demanda
                escrever(pasta, "A.java", "import br.com.sankhya.jape.X;\nclass A {}\n")
                apurar.incluir(estado, cliente, demanda, pasta, "clientes")
            saida = base / "site" / "src" / "data"
            apurar.gerar(estado, saida)
            stats = json.loads((saida / "stats.json").read_text(encoding="utf-8"))
            stack = json.loads((saida / "stack.json").read_text(encoding="utf-8"))
            self.assertEqual(stats["clientes"], 2)
            self.assertEqual(stats["demandas"], 3)
            self.assertEqual(stats["classesJava"], 3)
            self.assertEqual(stack, {"tecnologias": [{"tecnologia": "JAPE", "demandas": 3}]})
            self.assertEqual(sorted(stats), sorted(
                ["clientes", "demandas", "classesJava", "arquivosHtml", "arquivosJs",
                 "relatorios", "dashboards", "procedures", "funcoes", "triggers", "views"]))
            conteudo = (saida / "stats.json").read_text() + (saida / "stack.json").read_text()
            self.assertNotIn("Acme", conteudo)


class TesteRelatorio(unittest.TestCase):
    def test_relatorio_lista_entradas_descartes_e_stack(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            estado = apurar.Estado(base / "dados")
            pasta = base / "src" / "Dem"
            escrever(pasta, "A.java", "import br.com.sankhya.jape.X;\nclass A {}\n")
            apurar.incluir(estado, "Acme", "Dem", pasta, "clientes")
            vazia = base / "vazia"
            escrever(vazia, "x.txt", "x")
            apurar.incluir(estado, "Acme", "Vazia", vazia, "clientes")
            texto = apurar.montar_relatorio(estado)
            self.assertIn("Acme", texto)
            self.assertIn("sem código", texto)
            self.assertIn("JAPE", texto)

    def test_relatorio_aponta_possiveis_duplicatas_entre_fontes(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            estado = apurar.Estado(base / "dados")
            p1, p2 = base / "p1", base / "p2"
            escrever(p1, "A.java", "class A {}\n")
            escrever(p2, "B.java", "class B {}\n")
            apurar.incluir(estado, "Beta", "Pedido", p1, "clientes")
            apurar.incluir(estado, "Beta", "SeparacaoPedido", p2, "ideaprojects")
            self.assertIn("possíveis duplicatas", apurar.montar_relatorio(estado))


class TesteExclusaoTesteEGerado(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _classes(self):
        return apurar.varrer_demanda(self.base)["classes"]

    def test_classe_normal_conta(self):
        escrever(self.base, "src/br/Servico.java", "class Servico {}\n")
        self.assertEqual(self._classes(), 1)

    def test_diretorio_de_teste_nao_conta(self):
        for pasta in ("test", "tests", "src/test/java", "androidTest", "it"):
            escrever(self.base, f"{pasta}/Qualquer.java", "class Qualquer {}\n")
        self.assertEqual(self._classes(), 0)

    def test_nome_de_teste_nao_conta(self):
        for nome in ("PedidoTest", "PedidoTests", "PedidoIT", "PedidoTestCase", "TestPedido",
                     "MockPedido"):
            escrever(self.base, f"src/{nome}.java", f"class {nome} {{}}\n")
        self.assertEqual(self._classes(), 0)

    def test_nomes_parecidos_com_teste_contam(self):
        for nome in ("Testimonial", "Latest", "Submit", "Tester"):
            escrever(self.base, f"src/{nome}.java", f"class {nome} {{}}\n")
        self.assertEqual(self._classes(), 4)

    def test_import_de_framework_de_teste_nao_conta(self):
        for i, pacote in enumerate(("org.junit.Test", "org.testng.annotations.Test",
                                    "org.mockito.Mockito")):
            escrever(self.base, f"src/Classe{i}.java", f"import {pacote};\nclass Classe{i} {{}}\n")
        self.assertEqual(self._classes(), 0)

    def test_linhas_de_teste_nao_entram(self):
        escrever(self.base, "src/PedidoTest.java", "class PedidoTest {\n int x;\n}\n")
        escrever(self.base, "src/Pedido.java", "class Pedido {}\n")
        self.assertEqual(apurar.varrer_demanda(self.base)["linhas"]["java"], 1)

    def test_marcadores_de_codigo_gerado_no_cabecalho(self):
        marcadores = ("// Generated by wsimport", "/* auto-generated */", "// DO NOT EDIT",
                      "// This file was generated by JAXB", "// Auto-Generated")
        for i, marcador in enumerate(marcadores):
            escrever(self.base, f"src/Gerada{i}.java", f"{marcador}\nclass Gerada{i} {{}}\n")
        self.assertEqual(self._classes(), 0)

    def test_anotacao_generated_nao_conta(self):
        escrever(self.base, "src/A.java", "@Generated(\"x\")\nclass A {}\n")
        escrever(self.base, "src/B.java", "import javax.annotation.Generated;\nclass B {}\n")
        self.assertEqual(self._classes(), 0)

    def test_diretorios_de_saida_gerada_nao_contam(self):
        for pasta in ("generated", "gen", "jaxb", "wsimport", "stubs/axis", "metamodel",
                      "buildGradle/studioGenerated/main", "ejbsrc"):
            escrever(self.base, f"src/{pasta}/Qualquer.java", "class Qualquer {}\n")
        self.assertEqual(self._classes(), 0)

    def test_marcador_gerado_depois_do_cabecalho_nao_exclui(self):
        corpo = "\n".join(f"int v{i};" for i in range(40))
        escrever(self.base, "src/A.java", f"class A {{\n{corpo}\n// generated by hand\n}}\n")
        self.assertEqual(self._classes(), 1)

    def test_so_afeta_java(self):
        escrever(self.base, "test/dados.sql", "select 1\n")
        self.assertEqual(apurar.varrer_demanda(self.base)["linhas"]["sql"], 1)

    def test_contagem_de_excluidas_por_motivo(self):
        escrever(self.base, "test/A.java", "class A {}\nclass B {}\n")
        escrever(self.base, "src/gen/C.java", "class C {}\n")
        escrever(self.base, "src/D.java", "class D {}\n")
        self.assertEqual(apurar.classes_excluidas(self.base), {"teste": 2, "gerado": 1})


class TestePacotesJava(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)

    def test_junta_pacotes_declarados_das_pastas_sem_teste_e_sem_duplicar(self):
        escrever(self.base, "a/A.java", "package com.x.alfa;\nclass A {}\n")
        escrever(self.base, "a/B.java", "/* c */\npackage com.x.alfa;\nclass B {}\n")
        escrever(self.base, "b/C.java", "package com.x.beta;\nclass C {}\n")
        escrever(self.base, "b/CTest.java", "package com.x.teste;\nclass CTest {}\n")
        escrever(self.base, "b/D.js", "package com.x.js;")
        self.assertEqual(apurar.pacotes_java(self.base / "a", self.base / "b"),
                         {"com.x.alfa", "com.x.beta"})

    def test_sem_java_devolve_vazio(self):
        escrever(self.base, "a/R.jrxml", "<x/>")
        self.assertEqual(apurar.pacotes_java(self.base / "a"), set())


if __name__ == "__main__":
    unittest.main()


class TesteOverridesDeStack(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.pasta = self.base / "cli" / "Gama"
        escrever(self.pasta, "dbscripts/01.xml", "<a/>" + chr(10))
        escrever(self.pasta, "A.java", "class A {}" + chr(10))

    def _estado(self, overrides):
        escrever(self.base / "dados", "overrides-stack.local.json", json.dumps(overrides))
        return apurar.Estado(self.base / "dados")

    def _tecnologias(self, estado):
        (registro,) = estado.ledger["demandas"].values()
        return registro["tecnologias"]

    def test_remover_tira_tecnologia_detectada(self):
        estado = self._estado({"Acme|Gama": {"remover": ["Addon Studio"]}})
        apurar.incluir(estado, "Acme", "Gama", self.pasta, "clientes")
        self.assertNotIn("Addon Studio", self._tecnologias(estado))

    def test_adicionar_inclui_tecnologia_sem_duplicar(self):
        estado = self._estado({"acme|gama": {"adicionar": ["Addon Studio", "Kotlin"]}})
        apurar.incluir(estado, "Acme", "Gama", self.pasta, "clientes")
        tecnologias = self._tecnologias(estado)
        self.assertEqual(tecnologias.count("Addon Studio"), 1)
        self.assertIn("Kotlin", tecnologias)

    def test_ajuste_persiste_ao_recarregar_e_regerar(self):
        estado = self._estado({"Acme|Gama": {"remover": ["Addon Studio"]}})
        apurar.incluir(estado, "Acme", "Gama", self.pasta, "clientes")
        estado.salvar()
        apurar.incluir(estado, "Acme", "Gama", self.pasta, "clientes")
        self.assertNotIn("Addon Studio", self._tecnologias(estado))
        self.assertNotIn("Addon Studio", self._tecnologias(apurar.Estado(self.base / "dados")))

    def test_ajuste_novo_vale_para_ledger_ja_gravado_ao_gerar(self):
        estado = apurar.Estado(self.base / "dados")
        apurar.incluir(estado, "Acme", "Gama", self.pasta, "clientes")
        estado.salvar()
        recarregado = self._estado({"Acme|Gama": {"remover": ["Addon Studio"]}})
        self.assertNotIn("Addon Studio", self._tecnologias(recarregado))
        apurar.gerar(recarregado, self.base / "saida")
        stack = json.loads((self.base / "saida" / "stack.json").read_text(encoding="utf-8"))
        self.assertNotIn("Addon Studio", [t["tecnologia"] for t in stack["tecnologias"]])
