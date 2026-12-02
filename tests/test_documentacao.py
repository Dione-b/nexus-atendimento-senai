"""Testes de documentação (Sprint 06, issue #25).

Protegem os critérios de aceitação que são verificáveis mecanicamente:
a tabela de variáveis de ambiente precisa continuar completa e alinhada ao
`.env.example`, e as referências cruzadas do README precisam existir.

São testes sem banco de dados.
"""

import re
from pathlib import Path

from django.test import SimpleTestCase

RAIZ = Path(__file__).resolve().parent.parent
README = RAIZ / "README.md"
ENV_EXAMPLE = RAIZ / ".env.example"
DECISOES = RAIZ / "docs" / "decisoes.md"


def variaveis_do_env_example() -> set[str]:
    """Nomes das variáveis declaradas no `.env.example`."""
    padrao = re.compile(r"^([A-Z0-9_]+)=", re.MULTILINE)
    return set(padrao.findall(ENV_EXAMPLE.read_text(encoding="utf-8")))


class VariaveisDeAmbienteTests(SimpleTestCase):
    """A tabela do README deve cobrir todas as variáveis do `.env.example`."""

    def test_readme_declara_todas_as_variaveis(self):
        texto = README.read_text(encoding="utf-8")
        citadas = set(re.findall(r"[A-Z][A-Z0-9_]{3,}", texto))
        faltando = variaveis_do_env_example() - citadas
        self.assertFalse(
            faltando,
            f"Variáveis do .env.example ausentes no README: {sorted(faltando)}",
        )

    def test_env_example_nao_esta_vazio(self):
        # Protege contra um parse quebrado que passaria silenciosamente.
        self.assertGreaterEqual(len(variaveis_do_env_example()), 35)

    def test_variaveis_obrigatorias_estao_documentadas(self):
        conteudo = README.read_text(encoding="utf-8")
        for chave in ("ANTHROPIC_API_KEY", "EMBEDDING_API_KEY", "DB_PASSWORD"):
            with self.subTest(chave=chave):
                self.assertIn(chave, conteudo)


class ReferenciasDoReadmeTests(SimpleTestCase):
    """As referências cruzadas do README apontam para arquivos que existem."""

    def test_arquivos_citados_existem(self):
        caminhos = (
            "docs/decisoes.md",
            ".env.example",
            "docker-compose.yml",
            "requirements.txt",
        )
        for caminho in caminhos:
            with self.subTest(caminho=caminho):
                self.assertTrue((RAIZ / caminho).exists(), f"{caminho} não existe")

    def test_readme_linka_para_o_documento_de_decisoes(self):
        self.assertIn("docs/decisoes.md", README.read_text(encoding="utf-8"))

    def test_documento_de_decisoes_tem_as_pendentes(self):
        texto = DECISOES.read_text(encoding="utf-8")
        self.assertIn("Decisões pendentes", texto)
        self.assertIn("Decisões registradas", texto)

    def test_secao_de_execucao_existe(self):
        texto = README.read_text(encoding="utf-8")
        marcadores = (
            "16. Execução e configuração",
            "docker compose up",
            "migrate",
            "runserver",
        )
        for marcador in marcadores:
            with self.subTest(marcador=marcador):
                self.assertIn(marcador, texto)

    def test_pipeline_rag_descrito(self):
        texto = README.read_text(encoding="utf-8")
        for marcador in ("Pipeline de ingestão", "Pipeline de recuperação", "answer_question"):
            with self.subTest(marcador=marcador):
                self.assertIn(marcador, texto)
