"""Testes da issue #51 — Editar e excluir documentos (US12, US13, RN07).

Cobre os critérios de aceitação:
- edição valida como o upload e reindexa somente ao trocar o arquivo (RN07);
- exclusão remove documento, chunks e arquivo físico; o documento sai da
  busca (RN07);
- edição e exclusão restritas a administradores (RN01);
- a exclusão exige POST, com confirmação no cliente (hx-confirm).
"""

import shutil
import tempfile
from unittest import mock

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import User
from apps.knowledge.models import Chunk, Document
from apps.rag.ingestion import ingest_document
from apps.rag.retriever import searchable_chunks

ARQUIVO_PDF = b"%PDF-1.4\nconteudo de teste do pdf\n"
TEXTO = ("Política de devolução: o cliente pode devolver em até 7 dias. " * 30).encode()


def _fake_create(**kwargs):
    """Responde com um vetor por texto enviado (formato devolvido pelo SDK)."""
    response = mock.Mock()
    response.model_dump.return_value = {
        "data": [
            {"index": i, "embedding": [0.1] * settings.EMBEDDING_DIMENSIONS}
            for i in range(len(kwargs["input"]))
        ]
    }
    return response


class BaseCrudTestCase(TestCase):
    """Base com mídia temporária, API de embeddings mockada e usuários de cada papel."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.media_root = tempfile.mkdtemp()
        cls._media = override_settings(MEDIA_ROOT=cls.media_root, EMBEDDING_MAX_RETRIES=0)
        cls._media.enable()
        cls.addClassCleanup(cls._media.disable)
        cls.addClassCleanup(shutil.rmtree, cls.media_root, ignore_errors=True)

    def setUp(self):
        self.admin = User.objects.create_user(
            username="admin",
            name="Administrador",
            email="admin@nexus.test",
            password="senha-forte-123",
            role=User.Role.ADMINISTRADOR,
        )
        self.cliente = User.objects.create_user(
            username="cliente",
            name="Cliente",
            email="cliente@nexus.test",
            password="senha-forte-123",
            role=User.Role.CLIENTE,
        )
        self.url_lista = reverse("knowledge:document_list")

        # API de embeddings mockada: a indexação roda sem rede nem chave.
        patcher = mock.patch("apps.rag.embeddings._get_client")
        cliente = patcher.start()
        cliente.return_value.embeddings.create.side_effect = _fake_create
        self.addCleanup(patcher.stop)

    @staticmethod
    def arquivo(nome, conteudo, content_type):
        return SimpleUploadedFile(nome, conteudo, content_type=content_type)

    def criar_documento(self, nome="politica.pdf", conteudo=ARQUIVO_PDF, tipo="application/pdf"):
        """Cria um documento real com o arquivo gravado em MEDIA_ROOT."""
        return Document.objects.create(
            arquivo=self.arquivo(nome, conteudo, tipo),
            enviado_por=self.admin,
        )

    def url_editar(self, documento):
        return reverse("knowledge:document_edit", args=[documento.pk])

    def url_excluir(self, documento):
        return reverse("knowledge:document_delete", args=[documento.pk])


class PermissaoTests(BaseCrudTestCase):
    """RN01 — edição e exclusão restritas a administradores."""

    def setUp(self):
        super().setUp()
        self.documento = self.criar_documento()

    def test_nao_autenticado_recebe_403(self):
        """Visitante sem sessão não edita nem exclui."""
        resposta = self.client.get(self.url_editar(self.documento))
        self.assertEqual(resposta.status_code, 403)
        self.assertContains(resposta, "Acesso restrito", status_code=403)

        resposta = self.client.post(self.url_excluir(self.documento))
        self.assertEqual(resposta.status_code, 403)
        self.assertTrue(Document.objects.filter(pk=self.documento.pk).exists())

    def test_cliente_sem_papel_recebe_403(self):
        """Usuário autenticado sem papel administrador recebe 403 (RN01)."""
        self.client.login(username="cliente", password="senha-forte-123")

        resposta = self.client.get(self.url_editar(self.documento))
        self.assertEqual(resposta.status_code, 403)

        resposta = self.client.post(self.url_editar(self.documento), {"title": "Hackeado"})
        self.assertEqual(resposta.status_code, 403)
        self.documento.refresh_from_db()
        self.assertNotEqual(self.documento.title, "Hackeado")

        resposta = self.client.post(self.url_excluir(self.documento))
        self.assertEqual(resposta.status_code, 403)
        self.assertTrue(Document.objects.filter(pk=self.documento.pk).exists())


class EdicaoTests(BaseCrudTestCase):
    """US12 — edição de título e troca de arquivo, com reindexação (RN07).

    A indexação roda de verdade com a API de embeddings mockada: a troca de
    arquivo substitui os chunks antigos; alterar só o título não reindexa.
    """

    def setUp(self):
        super().setUp()
        self.client.login(username="admin", password="senha-forte-123")

    def test_pagina_de_edicao_exibe_o_formulario(self):
        """O GET mostra o formulário com o título atual do documento."""
        documento = self.criar_documento()

        resposta = self.client.get(self.url_editar(documento))

        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "Editar documento")
        self.assertContains(resposta, "politica")

    def test_editar_titulo_sem_trocar_arquivo_nao_reindexa(self):
        """Só o título: os chunks permanecem intactos (RN07)."""
        documento = self.criar_documento("politica.txt", TEXTO, "text/plain")
        ingest_document(documento)
        antigos = set(documento.chunks.values_list("pk", flat=True))
        self.assertTrue(antigos)

        resposta = self.client.post(self.url_editar(documento), {"title": "Política atualizada"})

        self.assertEqual(resposta.status_code, 302)
        documento.refresh_from_db()
        self.assertEqual(documento.title, "Política atualizada")
        self.assertEqual(documento.status, Document.Status.INDEXADO)
        self.assertEqual(set(documento.chunks.values_list("pk", flat=True)), antigos)

    def test_troca_de_arquivo_reindexa_e_substitui_chunks(self):
        """Troca de arquivo reindexa e remove os chunks antigos (RN07)."""
        documento = self.criar_documento("politica.txt", TEXTO, "text/plain")
        ingest_document(documento)
        antigos = set(documento.chunks.values_list("pk", flat=True))
        self.assertTrue(antigos)

        novo = self.arquivo(
            "nova-politica.txt",
            ("Nova política de trocas e devoluções. " * 20).encode(),
            "text/plain",
        )
        resposta = self.client.post(
            self.url_editar(documento),
            {"title": "Nova politica", "arquivo": novo},
        )

        self.assertEqual(resposta.status_code, 302)
        documento.refresh_from_db()
        self.assertEqual(documento.title, "Nova politica")
        self.assertEqual(documento.status, Document.Status.INDEXADO)
        self.assertTrue(documento.arquivo.name.endswith("nova-politica.txt"))
        novos = set(documento.chunks.values_list("pk", flat=True))
        self.assertTrue(novos)
        # RN07: os chunks antigos deram lugar aos novos e saem da busca.
        self.assertFalse(antigos & novos)
        self.assertFalse(searchable_chunks().filter(pk__in=antigos).exists())
        self.assertTrue(searchable_chunks().filter(document=documento).exists())

    def test_edicao_valida_formato_do_arquivo(self):
        """A edição usa as mesmas validações do upload (formato do MVP)."""
        documento = self.criar_documento()
        imagem = self.arquivo("foto.png", b"\x89PNG", "image/png")
        nome_original = documento.arquivo.name

        resposta = self.client.post(
            self.url_editar(documento),
            {"title": "Sem troca", "arquivo": imagem},
        )

        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "Formato n")
        self.assertNotContains(resposta, "Traceback")
        documento.refresh_from_db()
        self.assertEqual(documento.title, "politica")
        self.assertEqual(documento.arquivo.name, nome_original)

    @override_settings(KNOWLEDGE_MAX_UPLOAD_MB=1)
    def test_edicao_valida_tamanho_do_arquivo(self):
        """A edição respeita o limite configurado por variável de ambiente."""
        documento = self.criar_documento()
        grande = self.arquivo("grande.txt", b"0" * (1024 * 1024 + 1), "text/plain")
        nome_original = documento.arquivo.name

        resposta = self.client.post(
            self.url_editar(documento),
            {"title": "Sem troca", "arquivo": grande},
        )

        self.assertContains(resposta, "muito grande")
        documento.refresh_from_db()
        self.assertEqual(documento.arquivo.name, nome_original)

    def test_edicao_htmx_retorna_hx_redirect(self):
        """A resposta HTMX instrui o navegador a recarregar a listagem."""
        documento = self.criar_documento()

        resposta = self.client.post(
            self.url_editar(documento),
            {"title": "Atualizado"},
            headers={"HX-Request": "true"},
        )

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta["HX-Redirect"], self.url_lista)

    def test_edicao_htmx_invalida_devolve_parcial_com_erros(self):
        """Erro de validação volta como parcial HTMX, sem redirecionar."""
        documento = self.criar_documento()
        imagem = self.arquivo("foto.png", b"\x89PNG", "image/png")

        resposta = self.client.post(
            self.url_editar(documento),
            {"title": "Sem troca", "arquivo": imagem},
            headers={"HX-Request": "true"},
        )

        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "Formato n")
        self.assertNotIn("HX-Redirect", resposta.headers)


class ExclusaoTests(BaseCrudTestCase):
    """US13 — exclusão com confirmação remove documento, chunks e arquivo (RN07)."""

    def setUp(self):
        super().setUp()
        self.client.login(username="admin", password="senha-forte-123")
        self.documento = self.criar_documento()
        self.documento.chunks.create(content="trecho indexado")
        self.nome_arquivo = self.documento.arquivo.name
        self.storage = self.documento.arquivo.storage

    def test_exclusao_remove_documento_chunks_e_arquivo(self):
        """O POST exclui o registro, os chunks (cascade) e o arquivo físico."""
        resposta = self.client.post(self.url_excluir(self.documento), follow=True)

        self.assertEqual(resposta.status_code, 200)
        self.assertFalse(Document.objects.exists())
        self.assertEqual(Chunk.objects.count(), 0)
        # O arquivo sai de MEDIA_ROOT junto com o documento (RN07).
        self.assertFalse(self.storage.exists(self.nome_arquivo))
        # Mensagem de sucesso exibida na listagem.
        self.assertContains(resposta, "excluído")

    def test_documento_excluido_sai_da_busca(self):
        """RN07: excluído, o documento deixa de aparecer na busca vetorial."""
        documento = self.criar_documento()
        documento.status = Document.Status.INDEXADO
        documento.save(update_fields=["status"])
        documento.chunks.create(
            content="trecho para a busca",
            embedding=[0.1] * settings.EMBEDDING_DIMENSIONS,
        )
        self.assertTrue(searchable_chunks().exists())

        self.client.post(self.url_excluir(documento))

        self.assertFalse(searchable_chunks().exists())

    def test_get_nao_exclui(self):
        """Sem POST não há exclusão: o GET responde 405 (confirmação)."""
        resposta = self.client.get(self.url_excluir(self.documento))

        self.assertEqual(resposta.status_code, 405)
        self.assertTrue(Document.objects.filter(pk=self.documento.pk).exists())
        self.assertEqual(Chunk.objects.count(), 1)

    def test_exclusao_htmx_retorna_hx_redirect(self):
        """A resposta HTMX instrui o navegador a recarregar a listagem."""
        resposta = self.client.post(
            self.url_excluir(self.documento),
            headers={"HX-Request": "true"},
        )

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta["HX-Redirect"], self.url_lista)
        self.assertFalse(Document.objects.exists())
