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
            <a href="/portal/visualizar/123">
              <span class="box-card-badge">001/2026 - Projeto Exemplo</span>
              <h5 class="card-title">Processo seletivo</h5>
              <p class="card-text">{prazo}</p>
              <div class="tags"><small>Bolsa de Pesquisa</small></div>
            </a>
            '''

        with tempfile.TemporaryDirectory() as diretorio:
            caminho_historico = Path(diretorio) / 'historico.json'
            resposta = Mock()
            resposta.text = pagina('Inscrições até 10/12/2026')

            with (
                patch.object(monitor_editais, 'HISTORICO_FILE', str(caminho_historico)),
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
            self.assertEqual(json.loads(caminho_historico.read_text())['version'], 2)


if __name__ == '__main__':
    unittest.main()
