"""
E-mail de entrega das vendas do site: o link enviado é o da Estante 2 (/pedido2/<guid>), a mesma
para onde o checkout redireciona depois do pagamento.
"""
import database
from fluxos import entrega_pedido_email


def test_entrega_por_email_manda_link_da_estante_2(monkeypatch):
    enviados = []
    monkeypatch.setenv('APP_BASE_URL', 'https://lsnlivros.com.br/')
    monkeypatch.setattr(database, 'get_pedido', lambda i: {
        'id': i, 'produto_id': 12, 'email': 'cliente@x.com', 'contact_name': 'Maria Silva',
        'data_envio_ebook': None})
    monkeypatch.setattr(database, 'get_produto_disponivel_web', lambda i: {'nome': 'Fatia de Bolo'})
    monkeypatch.setattr(database, 'listar_itens_pedido', lambda i: [{'nome': 'Fatia de Bolo', 'tipo': 'principal'}])
    monkeypatch.setattr(database, 'garantir_guid_pedido', lambda i: 'abc123')
    monkeypatch.setattr(database, 'marcar_ebook_enviado', lambda i: None)
    monkeypatch.setattr(database, 'definir_gmail_thread_pedido', lambda *a: None)
    monkeypatch.setattr(database, 'salvar_mensagem_email_pedido', lambda **k: None)
    monkeypatch.setattr(entrega_pedido_email, 'rotular_enviado', lambda *a: None)
    monkeypatch.setattr(entrega_pedido_email, '_enviar_gmail', lambda **k: enviados.append(k) or {'id': 'm1'})
    import apps
    monkeypatch.setattr(apps, 'apps_do_pedido', lambda i: [])  # Básico: só e-books

    entrega_pedido_email.executar(7)

    html = enviados[0]['html']
    assert 'https://lsnlivros.com.br/pedido2/abc123' in html
    assert '/pedido/abc123' not in html
    assert 'abrir-app' not in html
    assert 'Pronto para baixar' in enviados[0]['subject']


def test_entrega_de_plano_com_app_leva_botao_do_app(monkeypatch):
    enviados = []
    monkeypatch.setenv('APP_BASE_URL', 'https://lsnlivros.com.br/')
    monkeypatch.setattr(database, 'get_pedido', lambda i: {
        'id': i, 'produto_id': 16, 'email': 'cliente@x.com', 'contact_name': 'Maria Silva',
        'data_envio_ebook': None})
    monkeypatch.setattr(database, 'get_produto_disponivel_web', lambda i: {'nome': 'App Fatias — Plano Guiado'})
    monkeypatch.setattr(database, 'listar_itens_pedido', lambda i: [{'nome': 'App Fatias — Plano Guiado', 'tipo': 'principal'},
                                                                   {'nome': 'Fatias que Vendem', 'tipo': 'bonus'}])
    monkeypatch.setattr(database, 'garantir_guid_pedido', lambda i: 'abc123')
    monkeypatch.setattr(database, 'marcar_ebook_enviado', lambda i: None)
    monkeypatch.setattr(database, 'definir_gmail_thread_pedido', lambda *a: None)
    monkeypatch.setattr(database, 'salvar_mensagem_email_pedido', lambda **k: None)
    monkeypatch.setattr(entrega_pedido_email, 'rotular_enviado', lambda *a: None)
    monkeypatch.setattr(entrega_pedido_email, '_enviar_gmail', lambda **k: enviados.append(k) or {'id': 'm1'})
    import apps
    monkeypatch.setattr(apps, 'apps_do_pedido', lambda i: [(apps.APPS['fatia'], 90)] if i == 8 else [])

    entrega_pedido_email.executar(8)

    html = enviados[0]['html']
    assert 'https://lsnlivros.com.br/pedido2/abc123/abrir-app/fatia' in html
    assert 'Abrir meu App Fatias' in html
    assert 'https://lsnlivros.com.br/pedido2/abc123' in html  # a Estante continua (e-books bônus)
    assert 'Seu acesso está liberado' in enviados[0]['subject']


def test_entrega_cita_todos_os_principais_do_plano(monkeypatch):
    """Completo = app + e-book: o resumo diz que ela comprou os dois."""
    enviados = []
    monkeypatch.setenv('APP_BASE_URL', 'https://lsnlivros.com.br/')
    monkeypatch.setattr(database, 'get_pedido', lambda i: {
        'id': i, 'produto_id': 12, 'email': 'cliente@x.com', 'contact_name': 'Maria Silva', 'data_envio_ebook': None})
    monkeypatch.setattr(database, 'get_produto_disponivel_web', lambda i: {'nome': 'Fatia de Bolo'})
    monkeypatch.setattr(database, 'listar_itens_pedido', lambda i: [{'nome': 'App Fatias', 'tipo': 'principal'},
                                                                   {'nome': 'Fatias que Vendem', 'tipo': 'principal'}])
    monkeypatch.setattr(database, 'garantir_guid_pedido', lambda i: 'abc123')
    monkeypatch.setattr(database, 'marcar_ebook_enviado', lambda i: None)
    monkeypatch.setattr(database, 'definir_gmail_thread_pedido', lambda *a: None)
    monkeypatch.setattr(database, 'salvar_mensagem_email_pedido', lambda **k: None)
    monkeypatch.setattr(entrega_pedido_email, 'rotular_enviado', lambda *a: None)
    monkeypatch.setattr(entrega_pedido_email, '_enviar_gmail', lambda **k: enviados.append(k) or {'id': 'm1'})
    import apps
    monkeypatch.setattr(apps, 'apps_do_pedido', lambda i: [])
    entrega_pedido_email.executar(9)
    assert 'você comprou <strong>App Fatias e Fatias que Vendem</strong>' in enviados[0]['html']


def _entrega_musica(monkeypatch, recursos, video_status=None):
    """E-mail de entrega de uma música do Brasil, com os itens comprados dados."""
    enviados = []
    monkeypatch.setenv('APP_BASE_URL', 'https://lsnlivros.com.br/')
    monkeypatch.setattr(database, 'get_pedido', lambda i: {
        'id': i, 'produto_id': 17, 'email': 'cliente@x.com', 'contact_name': 'João Silva', 'data_envio_ebook': None})
    monkeypatch.setattr(database, 'get_produto_disponivel_web', lambda i: {'nome': 'Música de Presente'})
    monkeypatch.setattr(database, 'listar_itens_pedido', lambda i: [{'nome': 'Sua música', 'tipo': 'principal'}])
    monkeypatch.setattr(database, 'garantir_guid_pedido', lambda i: 'g123')
    for nome in ('marcar_ebook_enviado', 'definir_gmail_thread_pedido'):
        monkeypatch.setattr(database, nome, lambda *a: None)
    monkeypatch.setattr(database, 'salvar_mensagem_email_pedido', lambda **k: None)
    monkeypatch.setattr(entrega_pedido_email, 'rotular_enviado', lambda *a: None)
    monkeypatch.setattr(entrega_pedido_email, '_enviar_gmail', lambda **k: enviados.append(k) or {'id': 'm1'})
    import apps
    monkeypatch.setattr(apps, 'apps_do_pedido', lambda i: [])
    from musica import integracao

    class Repo:
        def recursos_do_pedido(self, pedido_id):
            return set(recursos)

        def do_pedido(self, pedido_id):
            return {'video_status': video_status}

    class Video:
        max_fotos = 20

    class S:
        repositorio, video = Repo(), Video()
    monkeypatch.setattr(integracao, 'musica_do_pedido_pago', lambda p, exigir_liberada=True: {
        'titulo': 'Rose, Meu Amor', 'para': 'Rose', 'caminho': '/musica/compra/g123', 'idioma': 'pt-BR'})
    monkeypatch.setattr(integracao, 'servicos', lambda: S())
    entrega_pedido_email.executar(9)
    return enviados[0]['html']


def test_entrega_da_musica_com_video_explica_que_ela_faz_o_video(monkeypatch):
    html = _entrega_musica(monkeypatch, ('musica', 'videoclipe'))
    assert 'Ouvir minha música' in html and 'Fazer o meu vídeo' in html
    assert 'https://lsnlivros.com.br/musica/compra/g123#video' in html and 'SUAS</b> fotos' in html


def test_entrega_da_musica_sem_video_nao_fala_de_video(monkeypatch):
    html = _entrega_musica(monkeypatch, ('musica',))
    assert 'Ouvir minha música' in html and 'Fazer o meu vídeo' not in html


def test_reenvio_da_entrega_com_o_video_ja_feito_nao_diz_que_falta_fazer(monkeypatch):
    html = _entrega_musica(monkeypatch, ('musica', 'videoclipe'), video_status='pronto')
    assert 'Fazer o meu vídeo' not in html
