/* Valores decimais brasileiros; o servidor recalcula o preço ao salvar. */
(() => {
    const moeda = centavos => {
        const inteiro = (centavos / 100n).toString().replace(/\B(?=(\d{3})+(?!\d))/g, '.');
        return `R$ ${inteiro},${(centavos % 100n).toString().padStart(2, '0')}`;
    };
    const decimal = valor => {
        let texto = valor.replace(/R\$|\s/g, '');
        if (texto.includes(',')) {
            if (!/^\d+(?:\.\d{3})*,\d{1,2}$/.test(texto)) return null;
            texto = texto.replace(/\./g, '').replace(',', '.');
        }
        if (!/^\d+(?:\.\d{1,2})?$/.test(texto)) return null;
        const [inteiro, fracao = ''] = texto.split('.');
        return BigInt(inteiro) * 100n + BigInt(fracao.padEnd(2, '0'));
    };

    document.querySelectorAll('form[data-precificacao]').forEach(form => {
        const custo = form.elements.valor_custo;
        const percentual = form.elements.percentual_venda;
        const venda = form.elements.valor_unitario;
        const seletorTipo = form.elements.tipo;
        function validar(input, limite) {
            const valor = decimal(input.value);
            input.setCustomValidity(input.disabled || !input.value.trim() ? '' :
                valor === null ? 'Informe um número não negativo com até duas casas decimais.' :
                valor > limite ? 'O valor informado excede o limite permitido.' : '');
            return valor;
        }
        function atualizar() {
            const peca = (seletorTipo ? seletorTipo.value : form.dataset.tipo) === 'peca';
            form.querySelectorAll('.campo-custo, .estoque-field').forEach(el => el.classList.toggle('d-none', !peca));
            form.querySelector('.campo-venda').classList.toggle('col-md-12', !peca);
            form.querySelector('.campo-venda').classList.toggle('col-md-4', peca);
            custo.disabled = percentual.disabled = !peca;
            const calculado = peca && (custo.value.trim() !== '' || percentual.value.trim() !== '');
            custo.required = percentual.required = calculado;
            venda.readOnly = calculado;
            const aviso = form.querySelector('.aviso-calculo');
            aviso.textContent = calculado ? 'Venda calculada automaticamente a partir do custo.' : '';
            const custoCentavos = validar(custo, 9999999999n);
            const taxa = validar(percentual, 9999999n);
            venda.setCustomValidity('');
            if (!calculado) {
                validar(venda, 9999999999n);
                return;
            }
            if (custoCentavos === null || taxa === null || !custo.validity.valid || !percentual.validity.valid) {
                venda.value = '';
                return;
            }
            const total = (custoCentavos * (10000n + taxa) + 5000n) / 10000n;
            venda.value = moeda(total);
            if (total > 9999999999n) {
                aviso.textContent = 'O valor de venda excede o limite de R$ 99.999.999,99.';
                custo.setCustomValidity('Reduza o custo ou o percentual de venda.');
            }
        }
        [custo, venda].forEach(input => {
            input.addEventListener('blur', () => {
                const valor = decimal(input.value);
                if (valor !== null) input.value = moeda(valor);
                atualizar();
            });
        });
        percentual.addEventListener('blur', () => {
            const valor = decimal(percentual.value);
            if (valor !== null) percentual.value = `${valor / 100n},${(valor % 100n).toString().padStart(2, '0')}`;
            atualizar();
        });
        form.addEventListener('input', atualizar);
        if (seletorTipo) seletorTipo.addEventListener('change', atualizar);
        atualizar();
    });
})();
