/* Confirmação compartilhada para formulários e cadastro rápido via JSON. */
(() => {
    const caminhos = new Set(['/financeiro/contas-pagar/nova', '/financeiro/recebiveis/novo',
        '/financeiro/cartoes/novo-cartao', '/financeiro/cartoes/nova-compra',
        '/clientes/novo', '/clientes/api/cadastrar_rapido', '/produtos/novo']);
    const enviar = window.fetch.bind(window);
    let fila = Promise.resolve();

    function perguntar(aviso) {
        const proxima = fila.then(() => new Promise(resolve => {
            const dialogo = document.createElement('dialog');
            dialogo.className = 'border-0 rounded shadow p-0';
            dialogo.style.cssText = 'width: min(540px, 95vw); color: #212529;';
            dialogo.innerHTML = `<div class="modal-content"><div class="modal-header bg-secondary text-white p-3">
                <h5 class="modal-title">Possível duplicidade</h5></div><div class="modal-body p-3">
                <p class="mensagem"></p><ul class="registros mb-2"></ul><small class="text-muted">Nenhum novo registro foi salvo.</small>
                </div><div class="modal-footer bg-light p-3 gap-2"><button type="button" class="btn btn-outline-secondary cancelar">Voltar e revisar</button>
                <button type="button" class="btn btn-warning confirmar">Sim, criar mesmo assim</button></div></div>`;
            dialogo.querySelector('.mensagem').textContent = aviso.message;
            for (const registro of aviso.registros || []) {
                const li = document.createElement('li');
                li.textContent = `#${registro.id} — ${registro.resumo}`;
                dialogo.querySelector('.registros').appendChild(li);
            }
            dialogo.querySelector('.confirmar').hidden = aviso.bloqueado;
            let confirmado = false;
            dialogo.querySelector('.confirmar').onclick = () => { confirmado = true; dialogo.close(); };
            dialogo.querySelector('.cancelar').onclick = () => dialogo.close();
            dialogo.addEventListener('close', () => { dialogo.remove(); resolve(confirmado); }, {once: true});
            document.body.appendChild(dialogo);
            dialogo.showModal();
            dialogo.querySelector('.cancelar').focus();
        }));
        fila = proxima.catch(() => false);
        return proxima;
    }

    window.fetch = async function(resource, options = {}) {
        const url = new URL(typeof resource === 'string' ? resource : resource.url, location.href);
        if (url.origin !== location.origin || !caminhos.has(url.pathname) || (options.method || 'GET').toUpperCase() !== 'POST') {
            return enviar(resource, options);
        }
        const opts = {...options, headers: new Headers(options.headers || {})};
        opts.headers.set('X-Duplicidade-UI', '1');
        let resposta = await enviar(resource, opts);
        while (resposta.status === 409) {
            const aviso = await resposta.clone().json();
            if (!aviso.duplicidade) return resposta;
            if (!await perguntar(aviso)) {
                return new Response(JSON.stringify({success: false, cancelado: true}), {status: 200, headers: {'Content-Type': 'application/json'}});
            }
            if (opts.body instanceof FormData) {
                opts.body.set('_confirmacao_duplicidade', aviso.token);
            } else {
                const dados = JSON.parse(opts.body);
                dados._confirmacao_duplicidade = aviso.token;
                opts.body = JSON.stringify(dados);
            }
            resposta = await enviar(resource, opts);
        }
        return resposta;
    };

    document.addEventListener('submit', async event => {
        const form = event.target;
        if (!(form instanceof HTMLFormElement) || form.method.toUpperCase() !== 'POST') return;
        const url = new URL(form.action, location.href);
        if (url.origin !== location.origin || !caminhos.has(url.pathname)) return;
        event.preventDefault();
        if (form.dataset.enviandoDuplicidade) return;
        form.dataset.enviandoDuplicidade = '1';
        const botoes = [...form.querySelectorAll('[type="submit"]')];
        const estados = botoes.map(botao => botao.disabled);
        const dados = new FormData(form);
        botoes.forEach(botao => { botao.disabled = true; });
        try {
            const resposta = await window.fetch(form.action, {method: 'POST', body: dados});
            if (resposta.headers.get('Content-Type')?.includes('application/json')) {
                const resultado = await resposta.json();
                if (resultado.cancelado) return;
                if (resultado.redirect) { location.assign(resultado.redirect); return; }
                throw new Error('Resposta inesperada');
            }
            if (resposta.redirected) {
                location.assign(resposta.url);
            } else {
                // Preserva a resposta de validação das rotas tradicionais.
                const html = await resposta.text();
                document.open(); document.write(html); document.close();
            }
        } catch (erro) {
            let alerta = form.querySelector('.erro-envio-duplicidade');
            if (!alerta) {
                alerta = document.createElement('div');
                alerta.className = 'alert alert-danger erro-envio-duplicidade m-3';
                alerta.setAttribute('role', 'alert');
                form.prepend(alerta);
            }
            alerta.textContent = 'Não foi possível confirmar o resultado. Consulte a lista antes de tentar novamente. Os campos foram preservados.';
        } finally {
            delete form.dataset.enviandoDuplicidade;
            botoes.forEach((botao, i) => { botao.disabled = estados[i]; });
        }
    });
})();
