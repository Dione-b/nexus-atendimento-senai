"""Testes de gerenciamento de sessões e contexto do Telegram (issue #19).

Cobre os critérios de aceitação da Sprint 05 (US08, US09, RN05, RN06):
- mensagens seguidas mantêm contexto entre si na mesma conversa ativa;
- comando ``/novo`` encerra a sessão atual e inicia nova conversa limpa;
- comando ``/historico`` exibe mensagens recentes da conversa ativa do usuário;
- sessões inativas são encerradas automaticamente pelo timeout configurável;
- não há vazamento de histórico ou sessão entre usuários distintos (RN05).
"""

from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from apps.conversations.models import Conversation, Message
from apps.knowledge.models import Chunk, Document
from apps.rag.generator import GenerationResult
from apps.rag.pipeline import PipelineResult, Source
from apps.telegram import handlers, sessions
from apps.telegram.models import TelegramSession

RAIZ_PROJETO = Path(__file__).resolve().parent.parent


def _vetor(posicao=0):
    vetor = [0.0] * settings.EMBEDDING_DIMENSIONS
    vetor[posicao] = 1.0
    return vetor


def _update(chat_id: int, text: str, user_id: int | None = None, first_name: str = "Cliente"):
    return {
        "update_id": 1,
        "message": {
            "message_id": 1,
            "chat": {"id": chat_id, "type": "private"},
            "from": {
                "id": user_id if user_id is not None else chat_id,
                "first_name": first_name,
            },
            "text": text,
        },
    }


class TelegramSessionHelpersTestCase(SimpleTestCase):
    """Testes unitários de reconhecimento de comandos, formatação e .env.example."""

    def test_is_new_command_reconhece_variacoes(self):
        self.assertTrue(handlers.is_new_command("/novo"))
        self.assertTrue(handlers.is_new_command("  /novo  "))
        self.assertTrue(handlers.is_new_command("/NOVO"))
        self.assertTrue(handlers.is_new_command("/novo@nexus_bot"))
        self.assertFalse(handlers.is_new_command("/novos"))
        self.assertFalse(handlers.is_new_command("novo"))
        self.assertFalse(handlers.is_new_command(""))

    def test_is_history_command_reconhece_variacoes(self):
        self.assertTrue(handlers.is_history_command("/historico"))
        self.assertTrue(handlers.is_history_command("  /HISTORICO  "))
        self.assertTrue(handlers.is_history_command("/historico@nexus_bot"))
        self.assertFalse(handlers.is_history_command("/historicos"))
        self.assertFalse(handlers.is_history_command("historico"))
        self.assertFalse(handlers.is_history_command(""))

    def test_format_history_vazio_e_preenchido(self):
        self.assertEqual(handlers.format_history([]), handlers.EMPTY_HISTORY_MESSAGE)

        mensagens = [
            Message(role=Message.Role.USER, content="Qual o prazo de devolução?"),
            Message(role=Message.Role.ASSISTANT, content="O prazo é de 30 dias."),
        ]
        formatado = handlers.format_history(mensagens)
        self.assertIn("Você: Qual o prazo de devolução?", formatado)
        self.assertIn("Assistente: O prazo é de 30 dias.", formatado)

    def test_format_pipeline_reply_inclui_fontes_unicas(self):
        resultado = PipelineResult(
            text="O prazo de devolução é de 30 dias [Fonte 1].",
            sources=[
                Source(
                    document="Política de Devolução",
                    chunk_id=1,
                    content="30 dias",
                    similarity=0.92,
                ),
                Source(
                    document="Política de Devolução",
                    chunk_id=2,
                    content="Sem custo",
                    similarity=0.85,
                ),
            ],
            insufficient=False,
            fallback=False,
        )
        texto = handlers.format_pipeline_reply(resultado)
        self.assertIn("O prazo de devolução é de 30 dias [Fonte 1].", texto)
        self.assertIn("Fontes:", texto)
        self.assertEqual(texto.count("Política de Devolução"), 1)

    def test_env_example_declara_variaveis_de_sessao_telegram(self):
        conteudo = (RAIZ_PROJETO / ".env.example").read_text(encoding="utf-8")
        self.assertIn("TELEGRAM_SESSION_TIMEOUT_MINUTES=", conteudo)
        self.assertIn("TELEGRAM_HISTORY_MAX_MESSAGES=", conteudo)


class TelegramSessionContextTestCase(TestCase):
    """Testes de integração de sessões, contexto, /novo, /historico, timeout e RN05."""

    def setUp(self):
        self.documento = Document.objects.create(
            title="Política de Devolução",
            status=Document.Status.INDEXADO,
        )
        self.chunk = Chunk.objects.create(
            document=self.documento,
            content="O prazo de devolução é de 30 dias após o recebimento.",
            embedding=_vetor(0),
        )

    def _chunk_mock(self):
        return [
            {
                "chunk_id": self.chunk.pk,
                "content": self.chunk.content,
                "source": self.documento.title,
                "score": 0.93,
            }
        ]

    @patch("apps.telegram.handlers.client.send_message")
    @patch("apps.rag.pipeline.generator.generate_answer")
    @patch("apps.rag.pipeline.retriever.retrieve")
    def test_mensagens_seguidas_mantem_contexto_na_mesma_conversa(
        self, mock_retrieve, mock_generate, mock_send
    ):
        mock_retrieve.return_value = self._chunk_mock()
        mock_generate.side_effect = [
            GenerationResult(
                text="O prazo de devolução é de 30 dias [Fonte 1].",
                model="claude-test",
                latency_ms=10,
            ),
            GenerationResult(
                text="Sim, o frete de devolução dentro dos 30 dias é gratuito [Fonte 1].",
                model="claude-test",
                latency_ms=12,
            ),
        ]

        handlers.handle_update(
            _update(chat_id=1001, text="Qual o prazo de devolução?", user_id=501)
        )
        handlers.handle_update(
            _update(chat_id=1001, text="E o frete dessa devolução é grátis?", user_id=501)
        )

        # Mesma sessão ativa e mesma conversa Telegram (US08)
        sessoes = TelegramSession.objects.filter(chat_id=1001)
        self.assertEqual(sessoes.count(), 1)
        sessao = sessoes.first()
        self.assertTrue(sessao.is_active)
        self.assertEqual(sessao.conversation.channel, Conversation.Channel.TELEGRAM)
        self.assertEqual(sessao.conversation.messages.count(), 4)

        # Na 1ª chamada o histórico está vazio; na 2ª inclui a interação anterior
        primeira_chamada_history = mock_generate.call_args_list[0].args[2]
        segunda_chamada_history = mock_generate.call_args_list[1].args[2]
        self.assertEqual(primeira_chamada_history, [])
        self.assertEqual(len(segunda_chamada_history), 2)
        self.assertEqual(segunda_chamada_history[0]["role"], "user")
        self.assertEqual(segunda_chamada_history[0]["content"], "Qual o prazo de devolução?")
        self.assertEqual(segunda_chamada_history[1]["role"], "assistant")
        self.assertIn("30 dias", segunda_chamada_history[1]["content"])

        # Respostas enviadas ao Telegram com a fonte
        self.assertEqual(mock_send.call_count, 2)
        self.assertIn("Política de Devolução", mock_send.call_args_list[0].kwargs["text"])

    @patch("apps.telegram.handlers.client.send_message")
    @patch("apps.rag.pipeline.generator.generate_answer")
    @patch("apps.rag.pipeline.retriever.retrieve")
    def test_comando_novo_inicia_conversa_sem_misturar_com_anterior(
        self, mock_retrieve, mock_generate, mock_send
    ):
        mock_retrieve.return_value = self._chunk_mock()
        mock_generate.return_value = GenerationResult(
            text="Resposta da base [Fonte 1].",
            model="claude-test",
            latency_ms=10,
        )

        # Primeira conversa
        handlers.handle_update(_update(chat_id=2002, text="Qual a política de devolução?"))
        sessao_antiga = TelegramSession.objects.get(chat_id=2002, is_active=True)

        # Comando /novo encerra a sessão antiga e abre uma nova
        respondeu = handlers.handle_update(_update(chat_id=2002, text="/novo"))
        self.assertTrue(respondeu)
        self.assertEqual(
            mock_send.call_args.kwargs["text"],
            handlers.NEW_CONVERSATION_MESSAGE,
        )

        sessao_antiga.refresh_from_db()
        self.assertFalse(sessao_antiga.is_active)
        self.assertIsNotNone(sessao_antiga.closed_at)

        sessao_nova = TelegramSession.objects.get(chat_id=2002, is_active=True)
        self.assertNotEqual(sessao_antiga.conversation_id, sessao_nova.conversation_id)

        # Nova pergunta não recebe histórico da conversa anterior (US09)
        handlers.handle_update(_update(chat_id=2002, text="Qual o prazo de garantia?"))
        historico_enviado = mock_generate.call_args.args[2]
        self.assertEqual(historico_enviado, [])

        # Mensagens antigas continuam persistidas na conversa antiga para auditoria (RN09)
        self.assertEqual(sessao_antiga.conversation.messages.count(), 2)
        self.assertEqual(sessao_nova.conversation.messages.count(), 2)

    @patch("apps.telegram.handlers.client.send_message")
    @patch("apps.rag.pipeline.generator.generate_answer")
    @patch("apps.rag.pipeline.retriever.retrieve")
    def test_comando_historico_exibe_mensagens_recentes_da_sessao_ativa(
        self, mock_retrieve, mock_generate, mock_send
    ):
        mock_retrieve.return_value = self._chunk_mock()
        mock_generate.return_value = GenerationResult(
            text="O prazo de devolução é de 30 dias.",
            model="claude-test",
            latency_ms=10,
        )

        # Sem conversa ativa ainda
        handlers.handle_update(_update(chat_id=3003, text="/historico"))
        self.assertEqual(mock_send.call_args.kwargs["text"], handlers.EMPTY_HISTORY_MESSAGE)

        # Após uma interação
        handlers.handle_update(_update(chat_id=3003, text="Qual o prazo de devolução?"))
        handlers.handle_update(_update(chat_id=3003, text="/historico"))
        resposta_historico = mock_send.call_args.kwargs["text"]
        self.assertIn("Você: Qual o prazo de devolução?", resposta_historico)
        self.assertIn("Assistente: O prazo de devolução é de 30 dias.", resposta_historico)

        # Após /novo, histórico da nova conversa volta vazio
        handlers.handle_update(_update(chat_id=3003, text="/novo"))
        handlers.handle_update(_update(chat_id=3003, text="/historico"))
        self.assertEqual(mock_send.call_args.kwargs["text"], handlers.EMPTY_HISTORY_MESSAGE)

    @override_settings(TELEGRAM_SESSION_TIMEOUT_MINUTES=15)
    @patch("apps.telegram.handlers.client.send_message")
    @patch("apps.rag.pipeline.generator.generate_answer")
    @patch("apps.rag.pipeline.retriever.retrieve")
    def test_sessao_inativa_e_encerrada_por_tempo_limite_configuravel(
        self, mock_retrieve, mock_generate, mock_send
    ):
        mock_retrieve.return_value = self._chunk_mock()
        mock_generate.return_value = GenerationResult(
            text="Resposta teste.",
            model="claude-test",
            latency_ms=10,
        )

        handlers.handle_update(_update(chat_id=4004, text="Pergunta 1 sobre devolução"))
        sessao_inicial = TelegramSession.objects.get(chat_id=4004, is_active=True)

        # 10 minutos depois (dentro do limite de 15 min) -> mantém a mesma sessão
        TelegramSession.objects.filter(pk=sessao_inicial.pk).update(
            last_activity_at=timezone.now() - timedelta(minutes=10)
        )
        handlers.handle_update(_update(chat_id=4004, text="Pergunta 2 sobre entrega"))
        self.assertEqual(TelegramSession.objects.filter(chat_id=4004).count(), 1)
        self.assertEqual(len(mock_generate.call_args.args[2]), 2)

        # 20 minutos de inatividade (acima de 15 min) -> encerra a anterior e cria nova
        TelegramSession.objects.filter(pk=sessao_inicial.pk).update(
            last_activity_at=timezone.now() - timedelta(minutes=20)
        )
        handlers.handle_update(_update(chat_id=4004, text="Pergunta 3 sobre garantia"))

        sessao_inicial.refresh_from_db()
        self.assertFalse(sessao_inicial.is_active)
        self.assertIsNotNone(sessao_inicial.closed_at)

        sessao_atual = TelegramSession.objects.get(chat_id=4004, is_active=True)
        self.assertNotEqual(sessao_inicial.pk, sessao_atual.pk)
        # Histórico limpo na nova sessão
        self.assertEqual(mock_generate.call_args.args[2], [])

    @override_settings(TELEGRAM_SESSION_TIMEOUT_MINUTES=10)
    def test_close_expired_sessions_encerra_apenas_inativas(self):
        sessao_expirada = sessions.start_new_session(chat_id=5001)
        sessao_recente = sessions.start_new_session(chat_id=5002)

        TelegramSession.objects.filter(pk=sessao_expirada.pk).update(
            last_activity_at=timezone.now() - timedelta(minutes=15)
        )
        TelegramSession.objects.filter(pk=sessao_recente.pk).update(
            last_activity_at=timezone.now() - timedelta(minutes=2)
        )

        encerradas = sessions.close_expired_sessions()

        self.assertEqual(encerradas, 1)
        sessao_expirada.refresh_from_db()
        sessao_recente.refresh_from_db()
        self.assertFalse(sessao_expirada.is_active)
        self.assertTrue(sessao_recente.is_active)

    @patch("apps.telegram.handlers.client.send_message")
    @patch("apps.rag.pipeline.generator.generate_answer")
    @patch("apps.rag.pipeline.retriever.retrieve")
    def test_isolamento_de_sessoes_entre_usuarios_distintos_rn05(
        self, mock_retrieve, mock_generate, mock_send
    ):
        mock_retrieve.return_value = self._chunk_mock()
        mock_generate.return_value = GenerationResult(
            text="Recebido [Fonte 1].",
            model="claude-test",
            latency_ms=10,
        )

        # Usuário A envia mensagem
        handlers.handle_update(
            _update(
                chat_id=6001,
                text="Dúvida sobre devolução do pedido #98765",
                user_id=7001,
                first_name="Alice",
            )
        )

        # Usuário B envia mensagem em paralelo
        handlers.handle_update(
            _update(
                chat_id=6002,
                text="Qual o prazo de garantia?",
                user_id=7002,
                first_name="Bruno",
            )
        )

        sessao_a = TelegramSession.objects.get(chat_id=6001, is_active=True)
        sessao_b = TelegramSession.objects.get(chat_id=6002, is_active=True)

        # Usuários, conversas e sessões completamente separados (RN05)
        self.assertNotEqual(sessao_a.user_id, sessao_b.user_id)
        self.assertNotEqual(sessao_a.conversation_id, sessao_b.conversation_id)

        # Prompt do Usuário B não recebeu nada do Usuário A
        historico_b = mock_generate.call_args.args[2]
        self.assertEqual(historico_b, [])

        # /historico do Usuário B não contém dados do Usuário A
        handlers.handle_update(_update(chat_id=6002, text="/historico", user_id=7002))
        historico_b_texto = mock_send.call_args.kwargs["text"]
        self.assertIn("Qual o prazo de garantia?", historico_b_texto)
        self.assertNotIn("98765", historico_b_texto)

        # /novo do Usuário A não encerra a sessão do Usuário B
        handlers.handle_update(_update(chat_id=6001, text="/novo", user_id=7001))
        sessao_b.refresh_from_db()
        self.assertTrue(sessao_b.is_active)

    @patch("apps.telegram.handlers.client.send_message")
    @patch("apps.rag.pipeline.answer_question")
    def test_comando_desconhecido_nao_chama_pipeline(self, mock_pipeline, mock_send):
        respondeu = handlers.handle_update(_update(chat_id=7007, text="/desconhecido"))
        self.assertTrue(respondeu)
        mock_pipeline.assert_not_called()
        mock_send.assert_called_once_with(
            chat_id=7007,
            text=handlers.UNKNOWN_COMMAND_MESSAGE,
        )
