"""Testes de documentação (Sprint 06, issue #25).

Protegem os critérios de aceitação que são verificáveis mecanicamente:
as tabelas de variáveis de ambiente da seção 7.3 do README precisam continuar
alinhadas ao `.env.example` (nos dois sentidos), e os links do README
precisam apontar para arquivos que existem.

Usam `SimpleTestCase` e não consultam o banco — mas `python manage.py test`
cria o banco de teste da suíte inteira, então o PostgreSQL precisa estar
rodando mesmo para estes testes.
"""

import re
from pathlib import Path

from django.test import SimpleTestCase

RAIZ = Path(__file__).resolve().parent.parent
README = RAIZ / "README.md"
ENV_EXAMPLE = RAIZ / ".env.example"
DECISOES = RAIZ / "docs" / "decisoes.md"
SETTINGS = RAIZ / "config" / "settings.py"


def ler(caminho: Path) -> str:
    # utf-8-sig descarta um BOM, que esconderia a primeira variável.
    return caminho.read_text(encoding="utf-8-sig")


def secao(texto: str, inicio: str, fim: str) -> str:
    """Trecho entre dois títulos do README (o título final é exclusivo)."""
    comeco = texto.index(inicio)
    return texto[comeco : texto.index(fim, comeco)]


def variaveis_do_env_example() -> set[str]:
    """Nomes das variáveis declaradas no `.env.example` (aceita `export`)."""
    padrao = re.compile(r"^\s*(?:export\s+)?([A-Z][A-Z0-9_]*)\s*=", re.MULTILINE)
    return set(padrao.findall(ler(ENV_EXAMPLE)))


def variaveis_da_tabela_do_readme() -> set[str]:
    """Primeira coluna das tabelas da seção 7.3 do README."""
    tabelas = secao(ler(README), "### 7.3", "### 7.4")
    return set(re.findall(r"^\|\s*`([A-Z][A-Z0-9_]*)`\s*\|", tabelas, re.MULTILINE))


class VariaveisDeAmbienteTests(SimpleTestCase):
    """A seção 7.3 e o `.env.example` devem listar as mesmas variáveis."""

    def test_env_example_foi_lido(self):
        # Protege contra um parse quebrado que passaria silenciosamente.
        self.assertTrue(variaveis_do_env_example())

    def test_tabela_cobre_todo_o_env_example(self):
        faltando = variaveis_do_env_example() - variaveis_da_tabela_do_readme()
        self.assertFalse(faltando, f"Ausentes na seção 7.3: {sorted(faltando)}")

    def test_tabela_nao_documenta_variavel_inexistente(self):
        sobrando = variaveis_da_tabela_do_readme() - variaveis_do_env_example()
        self.assertFalse(sobrando, f"Ausentes no .env.example: {sorted(sobrando)}")

    def test_settings_so_le_variaveis_do_env_example(self):
        lidas = set(re.findall(r'\benv\w*\(\s*"([A-Z][A-Z0-9_]*)"', ler(SETTINGS)))
        self.assertTrue(lidas)
        faltando = lidas - variaveis_do_env_example()
        self.assertFalse(
            faltando,
            f"Lidas em settings.py, ausentes no .env.example: {sorted(faltando)}",
        )


class ReferenciasDoReadmeTests(SimpleTestCase):
    """Os links do README apontam para arquivos que existem."""

    def test_links_locais_existem(self):
        links = re.findall(r"\]\(([^)\s]+)\)", ler(README))
        locais = [
            link.split("#")[0]
            for link in links
            if "://" not in link and not link.startswith(("#", "mailto:"))
        ]
        self.assertTrue(locais)
        for caminho in locais:
            with self.subTest(caminho=caminho):
                self.assertTrue((RAIZ / caminho).exists(), f"{caminho} não existe")

    def test_documento_de_decisoes_tem_as_duas_secoes(self):
        texto = ler(DECISOES)
        for titulo in ("## 1. Decisões registradas", "## 2. Decisões pendentes"):
            with self.subTest(titulo=titulo):
                self.assertRegex(texto, rf"(?m)^{re.escape(titulo)}\s*$")

    def test_secao_de_execucao_tem_os_passos(self):
        execucao = secao(ler(README), "## 7. Como rodar", "### 7.3")
        for passo in ("docker compose up -d db", "manage.py migrate", "manage.py runserver"):
            with self.subTest(passo=passo):
                self.assertIn(passo, execucao)

    def test_pipeline_rag_descrito(self):
        texto = ler(README)
        for marcador in ("Pipeline de ingestão", "Pipeline de recuperação", "answer_question"):
            with self.subTest(marcador=marcador):
                self.assertIn(marcador, texto)
