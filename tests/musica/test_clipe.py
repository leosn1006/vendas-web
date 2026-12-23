"""Clipe animado 3D (docs/MUSICA.md "Clipe animado"): as regras puras (dominio/clipe.py), a tarefa fazer_clipe com os
geradores simulados (sem rede: este Mac não chama IA), a retomada sem pagar de novo, a reserva e a montagem."""
import shutil
from pathlib import Path

import pytest

from musica import casos_de_uso as uc
from musica import config
from musica.adaptadores import clipe_ffmpeg
from musica.adaptadores.imagem_simulada import GeradorImagemSimulado
from musica.dominio import clipe
from tests.musica.test_casos_de_uso import _com_previa, _pagar


# ------------------------------------------------------------------ regras puras

def test_planejar_cenas_junta_frases_curtas_e_quebra_trechos_longos():
    frases = [(10.0, 12.0, 'a'), (11.0, 12.5, 'b'), (20.0, 22.0, 'c')]
    blocos, intro = clipe.planejar_cenas(frases, duracao=40.0)
    assert intro == 2                                        # 10 s de introdução, até 6 s por imagem
    assert [b['texto'] for b in blocos] == ['a / b', 'c']   # 'b' começa 1 s depois de 'a'
    assert blocos[0]['fim'] == 20.0 and blocos[0]['imagens'] == 2   # 10 s até a próxima linha
    assert blocos[1]['fim'] == 40.0 and blocos[1]['imagens'] == 4   # 20 s até o fim da música


def test_planejar_cenas_respeita_o_teto_de_imagens():
    frases = [(5.0 + 2.5 * i, 6.0 + 2.5 * i, f'linha {i}') for i in range(80)]
    blocos, intro = clipe.planejar_cenas(frases, duracao=400.0, max_cenas=50)
    total = intro + sum(b['imagens'] for b in blocos)
    assert 30 <= total <= 50                                   # cabe, sem jogar fora o que dá para mostrar
    assert sum(b['texto'].count(' / ') + 1 for b in blocos) == 80   # nenhuma linha se perde


def test_distribuir_por_igual_deixa_introducao_e_final():
    tempos = clipe.distribuir_por_igual(['a', 'b', 'c', 'd'], 100.0)
    assert tempos[0][0] == pytest.approx(8.0) and tempos[-1][1] == pytest.approx(95.0)
    assert [t[2] for t in tempos] == ['a', 'b', 'c', 'd']


def test_cenas_do_roteiro_completa_o_que_faltar():
    blocos = [{'inicio': 10.0, 'fim': 22.0, 'texto': 'a', 'imagens': 2},
              {'inicio': 22.0, 'fim': 30.0, 'texto': 'b', 'imagens': 1}]
    resposta = {'lines': [{'n': 0, 'images': ['praia']}, {'n': 'x'}], 'intro': []}
    cenas = clipe.cenas_do_roteiro(resposta, blocos, intro=2, duracao=30.0)
    assert cenas[0] == {'inicio': 0.0, 'prompt': None, 'linha': '(introdução)'}   # o retrato com o título
    assert [c['prompt'] for c in cenas[1:]] == [clipe.RESERVA, 'praia', clipe.RESERVA, clipe.RESERVA]
    assert [c['inicio'] for c in cenas] == [0.0, 5.0, 10.0, 16.0, 22.0]
    assert clipe.cenas_do_roteiro('não é json', blocos, 1, 30.0)[1]['prompt'] == clipe.RESERVA


def test_prompts_pedem_variedade_e_nunca_citam_estudio():
    prompt = clipe.prompt_da_cena('Daniela na praia')
    assert clipe.VARIEDADE in prompt and '3D animated' in prompt
    tudo = (prompt + clipe.prompt_do_retrato('x') + clipe.pedido_do_roteiro('h', 'l', [], 1, 'x')).lower()
    assert 'disney' not in tudo and 'pixar' not in tudo


def test_personagens_na_ordem_das_fotos():
    assert clipe.personagens(['quem_recebe'], 'Helena', 'Patrícia') == 'Helena (reference photo 1)'
    tres = clipe.personagens(['quem_recebe', 'voce', 'mais_alguem'], 'Helena', 'Patrícia')
    assert 'Patrícia' in tres and 'reference photo 3' in tres


# ------------------------------------------------------------------ tarefa (geradores simulados)

def _pronta_para_clipe(s, fotos=('quem_recebe',)):
    musica = _com_previa(s)
    _pagar(s, musica, recursos=('musica', 'animacao'))
    pasta = s.arquivos.pasta_clipe(musica['token']) / 'fotos'
    pasta.mkdir(parents=True, exist_ok=True)
    for papel in fotos:
        (pasta / f'{papel}.jpg').write_bytes(b'foto')
    assert s.repositorio.comecar_clipe(musica['id'])
    return s.repositorio.por_id(musica['id'])


def _custos(s, etapa=None):
    return [c for c in getattr(s.repositorio, 'custos', []) if etapa is None or c['etapa'] == etapa]


def test_fazer_clipe_de_ponta_a_ponta(s):
    musica = _pronta_para_clipe(s, fotos=('quem_recebe', 'voce'))
    uc.fazer_clipe(s, musica['id'])
    m = s.repositorio.por_id(musica['id'])
    assert m['clipe_status'] == 'pronto' and m['clipe_erro'] is None and m['clipe_pronto_em']
    assert m['clipe_gerador'] == 'simulado'
    montado = s.montador_clipe.montados[0]
    assert montado['titulo'] == 'Para Dona Lena'   # o apelido, como no resto da Música
    assert montado['cenas'][0][1] == 0.0 and montado['cenas'][0][0].name == 'retrato.jpg'
    inicios = [inicio for _, inicio in montado['cenas']]
    assert inicios == sorted(inicios)
    # custo: 1 retrato + uma linha por cena + o roteiro (sem transcrição: clipe simulado)
    assert len(_custos(s, 'retrato')) == 1 and len(_custos(s, 'cena')) == len(montado['cenas']) - 1
    assert {c['unidade'] for c in _custos(s, 'roteiro')} == {'token_entrada', 'token_saida'}
    assert not _custos(s, 'whisper')
    # ficam só o mp4, a capa, o retrato e o roteiro
    pasta = s.arquivos.pasta_clipe(musica['token'])
    assert s.arquivos.clipe(musica['token']).exists() and s.arquivos.capa_clipe(musica['token']).exists()
    assert (pasta / 'retrato.jpg').exists() and (pasta / 'roteiro.json').exists()
    assert not (pasta / 'fotos').exists() and not (pasta / 'cenas').exists()
    retrato = s.imagens[0].pedidos[0]
    assert retrato['retrato'] and len(retrato['referencias']) == 2


def test_clipe_sem_fotos_vira_erro_sem_alarme(s):
    musica = _pronta_para_clipe(s, fotos=())
    uc.fazer_clipe(s, musica['id'])
    assert s.repositorio.por_id(musica['id'])['clipe_status'] == 'erro' and not s.notificador.alertas


def test_so_roda_o_que_esta_fazendo(s):
    musica = _pronta_para_clipe(s)
    s.repositorio.atualizar(musica['id'], clipe_status='pronto')
    uc.fazer_clipe(s, musica['id'])
    assert not s.montador_clipe.montados


def test_retomada_nao_paga_de_novo_o_que_ja_foi_feito(s):
    musica = _pronta_para_clipe(s)
    s.montador_clipe.falhar = True               # 1ª rodada: tudo gerado, a montagem cai
    uc.fazer_clipe(s, musica['id'])
    assert s.repositorio.por_id(musica['id'])['clipe_status'] == 'erro'
    pagas = len(_custos(s))
    s.montador_clipe.falhar = False
    s.repositorio.comecar_clipe(musica['id'])
    pedidos_antes = len(s.imagens[0].pedidos)
    uc.fazer_clipe(s, musica['id'])
    assert s.repositorio.por_id(musica['id'])['clipe_status'] == 'pronto'
    assert len(s.imagens[0].pedidos) == pedidos_antes and len(_custos(s)) == pagas   # nada gerado de novo


def test_cena_recusada_vai_para_a_reserva(s):
    principal = GeradorImagemSimulado(falhar_com='Cena 0.0')
    principal.nome = 'fal:muse-image-2'
    reserva = GeradorImagemSimulado()
    reserva.nome = 'fal:gpt-image-2'
    s.imagens = [principal, reserva]
    musica = _pronta_para_clipe(s)
    uc.fazer_clipe(s, musica['id'])
    assert s.repositorio.por_id(musica['id'])['clipe_gerador'] == 'fal:muse-image-2'
    na_reserva = [c for c in _custos(s, 'cena') if c['gerador'] == 'fal:gpt-image-2']
    assert len(na_reserva) == 1
    assert sum(1 for p in principal.pedidos if 'Cena 0.0' in p['prompt']) == config.CLIPE_TENTATIVAS


def test_gerador_fora_do_ar_vira_erro_e_avisa_a_equipe(s):
    s.imagens = [GeradorImagemSimulado(falhar_com='Cena')]
    musica = _pronta_para_clipe(s)
    uc.fazer_clipe(s, musica['id'])
    m = s.repositorio.por_id(musica['id'])
    assert m['clipe_status'] == 'erro' and 'cenas não saíram' in m['clipe_erro']
    assert any('Clipe animado' in a for a in s.notificador.alertas)
    assert not s.montador_clipe.montados


def test_manutencao_retoma_uma_vez_e_depois_desiste(s):
    from datetime import datetime, timedelta
    musica = _pronta_para_clipe(s)
    velho = datetime.now() - timedelta(hours=1)
    s.repositorio.atualizar(musica['id'], _parado=True, clipe_rodando_em=velho)   # começou e parou de bater
    uc.manutencao(s)
    assert ('clipe', musica['id']) in s.agenda.chamadas
    assert s.repositorio.por_id(musica['id'])['clipe_erro'] == 'retomado'
    s.repositorio.atualizar(musica['id'], clipe_rodando_em=velho)                 # a retomada começou e parou de novo
    uc.manutencao(s)
    assert s.repositorio.por_id(musica['id'])['clipe_status'] == 'erro'


def test_clipe_que_nunca_comecou_volta_para_a_fila_sem_virar_erro(s):
    musica = _pronta_para_clipe(s)
    s.repositorio.atualizar(musica['id'], _parado=True)   # esperando na fila (ou perdido): nunca bateu
    for _ in range(3):
        uc.manutencao(s)
    m = s.repositorio.por_id(musica['id'])
    assert m['clipe_status'] == 'fazendo' and m['clipe_erro'] != 'retomado' and m['clipe_agendado_em']
    assert s.agenda.chamadas.count(('clipe', musica['id'])) == 3
    assert not any('Clipe animado' in a for a in s.notificador.alertas)


def test_refazer_mantem_o_retrato_e_refaz_roteiro_e_cenas(s):
    musica = _pronta_para_clipe(s)
    uc.fazer_clipe(s, musica['id'])
    pasta = s.arquivos.pasta_clipe(musica['token'])
    assert uc.refazer_clipe(s, musica['id'])
    assert (pasta / 'retrato.jpg').exists() and not (pasta / 'roteiro.json').exists()
    assert s.agenda.chamadas[-1] == ('clipe', musica['id'])
    uc.fazer_clipe(s, musica['id'])
    m = s.repositorio.por_id(musica['id'])
    assert m['clipe_status'] == 'pronto' and len(_custos(s, 'retrato')) == 1   # o retrato não foi pago de novo
    assert {c['motivo'] for c in _custos(s, 'cena')} == {'clipe', 'clipe_refeito'}


def test_refazer_sem_retrato_e_sem_fotos_nao_agenda(s):
    musica = _pronta_para_clipe(s)
    uc.fazer_clipe(s, musica['id'])
    assert not uc.refazer_clipe(s, musica['id'], manter_retrato=False)


# ------------------------------------------------------------------ configuração (o Mac de dev nunca chama IA)

def test_fora_da_producao_o_clipe_e_sempre_simulado(monkeypatch):
    monkeypatch.setenv('AMBIENTE', 'desenvolvimento')
    monkeypatch.setenv('MUSICA_CLIPE_GERADORES', 'fal:muse-image-2,fal:gpt-image-2')
    monkeypatch.delenv('MUSICA_CLIPE_PERMITIR_REAL', raising=False)
    assert config._geradores_clipe() == ['simulado']
    monkeypatch.setenv('MUSICA_CLIPE_PERMITIR_REAL', '1')
    assert config._geradores_clipe() == ['fal:muse-image-2', 'fal:gpt-image-2']


def test_em_producao_muse_e_reserva_gpt(monkeypatch):
    monkeypatch.setenv('AMBIENTE', 'producao')
    monkeypatch.delenv('MUSICA_CLIPE_GERADORES', raising=False)
    assert config._geradores_clipe() == ['fal:muse-image-2', 'fal:gpt-image-2']
    monkeypatch.setenv('MUSICA_CLIPE_GERADORES', 'fal:inventado')
    assert config._geradores_clipe() == ['simulado']


# ------------------------------------------------------------------ montagem (ffmpeg)

def test_comando_da_montagem():
    cenas = [(Path('/c/00.jpg'), 0.0), (Path('/c/01.jpg'), 8.0), (Path('/c/02.jpg'), 14.0)]
    cmd = clipe_ffmpeg.comando(cenas, Path('/m.mp3'), 30.0, Path('/s.mp4'), Path('/t.txt'), Path('/f.ttf'),
                               ffmpeg='ffmpeg')
    assert cmd.count('-loop') == 3 and cmd[cmd.index('-map') + 3] == '3:a'
    filtro = cmd[cmd.index('-filter_complex') + 1]
    assert 'xfade=transition=fade:duration=0.3:offset=8.000' in filtro
    assert 'offset=14.000' in filtro and "textfile='/t.txt'" in filtro
    assert '-t' in cmd and cmd[cmd.index('-t') + 1] == '8.300'   # cada cena dura até a próxima + a fusão


@pytest.mark.skipif(shutil.which('ffmpeg') is None, reason='ffmpeg só no container')
def test_montagem_de_verdade(tmp_path):
    from PIL import Image
    import subprocess
    mp3 = tmp_path / 'm.mp3'
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'lavfi', '-i', 'sine=frequency=330:duration=8',
                    str(mp3)], check=True)
    cenas = []
    for i, cor in enumerate(((200, 0, 0), (0, 200, 0), (0, 0, 200))):
        arquivo = tmp_path / f'{i:02d}.jpg'
        Image.new('RGB', (256, 384), cor).save(arquivo)
        cenas.append((arquivo, i * 2.5))
    montador = clipe_ffmpeg.ClipeFfmpeg(largura=216, altura=384, fps=10)
    duracao = montador.duracao(mp3)
    assert duracao == pytest.approx(8.0, abs=0.2)
    saida = tmp_path / 'clipe.mp4'
    montador.montar(cenas, mp3, duracao, saida, "Para D'Ávila: amor")
    assert saida.stat().st_size > 1000


def test_refazer_com_clipe_em_andamento_nao_apaga_o_retrato(s):
    musica = _pronta_para_clipe(s)
    uc.fazer_clipe(s, musica['id'])
    pasta = s.arquivos.pasta_clipe(musica['token'])
    (pasta / 'fotos').mkdir()
    (pasta / 'fotos' / 'quem_recebe.jpg').write_bytes(b'nova')
    s.repositorio.comecar_clipe(musica['id'])                    # outro clipe já está sendo feito
    assert not uc.refazer_clipe(s, musica['id'], manter_retrato=False)
    assert (pasta / 'retrato.jpg').exists()


def test_batimento_renova_durante_o_clipe(s):
    musica = _pronta_para_clipe(s)
    renovacoes = []
    atualizar = s.repositorio.atualizar
    s.repositorio.atualizar = lambda mid, **c: (renovacoes.append(1) if 'clipe_rodando_em' in c else None,
                                                atualizar(mid, **c))
    uc.fazer_clipe(s, musica['id'])
    cenas = len(s.montador_clipe.montados[0]['cenas']) - 1
    assert len(renovacoes) >= cenas + 2   # retrato, roteiro, cada cena e a montagem


def test_limpeza_apaga_fotos_e_retrato_depois_do_prazo(s):
    from datetime import datetime, timedelta
    musica = _pronta_para_clipe(s)
    uc.fazer_clipe(s, musica['id'])
    pasta = s.arquivos.pasta_clipe(musica['token'])
    assert uc.limpar_clipes(s) == 0                              # ainda no prazo da troca grátis
    s.repositorio.atualizar(musica['id'], clipe_pronto_em=datetime.now() - timedelta(days=8))
    assert uc.limpar_clipes(s) == 1
    assert not (pasta / 'retrato.jpg').exists() and not (pasta / 'roteiro.json').exists()
    assert s.arquivos.clipe(musica['token']).exists()             # o clipe dela fica
    assert uc.limpar_clipes(s) == 0                              # uma vez só
    assert not uc.refazer_clipe(s, musica['id'])                 # sem retrato nem fotos: pede as fotos de novo


def test_segunda_tarefa_do_mesmo_clipe_sai_sem_gastar(s):
    musica = _pronta_para_clipe(s)
    s.repositorio.musicas[musica['id']]['clipe_rodando_em'] = __import__('datetime').datetime.now()   # outra viva
    uc.fazer_clipe(s, musica['id'])
    assert not s.imagens[0].pedidos and not s.montador_clipe.montados
    assert s.repositorio.por_id(musica['id'])['clipe_status'] == 'fazendo'


# ------------------------------------------------------------------ música refeita ou ajustada

def _rascunho_pronto(s, musica):
    rascunho = uc.criar_rascunho(s, musica['id'], {})
    uc.gerar_rascunho(s, rascunho['id'])
    uc.consultar(s, rascunho['id'])
    return rascunho


def test_musica_refeita_refaz_o_clipe_sem_cobrar_com_o_retrato(s):
    musica = _pronta_para_clipe(s)
    uc.fazer_clipe(s, musica['id'])
    pasta = s.arquivos.pasta_clipe(musica['token'])
    resultado = uc.usar_rascunho(s, _rascunho_pronto(s, musica)['id'], avisar=True)
    m = s.repositorio.por_id(musica['id'])
    assert resultado['clipe'] == 'refeito' and m['clipe_status'] == 'fazendo'
    assert s.agenda.chamadas[-1] == ('clipe', musica['id'])
    assert (pasta / 'retrato.jpg').exists() and not (pasta / 'roteiro.json').exists()   # roteiro novo, letra nova
    assert not m['clipe_fotos_trocadas']                                                # a troca grátis continua dela
    assert 'clipe animado está sendo refeito' in s.notificador.emails[-1]['html']


def test_musica_refeita_depois_da_limpeza_pede_as_fotos_de_novo(s):
    from datetime import datetime, timedelta
    musica = _pronta_para_clipe(s)
    uc.fazer_clipe(s, musica['id'])
    s.repositorio.atualizar(musica['id'], clipe_pronto_em=datetime.now() - timedelta(days=8))
    uc.limpar_clipes(s)
    resultado = uc.usar_rascunho(s, _rascunho_pronto(s, musica)['id'], avisar=True)
    m = s.repositorio.por_id(musica['id'])
    assert resultado['clipe'] == 'fotos' and m['clipe_status'] is None
    assert uc.tem_clipe_pronto(s, m)                  # o clipe antigo continua até ela mandar as fotos
    assert 'escolha as fotos de novo' in s.notificador.emails[-1]['html']


def test_musica_nao_muda_com_o_clipe_sendo_feito(s):
    musica = _pronta_para_clipe(s)   # 'fazendo'
    with pytest.raises(uc.Recusa, match='clipe animado'):
        uc.usar_rascunho(s, _rascunho_pronto(s, musica)['id'])


def test_musica_refeita_sem_clipe_nao_mexe_no_clipe(s):
    musica = _com_previa(s)
    _pagar(s, musica, recursos=('musica',))
    assert uc.usar_rascunho(s, _rascunho_pronto(s, musica)['id'], avisar=False)['clipe'] is None
    assert s.repositorio.por_id(musica['id'])['clipe_status'] is None


# ------------------------------------------------------------------ correções da revisão (22/12)

def test_retrato_bate_antes_de_cada_tentativa(s, tmp_path):
    batidas = []
    s.imagens[:] = [GeradorImagemSimulado(falhar_com='portrait'), GeradorImagemSimulado()]
    destino = tmp_path / 'retrato.jpg'
    feito = uc._imagem_com_reserva(s, 'portrait', [], destino, retrato=True, batimento=lambda: batidas.append(1))
    assert feito and len(batidas) == config.CLIPE_TENTATIVAS + 1   # 2 falhas no principal + 1 na reserva


def test_retomada_da_ao_clipe_o_prazo_da_fila(s):
    musica = _pronta_para_clipe(s)
    s.repositorio.atualizar(musica['id'], _parado=True, clipe_rodando_em=datetime_agora())
    assert uc._retomar_clipes(s) == 1
    m = s.repositorio.por_id(musica['id'])
    assert m['clipe_erro'] == 'retomado' and m['clipe_rodando_em'] is None and m['clipe_status'] == 'fazendo'


def datetime_agora():
    from datetime import datetime
    return datetime.now()


def test_outra_versao_no_tentar_de_novo_refaz_o_roteiro_e_mantem_o_retrato(s):
    import io
    musica = _pronta_para_clipe(s)
    pasta = s.arquivos.pasta_clipe(musica['token'])
    s.repositorio.atualizar(musica['id'], faixas=[{'numero': 1}, {'numero': 2}], clipe_versao=1)
    (pasta / 'retrato.jpg').write_bytes(b'r')
    (pasta / 'roteiro.json').write_text('{}')
    (pasta / 'cenas').mkdir()
    import os
    os.utime(pasta / 'fotos' / 'quem_recebe.jpg', (0, 0))   # fotos mais velhas que o retrato: "tentar de novo"
    _clipe_falhou = uc._clipe_falhou
    _clipe_falhou(s, s.repositorio.por_id(musica['id']), 'montagem: teste', alertar_equipe=False)
    pedido = next(p for p in s.repositorio.pedidos.values() if s.repositorio.do_pedido(p['id']))
    uc.iniciar_clipe(s, pedido['guid'], 2, True)
    assert (pasta / 'retrato.jpg').exists()
    assert not (pasta / 'roteiro.json').exists() and not (pasta / 'cenas').exists()
    assert s.repositorio.por_id(musica['id'])['clipe_versao'] == 2


def test_mesma_versao_no_tentar_de_novo_reaproveita_o_roteiro(s):
    import os
    musica = _pronta_para_clipe(s)
    pasta = s.arquivos.pasta_clipe(musica['token'])
    s.repositorio.atualizar(musica['id'], clipe_versao=1)
    (pasta / 'retrato.jpg').write_bytes(b'r')
    (pasta / 'roteiro.json').write_text('{}')
    os.utime(pasta / 'fotos' / 'quem_recebe.jpg', (0, 0))
    uc._clipe_falhou(s, s.repositorio.por_id(musica['id']), 'montagem: teste', alertar_equipe=False)
    pedido = next(p for p in s.repositorio.pedidos.values() if s.repositorio.do_pedido(p['id']))
    uc.iniciar_clipe(s, pedido['guid'], 1, True)
    assert (pasta / 'roteiro.json').exists()


def test_musica_refeita_com_o_clipe_na_fila_tira_o_roteiro_antigo(s, monkeypatch):
    musica = _pronta_para_clipe(s)
    uc.fazer_clipe(s, musica['id'])
    pasta = s.arquivos.pasta_clipe(musica['token'])
    assert (pasta / 'roteiro.json').exists()
    rascunho = _rascunho_pronto(s, musica)

    def tentar_de_novo_ao_mesmo_tempo(s_, musica_id, manter_retrato=True):
        s_.repositorio.atualizar(musica_id, clipe_status='fazendo', clipe_rodando_em=None, clipe_versao=9)
        return False
    monkeypatch.setattr(uc, 'refazer_clipe', tentar_de_novo_ao_mesmo_tempo)
    assert uc.usar_rascunho(s, rascunho['id'], avisar=False)['clipe'] == 'refeito'
    m = s.repositorio.por_id(musica['id'])
    assert not (pasta / 'roteiro.json').exists() and (pasta / 'retrato.jpg').exists()
    assert m['clipe_versao'] in [f['numero'] for f in m['faixas']]


def test_musica_refeita_no_instante_da_troca_de_fotos_nao_perde_o_clipe(s, monkeypatch):
    musica = _pronta_para_clipe(s)
    uc.fazer_clipe(s, musica['id'])
    rascunho = _rascunho_pronto(s, musica)

    def troca_ao_mesmo_tempo(s_, musica_id, manter_retrato=True):
        s_.repositorio.atualizar(musica_id, clipe_status='fazendo')   # ela tocou em "trocar as fotos" agora
        return False
    monkeypatch.setattr(uc, 'refazer_clipe', troca_ao_mesmo_tempo)
    assert uc.usar_rascunho(s, rascunho['id'], avisar=False)['clipe'] == 'refeito'
    assert s.repositorio.por_id(musica['id'])['clipe_status'] == 'fazendo'


FONTE = Path(clipe_ffmpeg.__file__).resolve().parent.parent / 'static' / 'fonts' / 'Figtree.ttf'


def test_titulo_curto_fica_grande_numa_linha():
    assert clipe_ffmpeg.linhas_do_titulo('Para Ana', FONTE) == (['Para Ana'], 140)


def test_titulo_que_nao_cabe_encolhe_ou_quebra_em_duas_linhas():
    from PIL import ImageFont
    for titulo in ('Para Dona Lena', 'Para Maria Aparecida', 'Para Ana, Bia, Carla, Duda e Eduarda'):
        linhas, tamanho = clipe_ffmpeg.linhas_do_titulo(titulo, FONTE)
        fonte = ImageFont.truetype(str(FONTE), tamanho)
        assert all(fonte.getlength(l) <= 1080 * 0.88 for l in linhas), (titulo, tamanho)
        assert ' '.join(linhas) == titulo
    assert len(clipe_ffmpeg.linhas_do_titulo('Para Ana, Bia, Carla, Duda e Eduarda', FONTE)[0]) == 2


def test_comando_com_duas_linhas_de_titulo():
    cenas = [(Path('/c/00.jpg'), 0.0), (Path('/c/01.jpg'), 8.0)]
    cmd = clipe_ffmpeg.comando(cenas, Path('/m.mp3'), 30.0, Path('/s.mp4'), [Path('/t0.txt'), Path('/t1.txt')],
                               Path('/f.ttf'), ffmpeg='ffmpeg', tamanho_fonte=92)
    filtro = cmd[cmd.index('-filter_complex') + 1]
    assert "textfile='/t0.txt'" in filtro and "textfile='/t1.txt'" in filtro
    assert 'fontsize=92' in filtro and 'y=h*0.13+110' in filtro
