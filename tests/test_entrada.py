"""Testes da issue #52 — entrada do atendimento Web (US01, US03).

Cobrem a rota raiz, o login/logout do cliente fora do Django Admin e o
menu com estado de autenticação — nenhum 404 no fluxo principal.
"""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

User = get_user_model()


class PaginaInicialTests(TestCase):
    """A raiz "/" é a porta de entrada do atendimento (US01)."""

    def setUp(self):
        self.cliente = User.objects.create_user(
            username="cliente",
            name="Cliente",
            email="cliente@nexus.test",
            password="senha-forte-123",
            role=User.Role.CLIENTE,
        )

    def test_visitante_ve_apresentacao_e_cta(self):
        resp = self.client.get(reverse("home"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Atendimento inteligente com RAG")
        self.assertContains(resp, "Iniciar atendimento")
        self.assertContains(resp, reverse("login"))

    def test_cliente_autenticado_e_redirecionado_para_as_conversas(self):
        self.client.force_login(self.cliente)
        resp = self.client.get(reverse("home"))
        self.assertRedirects(
            resp, reverse("conversations:conversation_list")
        )

    def test_menu_mostra_entrar_para_visitante(self):
        resp = self.client.get(reverse("home"))
        self.assertContains(resp, f'href="{reverse("login")}"')
        self.assertNotContains(resp, reverse("logout"))

    def test_menu_mostra_sair_para_cliente(self):
        self.client.force_login(self.cliente)
        resp = self.client.get(reverse("conversations:conversation_list"))
        self.assertContains(resp, f'action="{reverse("logout")}"')
        self.assertContains(resp, "Sair")

    def test_menu_do_cliente_nao_mostra_area_administrativa(self):
        self.client.force_login(self.cliente)
        resp = self.client.get(reverse("conversations:conversation_list"))
        self.assertNotContains(resp, reverse("monitoring:dashboard"))


class LoginLogoutTests(TestCase):
    """Login e logout funcionam sem passar pelo Django Admin."""

    def setUp(self):
        self.cliente = User.objects.create_user(
            username="cliente",
            name="Cliente",
            email="cliente@nexus.test",
            password="senha-forte-123",
            role=User.Role.CLIENTE,
        )

    def test_pagina_de_login_renderiza(self):
        resp = self.client.get(reverse("login"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Entrar")
        self.assertContains(resp, "Senha")

    def test_anonimo_em_conversas_e_redirecionado_para_login(self):
        resp = self.client.get(reverse("conversations:conversation_list"))
        esperado = (
            f'{reverse("login")}'
            f'?next={reverse("conversations:conversation_list")}'
        )
        self.assertRedirects(resp, esperado)

    def test_login_leva_para_as_conversas(self):
        resp = self.client.post(
            reverse("login"),
            {"username": "cliente", "password": "senha-forte-123"},
        )
        self.assertRedirects(
            resp, reverse("conversations:conversation_list")
        )
        usuario = get_user_model().objects.get(pk=self.cliente.pk)
        self.assertEqual(int(self.client.session["_auth_user_id"]), usuario.pk)

    def test_login_com_senha_errada_mostra_erro(self):
        resp = self.client.post(
            reverse("login"),
            {"username": "cliente", "password": "senha-errada"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.context["form"].errors)

    def test_logout_encerra_a_sessao_e_volta_para_a_raiz(self):
        self.client.force_login(self.cliente)
        resp = self.client.post(reverse("logout"))
        self.assertRedirects(resp, reverse("home"))
        # Sem sessão, o cliente volta a ser redirecionado ao login.
        resp = self.client.get(reverse("conversations:conversation_list"))
        self.assertEqual(resp.status_code, 302)

    def test_logout_requer_post(self):
        self.client.force_login(self.cliente)
        resp = self.client.get(reverse("logout"))
        self.assertEqual(resp.status_code, 405)


class Sem404NoFluxoDeEntradaTests(TestCase):
    """Os links do fluxo principal respondem (nenhum 404)."""

    def test_links_do_menu_da_pagina_inicial_respondem(self):
        resp = self.client.get(reverse("home"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, reverse("home"))  # marca no topo
        self.assertContains(resp, reverse("login"))
