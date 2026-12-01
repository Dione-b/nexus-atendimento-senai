"""Testes da issue #26 — Painel administrativo completo (US20, US21, US25, RN01).

Cobre os critérios de aceitação:
- Administrador acessa o painel e consulta os atendimentos (US20, US21);
- Somente administrador altera permissões e acessa o painel (US25, RN01).
"""

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.conversations.models import Conversation, Message
from apps.feedback.models import Feedback
from apps.knowledge.models import Chunk, Document
from apps.rag.models import Retrieval


class PainelAdminBaseTestCase(TestCase):
    """Base com usuários de cada papel e rotas do painel administrativo."""

    def setUp(self):
        self.admin = User.objects.create_user(
            username="admin_painel",
            name="Ana Admin",
            email="admin@nexus.test",
            password="senha-forte-123",
            role=User.Role.ADMINISTRADOR,
        )
        self.outro_admin = User.objects.create_user(
            username="outro_admin",
            name="Bruno Admin",
            email="outro.admin@nexus.test",
            password="senha-forte-123",
            role=User.Role.ADMINISTRADOR,
        )
        self.cliente = User.objects.create_user(
            username="cliente_painel",
            name="Carla Cliente",
            email="cliente@nexus.test",
            password="senha-forte-123",
            role=User.Role.CLIENTE,
        )
        self.admin_inativo = User.objects.create_user(
            username="admin_inativo",
            name="Diego Inativo",
            email="inativo@nexus.test",
            password="senha-forte-123",
            role=User.Role.ADMINISTRADOR,
            is_active=False,
        )
        self.superuser = User.objects.create_user(
            username="root_painel",
            name="Root",
            email="root@nexus.test",
            password="senha-forte-123",
            role=User.Role.CLIENTE,
            is_superuser=True,
            is_staff=True,
        )

        self.conversa = Conversation.objects.create(
            user=self.cliente,
            channel=Conversation.Channel.WEB,
        )

        self.url_dashboard = reverse("monitoring:dashboard")
        self.url_atendimentos = reverse("conversations_admin:admin_list")
        self.url_atendimento_detalhe = reverse(
            "conversations_admin:admin_detail", args=[self.conversa.pk]
        )
        self.url_usuarios = reverse("accounts:user_list")
        self.url_alterar_papel = reverse(
            "accounts:user_change_role", args=[self.cliente.pk]
        )


class PainelPermissaoTests(PainelAdminBaseTestCase):
    """RN01 — todas as áreas do painel são restritas a administradores ativos."""

    def test_nao_autenticado_recebe_403_em_todas_as_rotas(self):
        rotas_get = (
            self.url_dashboard,
            self.url_atendimentos,
            self.url_atendimento_detalhe,
            self.url_usuarios,
        )
        for url in rotas_get:
            with self.subTest(url=url):
                resposta = self.client.get(url)
                self.assertEqual(resposta.status_code, 403)
                self.assertContains(resposta, "Acesso restrito", status_code=403)

        resposta_post = self.client.post(
            self.url_alterar_papel, {"role": User.Role.ADMINISTRADOR}
        )
        self.assertEqual(resposta_post.status_code, 403)
        self.cliente.refresh_from_db()
        self.assertEqual(self.cliente.role, User.Role.CLIENTE)

    def test_cliente_recebe_403_em_todas_as_rotas(self):
        self.client.login(username="cliente_painel", password="senha-forte-123")

        for url in (
            self.url_dashboard,
            self.url_atendimentos,
            self.url_atendimento_detalhe,
            self.url_usuarios,
        ):
            with self.subTest(url=url):
                resposta = self.client.get(url)
                self.assertEqual(resposta.status_code, 403)

        resposta_post = self.client.post(
            self.url_alterar_papel, {"role": User.Role.ADMINISTRADOR}
        )
        self.assertEqual(resposta_post.status_code, 403)
        self.cliente.refresh_from_db()
        self.assertEqual(self.cliente.role, User.Role.CLIENTE)

    def test_administrador_inativo_recebe_403(self):
        self.client.force_login(self.admin_inativo)
        resposta = self.client.get(self.url_dashboard)
        self.assertEqual(resposta.status_code, 403)

    def test_administrador_ativo_acessa_painel(self):
        self.client.login(username="admin_painel", password="senha-forte-123")
        resposta = self.client.get(self.url_dashboard)
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "Painel administrativo")

    def test_superusuario_acessa_painel(self):
        self.client.login(username="root_painel", password="senha-forte-123")
        resposta = self.client.get(self.url_dashboard)
        self.assertEqual(resposta.status_code, 200)


class DashboardMetricasTests(PainelAdminBaseTestCase):
    """US20 — dashboard exibe resumo de conversas, documentos e taxa de feedback."""

    def setUp(self):
        super().setUp()
        self.client.login(username="admin_painel", password="senha-forte-123")

    def test_metricas_sem_dados_nao_quebram(self):
        Conversation.objects.all().delete()
        resposta = self.client.get(self.url_dashboard)
        self.assertEqual(resposta.status_code, 200)
        metricas = resposta.context["metricas"]
        self.assertEqual(metricas["total_conversas"], 0)
        self.assertEqual(metricas["documentos_indexados"], 0)
        self.assertEqual(metricas["taxa_feedback"], 0.0)
        self.assertIsNone(metricas["media_feedback"])

    def test_metricas_agregadas_corretamente(self):
        conversa_tg = Conversation.objects.create(
            user=self.cliente,
            channel=Conversation.Channel.TELEGRAM,
        )
        Message.objects.create(
            conversation=self.conversa,
            role=Message.Role.USER,
            content="Qual o prazo de devolução?",
        )
        resp1 = Message.objects.create(
            conversation=self.conversa,
            role=Message.Role.ASSISTANT,
            content="O prazo é de 7 dias corridos.",
        )
        Message.objects.create(
            conversation=conversa_tg,
            role=Message.Role.ASSISTANT,
            content="Posso ajudar com outra dúvida?",
        )
        Feedback.objects.create(message=resp1, rating=5, comment="Muito claro")

        Document.objects.create(
            title="Política de Devolução",
            status=Document.Status.INDEXADO,
            enviado_por=self.admin,
        )
        Document.objects.create(
            title="Manual Pendente",
            status=Document.Status.PENDENTE,
            enviado_por=self.admin,
        )
        Document.objects.create(
            title="Arquivo Corrompido",
            status=Document.Status.ERRO,
            enviado_por=self.admin,
        )

        resposta = self.client.get(self.url_dashboard)
        self.assertEqual(resposta.status_code, 200)
        metricas = resposta.context["metricas"]

        self.assertEqual(metricas["total_conversas"], 2)
        self.assertEqual(metricas["conversas_web"], 1)
        self.assertEqual(metricas["conversas_telegram"], 1)
        self.assertEqual(metricas["total_mensagens"], 3)
        self.assertEqual(metricas["total_documentos"], 3)
        self.assertEqual(metricas["documentos_indexados"], 1)
        self.assertEqual(metricas["documentos_pendentes"], 1)
        self.assertEqual(metricas["documentos_erro"], 1)
        # 1 de 2 respostas do assistente foi avaliada -> 50.0%
        self.assertEqual(metricas["taxa_feedback"], 50.0)
        self.assertEqual(metricas["media_feedback"], 5.0)
        self.assertEqual(metricas["total_feedbacks"], 1)


class ConsultaAtendimentosTests(PainelAdminBaseTestCase):
    """US21 — administrador consulta lista e detalhe dos atendimentos."""

    def setUp(self):
        super().setUp()
        self.client.login(username="admin_painel", password="senha-forte-123")
        self.conversa_tg = Conversation.objects.create(
            user=self.outro_admin,
            channel=Conversation.Channel.TELEGRAM,
        )
        self.msg_user = Message.objects.create(
            conversation=self.conversa,
            role=Message.Role.USER,
            content="Como funciona a garantia estendida?",
        )
        self.msg_assistant = Message.objects.create(
            conversation=self.conversa,
            role=Message.Role.ASSISTANT,
            content="A garantia estendida cobre 12 meses adicionais.",
        )
        doc = Document.objects.create(
            title="Termo de Garantia",
            status=Document.Status.INDEXADO,
        )
        chunk = Chunk.objects.create(
            document=doc,
            content="Garantia estendida de 12 meses.",
        )
        Retrieval.objects.create(
            message=self.msg_assistant,
            chunk=chunk,
            similarity=0.92,
        )
        Feedback.objects.create(
            message=self.msg_assistant,
            rating=4,
            comment="Boa resposta",
        )

    def test_lista_e_filtra_atendimentos_por_canal_e_busca(self):
        resposta = self.client.get(self.url_atendimentos)
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, f"Conversa #{self.conversa.pk}")
        self.assertContains(resposta, f"Conversa #{self.conversa_tg.pk}")

        resposta_web = self.client.get(self.url_atendimentos, {"canal": "web"})
        self.assertContains(resposta_web, f"Conversa #{self.conversa.pk}")
        self.assertNotContains(resposta_web, f"Conversa #{self.conversa_tg.pk}")

        resposta_busca = self.client.get(
            self.url_atendimentos,
            {"q": "garantia"},
            headers={"HX-Request": "true"},
        )
        self.assertEqual(resposta_busca.status_code, 200)
        self.assertContains(resposta_busca, f"Conversa #{self.conversa.pk}")
        self.assertNotContains(resposta_busca, "<html")

    def test_detalhe_exibe_mensagens_fontes_e_feedback(self):
        resposta = self.client.get(self.url_atendimento_detalhe)
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "Como funciona a garantia estendida?")
        self.assertContains(resposta, "A garantia estendida cobre 12 meses adicionais.")
        self.assertContains(resposta, "Termo de Garantia")
        self.assertContains(resposta, "Boa resposta")


class GestaoUsuariosPapeisTests(PainelAdminBaseTestCase):
    """US25 — gestão de usuários e alteração de papéis (administrador x cliente)."""

    def setUp(self):
        super().setUp()
        self.client.login(username="admin_painel", password="senha-forte-123")

    def test_lista_e_filtra_usuarios(self):
        resposta = self.client.get(self.url_usuarios)
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "Carla Cliente")
        self.assertContains(resposta, "Ana Admin")

        resposta_htmx = self.client.get(
            self.url_usuarios,
            {"papel": User.Role.CLIENTE, "q": "Carla"},
            headers={"HX-Request": "true"},
        )
        self.assertEqual(resposta_htmx.status_code, 200)
        self.assertContains(resposta_htmx, "Carla Cliente")
        self.assertNotContains(resposta_htmx, "Ana Admin")
        self.assertNotContains(resposta_htmx, "<html")

    def test_promover_cliente_para_administrador_post_tradicional(self):
        resposta = self.client.post(
            self.url_alterar_papel,
            {"role": User.Role.ADMINISTRADOR},
        )
        self.assertEqual(resposta.status_code, 302)
        self.cliente.refresh_from_db()
        self.assertEqual(self.cliente.role, User.Role.ADMINISTRADOR)
        self.assertTrue(self.cliente.is_staff)

    def test_rebaixar_outro_administrador_para_cliente_via_htmx(self):
        url_outro = reverse("accounts:user_change_role", args=[self.outro_admin.pk])
        resposta = self.client.post(
            url_outro,
            {"role": User.Role.CLIENTE},
            headers={"HX-Request": "true"},
        )
        self.assertEqual(resposta.status_code, 200)
        self.outro_admin.refresh_from_db()
        self.assertEqual(self.outro_admin.role, User.Role.CLIENTE)
        self.assertFalse(self.outro_admin.is_staff)
        self.assertContains(resposta, "atualizado para Cliente")

    def test_administrador_nao_pode_remover_proprio_papel(self):
        url_proprio = reverse("accounts:user_change_role", args=[self.admin.pk])
        resposta = self.client.post(
            url_proprio,
            {"role": User.Role.CLIENTE},
            headers={"HX-Request": "true"},
        )
        self.assertEqual(resposta.status_code, 400)
        self.assertContains(
            resposta,
            "não pode remover o próprio papel",
            status_code=400,
        )
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.role, User.Role.ADMINISTRADOR)

    def test_papel_invalido_e_rejeitado(self):
        resposta = self.client.post(
            self.url_alterar_papel,
            {"role": "super_hacker"},
            headers={"HX-Request": "true"},
        )
        self.assertEqual(resposta.status_code, 400)
        self.assertContains(resposta, "Papel inválido", status_code=400)
        self.cliente.refresh_from_db()
        self.assertEqual(self.cliente.role, User.Role.CLIENTE)
