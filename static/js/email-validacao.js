// Validação de e-mail do site inteiro (checkout, quiz e área da compra da Música, Estante).
// Mesma regra de app/web/email_validacao.py (o servidor repete a checagem e ainda confere o domínio por DNS);
// a lista de domínios é conferida pelo teste tests/web/test_email_validacao_js.py — não deixa os dois lados
// divergirem. Uso:
//   EmailValidacao.validar(email)  → { ok, motivo?: 'formato'|'sobra_apos_dominio', sugestao?: 'gmail.com',
//                                      confirmar?: true, sugestao_email?: 'fulana@outlook.com' }
//   EmailValidacao.ligarSugestao(input, elementoAviso, textos?) → "Você quis dizer gmail.com?" ao sair do campo
//   EmailValidacao.confirmarSeSuspeito(input, caixa, textos, aoContinuar, aoCorrigir?) → true = parou o envio e
//       mostrou "Confira o seu e-mail…" (o envio segue por aoContinuar, depois que a pessoa escolhe)
(function () {
    const DOMINIOS_COMUNS = [
        'gmail.com', 'hotmail.com', 'outlook.com', 'hotmail.com.br', 'outlook.com.br',
        'yahoo.com.br', 'yahoo.com', 'icloud.com', 'bol.com.br', 'uol.com.br',
        'terra.com.br', 'ig.com.br', 'live.com', 'msn.com', 'oi.com.br',
        'globo.com', 'globo.com.br',
        // México: sem eles, "yahoo.com.mx" seria barrado por "começar com" yahoo.com
        'yahoo.com.mx', 'live.com.mx', 'hotmail.es', 'prodigy.net.mx',
    ];
    // Provedores com versão por país (hotmail.com.ar, outlook.com.mx): "<provedor>.<país>" não é sobra — só com os
    // PAISES (".bt", ".vr" são erro do ".br"). O Gmail não tem — "gmail.com.br" continua barrado.
    const PROVEDORES_COM_PAIS = ['hotmail.com', 'outlook.com', 'yahoo.com', 'live.com', 'msn.com'];
    const PAISES = ['ar', 'mx', 'co', 'cl', 'pe', 've', 'uy', 'py', 'ec', 'bo', 'pt', 'es'];
    // Aceitos, mas nunca sugeridos ("hotmail.cs" é erro de hotmail.com, não de hotmail.es).
    const SEM_DICA = ['hotmail.es'];
    const REGEX_ESTRUTURAL =
        /^[a-zA-Z0-9._%+-]+@(?:[a-zA-Z0-9_](?:[a-zA-Z0-9_-]{0,61}[a-zA-Z0-9_])?\.)+[a-zA-Z]{2,24}$/;

    function distancia(a, b) {
        if (a === b) return 0;
        if (!a) return b.length;
        if (!b) return a.length;
        let anterior = Array.from({ length: b.length + 1 }, (_, j) => j);
        for (let i = 1; i <= a.length; i++) {
            const atual = [i];
            for (let j = 1; j <= b.length; j++) {
                const custo = a[i - 1] === b[j - 1] ? 0 : 1;
                atual[j] = Math.min(anterior[j] + 1, atual[j - 1] + 1, anterior[j - 1] + custo);
            }
            anterior = atual;
        }
        return anterior[b.length];
    }

    // Os grandes: um domínio a 1 letra deles ("gemail.com", "gmai.com") é quase sempre erro de digitação.
    const GRANDES = ['gmail.com', 'hotmail.com', 'outlook.com', 'hotmail.com.br', 'yahoo.com.br'];

    // E-mail com cara de erro, mas que pode existir (por isso só pede confirmação, nunca bloqueia) — dez/2026: a
    // cliente digitou "adrielerodriguesoutlook.com@gmail.com", pagou e nunca recebeu a música. Devolve o e-mail
    // sugerido ou null.
    //   1. provedor antes do @: "fulanaoutlook.com@gmail.com" / "fulana.gmail.com@gmail.com" → "fulana@outlook.com"
    //   2. quase um dos grandes: "fulana@gemail.com" → "fulana@gmail.com"
    // A 1 letra: uma a mais, a menos, trocada ou duas vizinhas invertidas ("gmial" = "gmail").
    function umaLetra(a, b) {
        if (distancia(a, b) === 1) return true;
        if (a.length !== b.length) return false;
        const dif = [];
        for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) dif.push(i);
        return dif.length === 2 && dif[1] === dif[0] + 1 && a[dif[0]] === b[dif[1]] && a[dif[1]] === b[dif[0]];
    }

    function emailSuspeito(email) {
        const [usuario, dominio] = email.split('@');
        const provedor = DOMINIOS_COMUNS.filter(d => usuario.length > d.length && usuario.endsWith(d))
            .sort((a, b) => b.length - a.length)[0];
        if (provedor) {
            const resto = usuario.slice(0, -provedor.length).replace(/[._-]+$/, '');
            if (resto) return resto + '@' + provedor;
        }
        if (!DOMINIOS_COMUNS.includes(dominio)) {
            const grande = GRANDES.find(d => umaLetra(dominio, d));
            if (grande) return usuario + '@' + grande;
        }
        return null;
    }

    // ok=false só nos casos de altíssima confiança (formato, ou um domínio comum com algo a mais: gmail.comm);
    // `sugestao` com ok=true é só uma dica ("gmial.com" → "gmail.com"), nunca bloqueia. `confirmar` (com
    // `sugestao_email`): e-mail suspeito (emailSuspeito) — a tela pergunta antes de seguir.
    function validar(emailBruto) {
        const r = validarFormatoEDominio(emailBruto);
        if (r.ok) {
            const email = (emailBruto || '').trim().toLowerCase();
            const sugerido = emailSuspeito(email);
            if (sugerido && sugerido !== email) { r.confirmar = true; r.sugestao_email = sugerido; }
        }
        return r;
    }

    function validarFormatoEDominio(emailBruto) {
        const email = (emailBruto || '').trim().toLowerCase();
        if (!REGEX_ESTRUTURAL.test(email)) return { ok: false, motivo: 'formato' };
        const dominio = email.split('@')[1];
        // Igualdade exata antes do "começa com" (senão "hotmail.com.br" seria barrado por "hotmail.com").
        if (DOMINIOS_COMUNS.includes(dominio)) return { ok: true };
        // hotmail.com.ar, outlook.com.mx: versão do país (não é sobra, e não é "quase" o .com.br: sem dica)
        if (PROVEDORES_COM_PAIS.some(d => PAISES.some(p => dominio === d + '.' + p))) return { ok: true };
        // Sugestão: o conhecido a 1 letra de distância ("hotmail.com.bt" → hotmail.com.br); senão o mais longo que
        // bate ("hotmail.com.brr" → hotmail.com.br, nunca hotmail.com, que é outra caixa).
        const comeca = DOMINIOS_COMUNS.filter(d => dominio.startsWith(d));
        if (comeca.length) {
            const perto = DOMINIOS_COMUNS.find(d => !SEM_DICA.includes(d) && distancia(dominio, d) === 1);
            return { ok: false, motivo: 'sobra_apos_dominio', sugestao: perto || comeca.reduce((a, b) => b.length > a.length ? b : a) };
        }
        let melhor = null;
        for (const d of DOMINIOS_COMUNS.filter(d => !SEM_DICA.includes(d))) {
            // Limiar 2: pega a troca de letras vizinhas ("gmial.com"); como é só dica, um falso positivo custa pouco.
            const dist = distancia(dominio, d);
            if (dist > 0 && dist <= 2 && (!melhor || dist < melhor.dist)) melhor = { dominio: d, dist };
        }
        return melhor ? { ok: true, sugestao: melhor.dominio } : { ok: true };
    }

    // "Você quis dizer gmail.com?" debaixo do campo, ao sair dele; tocar corrige. `textos.pergunta` com {dominio}
    // (cada idioma passa o seu); `aoCorrigir(novoEmail)` é chamado depois da troca.
    function ligarSugestao(input, aviso, textos, aoCorrigir) {
        const pergunta = (textos && textos.pergunta) || 'Você quis dizer {dominio}?';
        function mostrar() {
            const r = validar(input.value);
            const dominio = r.sugestao;
            if (!input.value.trim() || !dominio) { aviso.hidden = true; aviso.textContent = ''; return; }
            // A mesma dica já na tela: não recria o link (o toque nele chegaria num link que acabou de sumir)
            if (!aviso.hidden && aviso.dataset.dominio === dominio) return;
            aviso.dataset.dominio = dominio;
            const [antes, depois] = pergunta.split('{dominio}');
            const link = document.createElement('a');
            link.href = '#'; link.textContent = dominio;
            link.addEventListener('click', function (ev) {
                ev.preventDefault();
                input.value = input.value.trim().split('@')[0] + '@' + dominio;
                aviso.hidden = true;
                input.dispatchEvent(new Event('input', { bubbles: true }));
                if (aoCorrigir) aoCorrigir(input.value);
            });
            aviso.textContent = '';   // (replaceChildren não existe no Safari antigo)
            aviso.appendChild(document.createTextNode(antes || ''));
            aviso.appendChild(link);
            aviso.appendChild(document.createTextNode(depois || ''));
            aviso.hidden = false;
        }
        input.addEventListener('blur', mostrar);
        input.addEventListener('input', function (ev) { if (ev.isTrusted) aviso.hidden = true; });
        return mostrar;
    }

    // Confirmados ("Está certo" ou a sugestão escolhida) valem no site todo (quiz → checkout): não pergunta de novo.
    function jaConfirmado(email) {
        try { return localStorage.getItem('emailConfirmado:' + email) === '1'; } catch (e) { return false; }
    }
    function marcarConfirmado(email) {
        try { localStorage.setItem('emailConfirmado:' + email, '1'); } catch (e) { /* aba anônima: pergunta de novo */ }
    }

    // Na hora de avançar/pagar: e-mail suspeito ainda não confirmado → mostra a caixa e devolve true (quem chamou
    // para). "Usar este" troca o campo (e chama aoCorrigir(novo)); "Está certo, continuar" mantém. Os dois seguem
    // por aoContinuar(). `textos`: {pergunta: 'Confira… {email}?', usar, continuar} (cada idioma passa o seu).
    const _vistos = {};
    function confirmarSeSuspeito(input, caixa, textos, aoContinuar, aoCorrigir) {
        const email = (input.value || '').trim().toLowerCase();
        const r = validar(email);
        if (!r.ok || !r.confirmar || jaConfirmado(email) || _vistos[email]) { caixa.hidden = true; return false; }
        const t = textos || {};
        const [antes, depois] = (t.pergunta || 'Confira o seu e-mail: é nele que chega a sua compra. Você quis dizer {email}?').split('{email}');
        caixa.textContent = '';
        const texto = document.createElement('p');
        texto.appendChild(document.createTextNode(antes || ''));
        const forte = document.createElement('strong');
        forte.textContent = r.sugestao_email;
        texto.appendChild(forte);
        texto.appendChild(document.createTextNode(depois || ''));
        const usar = document.createElement('button');
        usar.type = 'button'; usar.className = 'email-confirma-usar'; usar.textContent = t.usar || 'Usar este';
        const manter = document.createElement('button');
        manter.type = 'button'; manter.className = 'email-confirma-manter';
        manter.textContent = (t.continuar || 'Está certo, continuar com {email}').replace('{email}', email);
        // Ela mexeu no campo depois da pergunta: a caixa some e os botões não valem mais (nunca trocar um e-mail já
        // corrigido pela sugestão antiga).
        const mudou = function () { return (input.value || '').trim().toLowerCase() !== email; };
        if (!input._confirmaLigado) {
            input._confirmaLigado = true;
            input.addEventListener('input', function () { if (input._confirmaCaixa) input._confirmaCaixa.hidden = true; });
        }
        input._confirmaCaixa = caixa;
        usar.addEventListener('click', function () {
            if (mudou()) { caixa.hidden = true; return; }
            input.value = r.sugestao_email;
            input.dispatchEvent(new Event('input', { bubbles: true }));
            marcarConfirmado(r.sugestao_email); _vistos[r.sugestao_email] = true;
            caixa.hidden = true;
            if (aoCorrigir) aoCorrigir(r.sugestao_email);
            if (aoContinuar) aoContinuar();
        });
        manter.addEventListener('click', function () {
            if (mudou()) { caixa.hidden = true; return; }
            marcarConfirmado(email); _vistos[email] = true;
            caixa.hidden = true;
            if (aoContinuar) aoContinuar();
        });
        caixa.appendChild(texto); caixa.appendChild(usar); caixa.appendChild(manter);
        caixa.hidden = false;
        if (caixa.scrollIntoView) caixa.scrollIntoView({ behavior: 'smooth', block: 'center' });
        return true;
    }

    window.EmailValidacao = { validar, ligarSugestao, confirmarSeSuspeito, DOMINIOS_COMUNS, GRANDES };
})();
