"""Testes da issue #8 — Indexação vetorial e estado de indexação (US14, RN02, RN07).

Usam o PostgreSQL + pgvector (docker compose up -d) e mockam a API de
embeddings para não depender de chave nem de rede.
"""

import shutil
import tempfile
from unittest import mock

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

import httpx2
from openai import APIStatusError, AuthenticationError, RateLimitError

from apps.accounts.models import User
from apps.knowledge.models import Document
from apps.rag.ingestion import ingest_document
from apps.rag.retriever import searchable_chunks

TEXTO = ("Política de devolução: o cliente pode devolver em até 7 dias. " * 30).encode()

# Exceção do SDK correspondente a cada status HTTP testado.
_EXCECOES = {
    401: AuthenticationError,
    429: RateLimitError,
}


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


def _fake_error(status_code, text="erro"):
    """Exceção do SDK com o status HTTP informado (401, 429, 503...)."""
    requisicao = httpx2.Request(
        "POST", settings.EMBEDDING_BASE_URL.rstrip("/") + "/embeddings"
    )
    resposta = httpx2.Response(status_code, request=requisicao, text=text)
    classe = _EXCECOES.get(status_code, APIStatusError)
    return classe(text, response=resposta, body=None)


class BaseIngestaoTestCase(TestCase):
    """Mídia temporária e API de embeddings mockada."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.media_root = tempfile.mkdtemp()
        cls._media = override_settings(MEDIA_ROOT=cls.media_root, EMBEDDING_MAX_RETRIES=0)
        cls._media.enable()
        cls.addClassCleanup(cls._media.disable)
        cls.addClassCleanup(shutil.rmtree, cls.media_root, ignore_errors=True)

    def setUp(self):
        cliente = mock.Mock()
        cliente.embeddings.create.side_effect = _fake_create
        self.post = cliente.embeddings.create
        patcher = mock.patch("apps.rag.embeddings._get_client", return_value=cliente)
        patcher.start()
        self.addCleanup(patcher.stop)

    def criar_documento(self, nome="politica.txt", conteudo=TEXTO):
        return Document.objects.create(arquivo=SimpleUploadedFile(nome, conteudo))


class IngestDocumentTests(BaseIngestaoTestCase):
    """Fluxo extração → chunking → embeddings e transições de status."""

    def test_sucesso_marca_indexado_com_vetores(self):
        documento = self.criar_documento()

        self.assertTrue(ingest_document(documento))

        documento.refresh_from_db()
        self.assertEqual(documento.status, Document.Status.INDEXADO)
        self.assertEqual(documento.error_message, "")
        self.assertTrue(documento.chunks.exists())
        self.assertFalse(documento.chunks.filter(embedding__isnull=True).exists())

    def test_falha_da_api_marca_erro_sem_chunks_sem_vetor(self):
        documento = self.criar_documento()
        self.post.side_effect = _fake_error(401, "unauthorized")

        self.assertFalse(ingest_document(documento))

        documento.refresh_from_db()
        self.assertEqual(documento.status, Document.Status.ERRO)
        # Mensagem clara para o administrador, sem a resposta crua da API.
        self.assertIn("Chave da API de embeddings", documento.error_message)
        self.assertNotIn("unauthorized", documento.error_message)
        self.assertFalse(documento.chunks.filter(embedding__isnull=True).exists())

    def test_arquivo_sem_texto_marca_erro(self):
        documento = self.criar_documento("vazio.txt", b"   \n  ")

        self.assertFalse(ingest_document(documento))

        documento.refresh_from_db()
        self.assertEqual(documento.status, Document.Status.ERRO)
        self.assertIn("texto selecionável", documento.error_message)
        self.post.assert_not_called()

    def test_pdf_corrompido_mostra_mensagem_clara(self):
        documento = self.criar_documento("corrompido.pdf", b"%PDF-1.7\n\x00\x01 truncado")

        self.assertFalse(ingest_document(documento))

        documento.refresh_from_db()
        self.assertEqual(documento.status, Document.Status.ERRO)
        self.assertIn("corrompido ou incompleto", documento.error_message)

    def test_reindexacao_e_idempotente(self):
        documento = self.criar_documento()
        ingest_document(documento)
        total = documento.chunks.count()

        ingest_document(documento)

        self.assertEqual(documento.chunks.count(), total)
        documento.refresh_from_db()
        self.assertEqual(documento.status, Document.Status.INDEXADO)


class SearchableChunksTests(BaseIngestaoTestCase):
    """Critério: só documentos indexados participam da busca (RN02, RN07)."""

    def test_apenas_documentos_indexados(self):
        indexado = self.criar_documento("indexado.txt")
        ingest_document(indexado)

        pendente = self.criar_documento("pendente.txt")
        pendente.chunks.create(content="trecho pendente")

        com_erro = self.criar_documento("erro.txt")
        ingest_document(com_erro)
        Document.objects.filter(pk=com_erro.pk).update(status=Document.Status.ERRO)

        documentos = set(searchable_chunks().values_list("document_id", flat=True))
        self.assertEqual(documentos, {indexado.pk})

    def test_documento_excluido_sai_da_busca(self):
        documento = self.criar_documento()
        ingest_document(documento)
        self.assertTrue(searchable_chunks().exists())

        documento.delete()

        self.assertFalse(searchable_chunks().exists())


class UploadIndexaTests(BaseIngestaoTestCase):
    """O upload dispara a indexação e a lista mostra o estado (US14)."""

    def setUp(self):
        super().setUp()
        User.objects.create_user(
            username="admin",
            name="Administrador",
            email="admin@nexus.test",
            password="senha-forte-123",
            role=User.Role.ADMINISTRADOR,
        )
        self.client.login(username="admin", password="senha-forte-123")

    def test_upload_indexa_e_lista_mostra_status(self):
        arquivo = SimpleUploadedFile("politica.txt", TEXTO, content_type="text/plain")
        self.client.post(reverse("knowledge:document_upload"), {"arquivo": arquivo})

        documento = Document.objects.get()
        self.assertEqual(documento.status, Document.Status.INDEXADO)
        listagem = self.client.get(reverse("knowledge:document_list"))
        self.assertContains(listagem, "Indexado")
        self.assertContains(listagem, "trecho")


class AdminIndexacaoTests(BaseIngestaoTestCase):
    """Admin: troca de arquivo reindexa (RN07) e ação "Reindexar"."""

    def setUp(self):
        super().setUp()
        User.objects.create_superuser(
            username="root",
            name="Root",
            email="root@nexus.test",
            password="senha-forte-123",
            role=User.Role.ADMINISTRADOR,
        )
        self.client.login(username="root", password="senha-forte-123")

    def test_troca_de_arquivo_substitui_chunks(self):
        documento = self.criar_documento()
        ingest_document(documento)
        antigos = set(documento.chunks.values_list("pk", flat=True))

        url = reverse("admin:knowledge_document_change", args=[documento.pk])
        novo = SimpleUploadedFile("nova.txt", b"Nova politica de trocas. " * 10)
        resposta = self.client.post(url, {
            "title": documento.title,
            "arquivo": novo,
            "chunks-TOTAL_FORMS": "0",
            "chunks-INITIAL_FORMS": "0",
        })

        self.assertEqual(resposta.status_code, 302)
        documento.refresh_from_db()
        self.assertEqual(documento.status, Document.Status.INDEXADO)
        novos = set(documento.chunks.values_list("pk", flat=True))
        self.assertTrue(novos)
        self.assertFalse(antigos & novos)
        self.assertFalse(searchable_chunks().filter(pk__in=antigos).exists())

    def _post_admin(self, url, dados):
        dados.update({"chunks-TOTAL_FORMS": "0", "chunks-INITIAL_FORMS": "0"})
        return self.client.post(url, dados)

    @override_settings(KNOWLEDGE_MAX_UPLOAD_MB=1)
    def test_admin_recusa_arquivo_acima_do_limite(self):
        grande = SimpleUploadedFile("grande.txt", b"0" * (1024 * 1024 + 1), "text/plain")

        resposta = self._post_admin(
            reverse("admin:knowledge_document_add"), {"arquivo": grande}
        )

        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "muito grande")
        self.assertFalse(Document.objects.exists())

    def test_admin_recusa_formato_invalido(self):
        imagem = SimpleUploadedFile("foto.png", b"\x89PNG", "image/png")

        resposta = self._post_admin(
            reverse("admin:knowledge_document_add"), {"arquivo": imagem}
        )

        self.assertContains(resposta, "Formato n")
        self.assertFalse(Document.objects.exists())

    def test_admin_edita_titulo_sem_trocar_arquivo(self):
        documento = self.criar_documento()
        ingest_document(documento)
        chunks = set(documento.chunks.values_list("pk", flat=True))

        url = reverse("admin:knowledge_document_change", args=[documento.pk])
        resposta = self._post_admin(url, {"title": "Novo título"})

        self.assertEqual(resposta.status_code, 302)
        documento.refresh_from_db()
        self.assertEqual(documento.title, "Novo título")
        # Sem troca de arquivo, não reindexa.
        self.assertEqual(set(documento.chunks.values_list("pk", flat=True)), chunks)

    def test_acao_reindexar(self):
        documento = self.criar_documento()

        self.client.post(reverse("admin:knowledge_document_changelist"), {
            "action": "reindexar",
            "_selected_action": [documento.pk],
        })

        documento.refresh_from_db()
        self.assertEqual(documento.status, Document.Status.INDEXADO)
