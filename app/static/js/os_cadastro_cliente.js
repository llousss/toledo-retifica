// O modal edita apenas o cliente: nunca submete, reseta ou recarrega formOS.
let clienteEmEdicao = null;
let salvandoCadastro = false;
let carregandoCadastro = false;
let aberturaCadastro = 0;

function atualizarPendencias(cliente) {
    const pendencias = cliente?.campos_faltantes || [];
    document.getElementById('textoPendencias').textContent = !cliente ? 'Selecione um cliente.' :
        pendencias.length ? `Cadastro pendente: ${pendencias.join(', ')}. Pode salvar a OS aberta; complete antes de finalizar.` : 'Cadastro completo.';
    document.getElementById('situacaoCadastro').className = 'alert ' + (cliente && !pendencias.length ? 'alert-success' : 'alert-warning');
    const botao = document.getElementById('completarCadastro');
    if (botao) botao.hidden = !cliente || !pendencias.length;
}

function erroCadastro(mensagem) {
    const elemento = document.getElementById('erroCadastroCliente');
    elemento.textContent = mensagem;
    elemento.classList.toggle('d-none', !mensagem);
}

async function abrirCadastroCliente(completar = false) {
    if (salvandoCadastro) return;
    const abertura = ++aberturaCadastro;
    clienteEmEdicao = completar ? document.getElementById('cliente_id_hidden').value : null;
    if (completar && !clienteEmEdicao) return;
    const form = document.getElementById('formCadastroRapido');
    form.reset(); erroCadastro('');
    alternarTipoModal('Fisica');
    for (const input of form.querySelectorAll('input')) {
        input.required = input.name === 'nome' || input.name === 'tipo_pessoa' ||
            (completar && input.name !== 'nome_fantasia');
    }
    document.getElementById('tituloCadastroCliente').textContent = completar ? 'Completar cadastro' : 'Pré-cadastro de cliente';
    document.getElementById('ajudaCadastroCliente').textContent = completar ?
        'Complete os campos abaixo. O cliente, o veículo e os dados não salvos da OS serão preservados.' :
        'Para abrir a OS, informe tipo de pessoa e nome. Os demais campos são opcionais nesta etapa e obrigatórios na finalização.';
    // Asteriscos refletem a etapa atual, sem retirar máscaras e tipos dos inputs.
    form.querySelectorAll('label .text-danger').forEach(el => {
        const label = el.closest('label');
        el.hidden = !completar && !label.textContent.includes('Tipo de Pessoa') && label.id !== 'm_label_nome';
    });
    bootstrap.Modal.getOrCreateInstance(document.getElementById('modalNovoCliente')).show();
    carregandoCadastro = completar;
    if (completar) {
        try {
            const resposta = await fetch(`/clientes/api/completar/${clienteEmEdicao}`);
            if (!resposta.ok) throw new Error('A regularização precisa ser realizada por um usuário autorizado.');
            const dados = await resposta.json();
            if (abertura !== aberturaCadastro) return;
            alternarTipoModal(dados.tipo_pessoa);
            for (const [nome, valor] of Object.entries(dados)) {
                const campo = form.elements.namedItem(nome);
                if (campo) campo.value = valor || '';
            }
        } catch (erro) { if (abertura === aberturaCadastro) erroCadastro(erro.message); }
        finally { if (abertura === aberturaCadastro) carregandoCadastro = false; }
    }
}

async function salvarCadastroRapido() {
    if (salvandoCadastro || carregandoCadastro) return;
    const form = document.getElementById('formCadastroRapido');
    if (!form.reportValidity()) return;
    salvandoCadastro = true;
    const botoes = [...document.querySelectorAll('#modalNovoCliente button')];
    botoes.forEach(b => b.disabled = true);
    try {
        const resposta = await fetch(clienteEmEdicao ? `/clientes/api/completar/${clienteEmEdicao}` : '/clientes/api/cadastrar_rapido', {
            method: 'POST',
            headers: {'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('#formOS [name="csrf_token"]').value},
            body: JSON.stringify(Object.fromEntries(new FormData(form)))
        });
        const resultado = await resposta.json();
        if (resultado.cancelado) return;
        if (!resposta.ok || !resultado.success) throw new Error(resultado.message || 'Não foi possível salvar o cadastro.');
        selecionarCliente(resultado);
        salvandoCadastro = false;
        bootstrap.Modal.getInstance(document.getElementById('modalNovoCliente')).hide();
    } catch (erro) { erroCadastro(erro.message || 'Erro de conexão. Os campos foram preservados.'); }
    finally { salvandoCadastro = false; botoes.forEach(b => b.disabled = false); }
}

document.addEventListener('DOMContentLoaded', () => {
    document.getElementById('modalNovoCliente').addEventListener('hide.bs.modal', event => {
        if (salvandoCadastro) { event.preventDefault(); return; }
        aberturaCadastro++; carregandoCadastro = false;
    });
    document.getElementById('completarCadastro')?.addEventListener('click', () => abrirCadastroCliente(true));
    document.getElementById('novoCadastroCliente')?.addEventListener('click', () => abrirCadastroCliente());
});
