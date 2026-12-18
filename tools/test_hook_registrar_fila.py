import json
import tempfile
import unittest
from pathlib import Path

import hook_registrar_fila as hook
import publicar
from test_apurar import escrever


class TesteCaminhosDoPayload(unittest.TestCase):
    def test_ferramentas_de_edicao_usam_file_path(self):
        for ferramenta in ("Edit", "Write", "MultiEdit"):
            payload = {"tool_name": ferramenta, "tool_input": {"file_path": "C:/a/b.java"}}
            self.assertEqual(hook.caminhos_do_payload(payload), ["C:/a/b.java"])

    def test_notebook_usa_notebook_path(self):
        payload = {"tool_name": "NotebookEdit", "tool_input": {"notebook_path": "C:/a/n.ipynb"}}
        self.assertEqual(hook.caminhos_do_payload(payload), ["C:/a/n.ipynb"])

    def test_bash_so_conta_git_commit_ou_add(self):
        base = {"tool_name": "Bash", "cwd": "C:/proj"}
        self.assertEqual(hook.caminhos_do_payload(
            {**base, "tool_input": {"command": "git commit -m x"}}), ["C:/proj"])
        self.assertEqual(hook.caminhos_do_payload(
            {**base, "tool_input": {"command": "git add ."}}), ["C:/proj"])
        self.assertEqual(hook.caminhos_do_payload(
            {**base, "tool_input": {"command": "git status"}}), [])

    def test_bash_com_git_c_e_cd(self):
        base = {"tool_name": "Bash", "cwd": "C:/proj"}
        achados = hook.caminhos_do_payload(
            {**base, "tool_input": {"command": 'cd "C:/outro" && git -C C:/terceiro add -A'}})
        self.assertEqual(achados, ["C:/proj", "C:/terceiro", "C:/outro"])

    def test_outras_ferramentas_e_payload_invalido(self):
        self.assertEqual(hook.caminhos_do_payload({"tool_name": "Read", "tool_input": {}}), [])
        self.assertEqual(hook.caminhos_do_payload({}), [])


class TesteProcessar(unittest.TestCase):
    def test_registra_dentro_das_raizes_e_ignora_fora(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            raizes = {"clientes": base / "Clientes"}
            dados = base / "dados"
            dentro = escrever(base / "Clientes", "Alfa/Personalizações/Pedido/A.java", "class A {}")
            fora = escrever(base, "outro/A.java", "class A {}")
            hook.processar({"tool_name": "Write", "tool_input": {"file_path": str(fora)}},
                           dados, raizes)
            self.assertEqual(publicar.listar_fila(dados / publicar.ARQUIVO_FILA), [])
            hook.processar({"tool_name": "Edit", "tool_input": {"file_path": str(dentro)}},
                           dados, raizes)
            fila = publicar.listar_fila(dados / publicar.ARQUIVO_FILA)
            self.assertEqual([e["demanda"] for e in fila], ["Pedido"])


if __name__ == "__main__":
    unittest.main()
