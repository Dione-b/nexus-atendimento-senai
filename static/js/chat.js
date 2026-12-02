/*
 * chat.js — comportamento do chat Web com HTMX (issue #14).
 *
 * - Limpa o campo após um envio bem-sucedido.
 * - Em falha de rede ou do servidor, mostra o aviso com "Reenviar"
 *   mantendo o texto digitado (RNF Confiabilidade).
 * - Rola a conversa até a última mensagem após cada atualização.
 */
(function () {
    "use strict";

    var form = document.getElementById("form-mensagem");
    var mensagens = document.getElementById("mensagens");
    var erro = document.getElementById("erro-envio");
    if (!form || !mensagens || !erro) {
        return;
    }

    function rolarParaFim() {
        var ultima = mensagens.querySelector("li:last-child");
        if (ultima) {
            ultima.scrollIntoView({ block: "end" });
        }
    }

    form.addEventListener("htmx:afterRequest", function (event) {
        if (event.detail.successful) {
            form.reset();
            erro.hidden = true;
        }
    });

    form.addEventListener("htmx:sendError", function () {
        erro.hidden = false;
    });

    form.addEventListener("htmx:responseError", function () {
        erro.hidden = false;
    });

    erro.querySelector("[data-reenviar]").addEventListener("click", function () {
        erro.hidden = true;
        htmx.trigger(form, "submit");
    });

    mensagens.addEventListener("htmx:afterSwap", rolarParaFim);
})();
