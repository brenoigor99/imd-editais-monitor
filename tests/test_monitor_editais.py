import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import monitor_editais
from monitor_editais import (
    _consta_no_historico_legado,
    extrair_editais,
    formatar_mensagem,
)


class MonitorEditaisTest(unittest.TestCase):
    def test_envio_telegram_sem_configuracao_nao_considera_sucesso(self):
        with patch.dict('os.environ', {}, clear=True):
            self.assertFalse(monitor_editais.enviar_telegram('Teste'))

    def test_extrai_cards_individuais_sem_texto_agregado(self):
        html = '''
        <div class="box-card">
          <a href="/portal/visualizar/123">
            <span class="box-card-badge">001/2026 - Projeto Exemplo</span>
            <div class="box-card-content">
              <h5 class="card-title">Processo seletivo</h5>
              <p class="card-text">Inscrições até 10/12/2026</p>
              <div class="tags"><small>Bolsa de Pesquisa</small></div>
            </div>
          </a>
          <a href="/portal/visualizar/124">
            <span class="box-card-badge">002/2026 - Outro Projeto</span>
            <h5 class="card-title">Seleção de bolsistas</h5>
          </a>
        </div>
        '''

        editais = extrair_editais(html)

        self.assertEqual(
            list(editais),
            [
                'https://portal.imd.ufrn.br/portal/visualizar/123',
                'https://portal.imd.ufrn.br/portal/visualizar/124',
            ],
        )
        self.assertEqual(editais[
            'https://portal.imd.ufrn.br/portal/visualizar/123'
        ]['identificacao'], '001/2026 - Projeto Exemplo')
        self.assertEqual(editais[
            'https://portal.imd.ufrn.br/portal/visualizar/123'
        ]['categoria'], 'Bolsa de Pesquisa')

    def test_lista_de_editais_em_andamento_exclui_encerrados(self):
        html = '''
        <div class="box-card border-color-andamento">
          <a href="/portal/visualizar/123">Em andamento</a>
        </div>
        <div class="box-card border-color-encerrado">
          <a href="/portal/visualizar/124">Encerrado</a>
        </div>
        '''

        self.assertEqual(
            monitor_editais.extrair_urls_editais_em_andamento(html),
            {'https://portal.imd.ufrn.br/portal/visualizar/123'},
        )

    def test_atualizacao_mostra_somente_os_campos_alterados(self):
        anterior = {
            'identificacao': '001/2026 - Projeto Exemplo',
            'titulo': 'Processo seletivo',
            'inscricoes': 'Inscrições até 10/12/2026',
            'categoria': 'Bolsa de Pesquisa',
        }
        atual = {
            **anterior,
            'inscricoes': 'Inscrições até 20/12/2026',
        }

        mensagem = formatar_mensagem(
            'https://portal.imd.ufrn.br/portal/visualizar/123',
            atual,
            anterior,
        )

        self.assertIn('🔄 Edital atualizado', mensagem)
        self.assertIn(
            'Prazo: Inscrições até 10/12/2026 → Inscrições até 20/12/2026',
            mensagem,
        )
        self.assertNotIn('Categoria:', mensagem)
        self.assertNotIn('Seleção:', mensagem)

    def test_historico_legado_nao_confunde_titulos_genericos(self):
        edital = {
            'identificacao': '001/2026 - Projeto Novo',
            'titulo': 'Processo Seletivo Simplificado',
            'inscricoes': 'Inscrições até 10/12/2026',
            'categoria': 'Bolsa de Pesquisa',
        }

        self.assertFalse(
            _consta_no_historico_legado(
                edital,
                ['Processo Seletivo Simplificado Inscrições até 10/12/2026'],
            )
        )
        self.assertTrue(
            _consta_no_historico_legado(
                edital,
                ['001/2026 - PROJETO NOVO Processo Seletivo Simplificado'],
            )
        )
        self.assertTrue(
            _consta_no_historico_legado(
                {
                    **edital,
                    'identificacao': '003/2026 - Projeto UX',
                    'titulo': 'DESIGNER UX/UI TRAINEE',
                    'inscricoes': 'Inscrições até 18/10/2026 | 1 vaga | R$2.000,00',
                    'categoria': 'Bolsas de Pesquisa',
                },
                [
                    'DESIGNER UX/UI TRAINEE Inscrições até 18/10/2026 | '
                    '1 vaga | R$2.000,00 Bolsas de Pesquisa'
                ],
            )
        )

    def test_monitor_suprime_duplicatas_e_notifica_alteracoes(self):
        def pagina(prazo):
            return f'''
            <div class="box-card border-color-andamento">
              <a href="/portal/visualizar/123">
                <span class="box-card-badge">001/2026 - Projeto Exemplo</span>
                <h5 class="card-title">Processo seletivo</h5>
                <p class="card-text">{prazo}</p>
                <div class="tags"><small>Bolsa de Pesquisa</small></div>
              </a>
            </div>
            '''

        with tempfile.TemporaryDirectory() as diretorio:
            caminho_historico = Path(diretorio) / 'historico.json'
            resposta = Mock()
            resposta.text = pagina('Inscrições até 10/12/2026')

            with (
                patch.object(monitor_editais, 'HISTORICO_FILE', str(caminho_historico)),
                patch.object(monitor_editais, 'carregar_editais_seguidos', return_value=set()),
                patch.object(
                    monitor_editais,
                    'processar_atualizacoes_telegram',
                    return_value=(0, False, True),
                ),
                patch.object(monitor_editais.requests, 'get', return_value=resposta),
                patch.object(monitor_editais, 'enviar_telegram', return_value=True) as enviar,
            ):
                monitor_editais.monitorar()
                monitor_editais.monitorar()
                resposta.text = pagina('Inscrições até 20/12/2026')
                monitor_editais.monitorar()

            self.assertEqual(enviar.call_count, 2)
            self.assertIn('🆕 Novo edital', enviar.call_args_list[0].args[0])
            self.assertIn('🔄 Edital atualizado', enviar.call_args_list[1].args[0])
            self.assertIn('10/12/2026 → Inscrições até 20/12/2026',
                          enviar.call_args_list[1].args[0])
            self.assertEqual(json.loads(caminho_historico.read_text())['version'], 4)
            botoes = enviar.call_args_list[0].kwargs['reply_markup']['inline_keyboard']
            self.assertEqual(botoes[0][0]['callback_data'], 's:123')

    def test_baixar_repete_a_tentativa_apos_erro_de_rede(self):
        resposta = Mock()
        resposta.text = '<html>ok</html>'

        with (
            patch.object(
                monitor_editais.requests,
                'get',
                side_effect=[monitor_editais.requests.Timeout('timeout'), resposta],
            ) as requisicao,
            patch.object(monitor_editais.time, 'sleep') as dormir,
        ):
            resultado = monitor_editais.baixar(
                'https://portal.imd.ufrn.br/portal/editais',
                tentativas=2,
                timeout=8,
                intervalo=2,
            )

        self.assertEqual(resultado, '<html>ok</html>')
        self.assertEqual(requisicao.call_count, 2)
        dormir.assert_called_once_with(2)

    def test_detecta_publicacao_adicionada_apos_primeira_pagina_vazia(self):
        url = 'https://portal.imd.ufrn.br/portal/visualizar/123'
        paginas = {}
        publicada = '''
        <table>
          <tr><td>21/12/2026</td><td>Resultado</td></tr>
        </table>
        '''

        with (
            patch.object(monitor_editais, 'baixar', side_effect=['<html></html>', publicada]),
            patch.object(monitor_editais, 'enviar_telegram', return_value=True) as enviar,
        ):
            monitor_editais.verificar_publicacoes([url], {}, paginas, {'123'})
            lidas, enviadas, falhas_envio, falhas_leitura = (
                monitor_editais.verificar_publicacoes([url], {}, paginas, {'123'})
            )

        self.assertEqual(paginas[url], [{'data': '21/12/2026', 'nome': 'Resultado', 'link': ''}])
        self.assertEqual((lidas, enviadas, falhas_envio, falhas_leitura), (1, 1, 0, 0))
        enviar.assert_called_once()

    def test_clique_no_botao_inscreve_edital_selecionado(self):
        atualizacoes = [
            {
                'update_id': 41,
                'callback_query': {
                    'id': 'callback-1',
                    'data': 's:907',
                    'message': {'chat': {'id': 123}},
                },
            },
            {
                'update_id': 42,
                'callback_query': {
                    'id': 'callback-2',
                    'data': 'u:910',
                    'message': {'chat': {'id': 123}},
                },
            },
        ]
        resposta_updates = Mock(ok=True)
        resposta_updates.json.return_value = {'ok': True, 'result': atualizacoes}
        resposta_callback = Mock(ok=True)
        resposta_callback.json.return_value = {'ok': True}
        ids_seguidos = {'910'}

        with (
            patch.dict(
                'os.environ',
                {'TELEGRAM_TOKEN': 'token-de-teste', 'TELEGRAM_CHAT_ID': '123'},
            ),
            patch.object(monitor_editais.requests, 'get', return_value=resposta_updates),
            patch.object(monitor_editais.requests, 'post', return_value=resposta_callback),
            patch.object(monitor_editais, 'enviar_telegram', return_value=True) as enviar,
        ):
            offset, alterada, sucesso = monitor_editais.processar_atualizacoes_telegram(
                0,
                ids_seguidos,
                {},
                {},
                {},
            )

        self.assertEqual(offset, 43)
        self.assertTrue(alterada)
        self.assertTrue(sucesso)
        self.assertEqual(ids_seguidos, {'907'})
        self.assertIn('edital 910', enviar.call_args_list[1].args[0])

    def test_comando_editais_envia_menu_com_botoes(self):
        atualizacao = {
            'update_id': 7,
            'message': {'chat': {'id': 123}, 'text': '/editais'},
        }
        resposta = Mock(ok=True)
        resposta.json.return_value = {'ok': True, 'result': [atualizacao]}
        editais = {
            'https://portal.imd.ufrn.br/portal/visualizar/907': {
                'identificacao': '001/2026 - Projeto Exemplo',
            },
        }
        editais_conhecidos = {
            **editais,
            'https://portal.imd.ufrn.br/portal/visualizar/908': {
                'identificacao': '002/2026 - Projeto Encerrado',
            },
        }
        paginas = {
            'https://portal.imd.ufrn.br/portal/visualizar/907': [
                {'nome': 'Edital de Seleção'},
                {'nome': 'Homologação'},
            ],
        }

        with (
            patch.dict(
                'os.environ',
                {'TELEGRAM_TOKEN': 'token-de-teste', 'TELEGRAM_CHAT_ID': '123'},
            ),
            patch.object(monitor_editais.requests, 'get', return_value=resposta),
            patch.object(monitor_editais, 'enviar_telegram', return_value=True) as enviar,
        ):
            offset, alterada, sucesso = monitor_editais.processar_atualizacoes_telegram(
                0,
                set(),
                editais,
                editais_conhecidos,
                paginas,
            )

        teclado = enviar.call_args.kwargs['reply_markup']
        self.assertEqual(offset, 8)
        self.assertFalse(alterada)
        self.assertTrue(sucesso)
        self.assertIn('001/2026 - Projeto Exemplo', enviar.call_args.args[0])
        self.assertIn('Edital de Seleção', enviar.call_args.args[0])
        self.assertIn('Homologação', enviar.call_args.args[0])
        self.assertNotIn('Projeto Encerrado', enviar.call_args.args[0])
        self.assertEqual(
            teclado['inline_keyboard'][0][0]['callback_data'],
            's:907',
        )
        self.assertEqual(len(teclado['inline_keyboard'][0]), 1)

    def test_comando_seguidos_lista_edital_encerrado(self):
        atualizacao = {
            'update_id': 9,
            'message': {'chat': {'id': 123}, 'text': '/seguidos'},
        }
        resposta = Mock(ok=True)
        resposta.json.return_value = {'ok': True, 'result': [atualizacao]}
        encerrado = {
            'https://portal.imd.ufrn.br/portal/visualizar/908': {
                'identificacao': '002/2026 - Projeto Encerrado',
            },
        }

        with (
            patch.dict(
                'os.environ',
                {'TELEGRAM_TOKEN': 'token-de-teste', 'TELEGRAM_CHAT_ID': '123'},
            ),
            patch.object(monitor_editais.requests, 'get', return_value=resposta),
            patch.object(monitor_editais, 'enviar_telegram', return_value=True) as enviar,
        ):
            monitor_editais.processar_atualizacoes_telegram(
                0,
                {'908'},
                {},
                encerrado,
                {
                    'https://portal.imd.ufrn.br/portal/visualizar/908': [
                        {'nome': 'Edital'},
                        {'nome': 'Resultado final'},
                    ],
                },
            )

        self.assertIn('Projeto Encerrado', enviar.call_args.args[0])
        self.assertIn('Resultado final', enviar.call_args.args[0])
        self.assertEqual(
            enviar.call_args.kwargs['reply_markup']['inline_keyboard'][0][0]['callback_data'],
            'u:908',
        )
        self.assertEqual(
            len(enviar.call_args.kwargs['reply_markup']['inline_keyboard'][0]),
            1,
        )

    def test_cliques_repetidos_nao_enviam_confirmacao_duplicada(self):
        atualizacoes = [
            {
                'update_id': 11,
                'callback_query': {
                    'id': 'callback-1',
                    'data': 's:907',
                    'message': {'chat': {'id': 123}},
                },
            },
            {
                'update_id': 12,
                'callback_query': {
                    'id': 'callback-2',
                    'data': 's:907',
                    'message': {'chat': {'id': 123}},
                },
            },
        ]
        resposta_updates = Mock(ok=True)
        resposta_updates.json.return_value = {'ok': True, 'result': atualizacoes}
        resposta_callback = Mock(ok=True)
        resposta_callback.json.return_value = {'ok': True}

        with (
            patch.dict(
                'os.environ',
                {'TELEGRAM_TOKEN': 'token-de-teste', 'TELEGRAM_CHAT_ID': '123'},
            ),
            patch.object(monitor_editais.requests, 'get', return_value=resposta_updates),
            patch.object(monitor_editais.requests, 'post', return_value=resposta_callback),
            patch.object(monitor_editais, 'enviar_telegram', return_value=True) as enviar,
        ):
            offset, alterada, sucesso = monitor_editais.processar_atualizacoes_telegram(
                0,
                set(),
                {},
                {},
                {},
            )

        self.assertEqual(offset, 13)
        self.assertTrue(alterada)
        self.assertTrue(sucesso)
        self.assertEqual(enviar.call_count, 1)
        self.assertIn('Pronto!', enviar.call_args.args[0])

    def test_monitor_salva_selecao_feita_no_telegram(self):
        atualizacao = {
            'update_id': 10,
            'callback_query': {
                'id': 'callback-1',
                'data': 's:907',
                'message': {'chat': {'id': 123}},
            },
        }
        resposta_updates = Mock(ok=True)
        resposta_updates.json.return_value = {'ok': True, 'result': [atualizacao]}
        resposta_callback = Mock(ok=True)
        resposta_callback.json.return_value = {'ok': True}
        pagina_principal = '''
        <div class="box-card border-color-andamento">
          <a href="/portal/visualizar/907">
            <span class="box-card-badge">001/2026 - Projeto Exemplo</span>
            <h5 class="card-title">Processo seletivo</h5>
          </a>
        </div>
        '''

        with tempfile.TemporaryDirectory() as diretorio:
            caminho_historico = Path(diretorio) / 'historico.json'
            caminho_seguidos = Path(diretorio) / 'editais_seguidos.json'
            caminho_seguidos.write_text('[]')

            with (
                patch.dict(
                    'os.environ',
                    {'TELEGRAM_TOKEN': 'token-de-teste', 'TELEGRAM_CHAT_ID': '123'},
                ),
                patch.object(monitor_editais, 'HISTORICO_FILE', str(caminho_historico)),
                patch.object(
                    monitor_editais,
                    'EDITAIS_SEGUIDOS_FILE',
                    str(caminho_seguidos),
                ),
                patch.object(
                    monitor_editais,
                    'baixar',
                    side_effect=[pagina_principal, '<html></html>'],
                ),
                patch.object(
                    monitor_editais.requests,
                    'get',
                    return_value=resposta_updates,
                ),
                patch.object(
                    monitor_editais.requests,
                    'post',
                    return_value=resposta_callback,
                ),
                patch.object(monitor_editais, 'enviar_telegram', return_value=True),
            ):
                self.assertTrue(monitor_editais.monitorar())

            selecionados = json.loads(caminho_seguidos.read_text())
            historico = json.loads(caminho_historico.read_text())

        self.assertEqual(selecionados, ['907'])
        self.assertEqual(historico['telegram_offset'], 11)

    def test_silencia_publicacao_de_edital_nao_selecionado(self):
        url = 'https://portal.imd.ufrn.br/portal/visualizar/123'
        paginas = {
            url: [{'data': '20/12/2026', 'nome': 'Edital', 'link': ''}],
        }
        html = '''
        <table>
          <tr><td>20/12/2026</td><td>Edital</td></tr>
          <tr><td>21/12/2026</td><td>Resultado</td></tr>
        </table>
        '''

        with (
            patch.object(monitor_editais, 'baixar', return_value=html),
            patch.object(monitor_editais, 'enviar_telegram') as enviar,
        ):
            resultado = monitor_editais.verificar_publicacoes([url], {}, paginas, set())

        self.assertEqual(resultado, (1, 0, 0, 0))
        self.assertEqual(len(paginas[url]), 2)
        enviar.assert_not_called()

    def test_falha_se_uma_pagina_de_edital_nao_puder_ser_lida(self):
        url_inacessivel = 'https://portal.imd.ufrn.br/portal/visualizar/123'
        url_acessivel = 'https://portal.imd.ufrn.br/portal/visualizar/124'
        pagina_principal = '''
        <a href="/portal/visualizar/123">
          <span class="box-card-badge">001/2026 - Projeto A</span>
          <h5 class="card-title">Edital A</h5>
        </a>
        <a href="/portal/visualizar/124">
          <span class="box-card-badge">002/2026 - Projeto B</span>
          <h5 class="card-title">Edital B</h5>
        </a>
        '''
        pagina_edital = '''
        <table>
          <tr><td>21/12/2026</td><td>Edital de Seleção</td></tr>
        </table>
        '''

        with tempfile.TemporaryDirectory() as diretorio:
            caminho_historico = Path(diretorio) / 'historico.json'
            with (
                patch.object(monitor_editais, 'HISTORICO_FILE', str(caminho_historico)),
                patch.object(monitor_editais, 'carregar_editais_seguidos', return_value=set()),
                patch.object(
                    monitor_editais,
                    'processar_atualizacoes_telegram',
                    return_value=(0, False, True),
                ),
                patch.object(
                    monitor_editais,
                    'baixar',
                    side_effect=[pagina_principal, None, pagina_edital],
                ),
                patch.object(monitor_editais, 'enviar_telegram', return_value=True),
            ):
                self.assertFalse(monitor_editais.monitorar())

            historico = json.loads(caminho_historico.read_text())

        self.assertEqual(historico['version'], 4)
        self.assertNotIn(url_inacessivel, historico['paginas'])
        self.assertIn(url_acessivel, historico['paginas'])


if __name__ == '__main__':
    unittest.main()
