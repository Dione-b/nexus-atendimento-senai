"""Testes do módulo de extração e chunking (issue #6)."""

import os
from pathlib import Path

from django.conf import settings
from django.test import TestCase

from apps.knowledge.models import Document
from apps.rag.chunking import (
    EmptyTextError,
    UnsupportedFileTypeError,
    chunk_text,
    extract_text,
    process_document,
)


BASE_DIR = Path(settings.BASE_DIR)
SAMPLE_PDF = BASE_DIR / "documents" / "sample.pdf"


class ChunkTextTestCase(TestCase):
    def test_texto_vazio_retorna_lista_vazia(self):
        self.assertEqual(chunk_text(""), [])
        self.assertEqual(chunk_text("   \n\n  "), [])

    def test_chunks_nao_vazios(self):
        texto = "Parágrafo um. " * 20 + "\n\n" + "Parágrafo dois. " * 20
        chunks = chunk_text(texto, chunk_size=60, chunk_overlap=10)
        self.assertTrue(len(chunks) > 0)
        for c in chunks:
            self.assertTrue(c.strip(), "chunk vazio encontrado")

    def test_respeita_tamanho_maximo(self):
        texto = "abc " * 500
        chunks = chunk_text(texto, chunk_size=100, chunk_overlap=10)
        for c in chunks:
            self.assertLessEqual(len(c), 100)

    def test_sobreposicao_entre_chunks(self):
        texto = "palavra " * 200
        chunks = chunk_text(texto, chunk_size=50, chunk_overlap=10)
        self.assertGreaterEqual(len(chunks), 2)
        # o final de um chunk deve reaparecer no início do próximo
        for i in range(len(chunks) - 1):
            tail = chunks[i][-10:]
            self.assertIn(tail.strip()[:5], chunks[i + 1])

    def test_parametros_invalidos(self):
        with self.assertRaises(ValueError):
            chunk_text("texto", chunk_size=0)
        with self.assertRaises(ValueError):
            chunk_text("texto", chunk_size=10, chunk_overlap=10)
        with self.assertRaises(ValueError):
            chunk_text("texto", chunk_size=10, chunk_overlap=-1)

    def test_preserva_paragrafos(self):
        texto = "Primeiro parágrafo completo.\n\nSegundo parágrafo completo."
        chunks = chunk_text(texto, chunk_size=200, chunk_overlap=10)
        # com tamanho suficiente, deve caber em um único chunk
        self.assertEqual(len(chunks), 1)
        self.assertIn("Primeiro parágrafo", chunks[0])
        self.assertIn("Segundo parágrafo", chunks[0])


class ExtractTextTestCase(TestCase):
    def test_txt(self):
        data = b"Ola mundo.\nSegunda linha."
        self.assertEqual(extract_text(data, filename="a.txt"), "Ola mundo.\nSegunda linha.")

    def test_md(self):
        data = b"# Titulo\n\nParagrafo markdown."
        self.assertEqual(extract_text(data, filename="a.md"), "# Titulo\n\nParagrafo markdown.")

    def test_tipo_nao_suportado(self):
        with self.assertRaises(UnsupportedFileTypeError):
            extract_text(b"x", filename="a.docx")

    def test_pdf_fixo(self):
        self.assertTrue(SAMPLE_PDF.is_file(), "PDF de teste ausente")
        text = extract_text(SAMPLE_PDF)
        self.assertIn("Hello World", text)
        self.assertIn("test document", text)

    def test_pdf_bytes(self):
        data = SAMPLE_PDF.read_bytes()
        text = extract_text(data, filename="sample.pdf")
        self.assertIn("Hello World", text)


class ProcessDocumentTestCase(TestCase):
    def _make_doc(self, title="Doc teste"):
        return Document.objects.create(title=title, status=Document.Status.PENDENTE)

    def test_processa_pdf_fixo_gera_chunks(self):
        doc = self._make_doc()
        created = process_document(doc, source=SAMPLE_PDF)
        self.assertGreater(len(created), 0)
        doc.refresh_from_db()
        # sem texto? não; status não vira erro
        self.assertNotEqual(doc.status, Document.Status.ERRO)
        for c in doc.chunks.all():
            self.assertTrue(c.content.strip())
            self.assertIsNone(c.embedding)  # embedding é issue #7

    def test_idempotencia_nao_duplica(self):
        doc = self._make_doc()
        process_document(doc, source=SAMPLE_PDF)
        first = doc.chunks.count()
        process_document(doc, source=SAMPLE_PDF)
        self.assertEqual(doc.chunks.count(), first)

    def test_documento_sem_texto_fica_erro(self):
        doc = self._make_doc()
        # PDF vazio (sem páginas com texto)
        empty_pdf = BASE_DIR / "documents" / "empty.pdf"
        # gera um PDF sem texto
        self._make_empty_pdf(empty_pdf)
        try:
            created = process_document(doc, source=empty_pdf)
            self.assertEqual(created, [])
            doc.refresh_from_db()
            self.assertEqual(doc.status, Document.Status.ERRO)
        finally:
            if empty_pdf.exists():
                empty_pdf.unlink()

    def _make_empty_pdf(self, path):
        # PDF com uma página em branco
        content = b"BT ET"
        objects = []
        objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
        objects.append(b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n")
        objects.append(b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << >> >>\nendobj\n")
        objects.append(b"4 0 obj\n<< /Length 5 >>\nstream\nBT ET\nendstream\nendobj\n")
        body = b"%PDF-1.4\n"
        offsets = []
        for o in objects:
            offsets.append(len(body))
            body += o
        xref_pos = len(body)
        xref = b"xref\n0 %d\n" % (len(objects) + 1)
        xref += b"0000000000 65535 f \n"
        for off in offsets:
            xref += b"%010d 00000 n \n" % off
        trailer = b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
            len(objects) + 1,
            xref_pos,
        )
        path.write_bytes(body + xref + trailer)
