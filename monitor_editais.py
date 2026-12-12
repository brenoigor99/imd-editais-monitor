import json
import os
import sys
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

HISTORICO_FILE = 'editais_vistos.json'
BASE_URL = 'https://portal.imd.ufrn.br'
URL_PORTAL = f'{BASE_URL}/portal/editais'

CAMPOS_EDITAL = {
    'identificacao': 'Edital',
    'titulo': 'Seleção',
    'inscricoes': 'Prazo',
    'categoria': 'Categoria',
}


def carregar_historico():
    """Carrega o histórico novo ou os textos salvos pelas versões anteriores."""
    if not os.path.exists(HISTORICO_FILE):
        return {}, []

    try:
        with open(HISTORICO_FILE, 'r', encoding='utf-8') as arquivo:
            dados = json.load(arquivo)
    except (OSError, json.JSONDecodeError) as erro:
        raise RuntimeError(f'Erro ao carregar histórico: {erro}') from erro

    if isinstance(dados, list) and all(isinstance(item, str) for item in dados):
        return {}, dados

    if (
        isinstance(dados, dict)
        and dados.get('version') == 2
        and isinstance(dados.get('items'), dict)
        and isinstance(dados.get('legacy', []), list)
        and all(
            isinstance(url, str) and isinstance(edital, dict)
            for url, edital in dados['items'].items()
        )
        and all(isinstance(item, str) for item in dados.get('legacy', []))
    ):
        return dados['items'], dados.get('legacy', [])

    raise ValueError('Formato inválido no arquivo de histórico de editais.')


def salvar_historico(historico, historico_legado):
    """Salva os dados usados para detectar novas publicações e alterações."""
    with open(HISTORICO_FILE, 'w', encoding='utf-8') as arquivo:
        json.dump(
            {
                'version': 2,
                'items': historico,
                'legacy': historico_legado,
            },
            arquivo,
            ensure_ascii=False,
            indent=2,
        )


def extrair_editais(html):
    """Extrai cada card pelo link próprio, sem capturar contêineres agregados."""
    soup = BeautifulSoup(html, 'html.parser')
    editais = {}

    for link in soup.select('a[href*="/portal/visualizar/"]'):
        identificacao = link.select_one('.box-card-badge')
        titulo = link.select_one('.card-title')
        inscricoes = link.select_one('.card-text')
        categorias = link.select('.tags small')

        edital = {
            'identificacao': ' '.join(identificacao.get_text(' ', strip=True).split())
            if identificacao
            else '',
            'titulo': ' '.join(titulo.get_text(' ', strip=True).split())
            if titulo
            else '',
            'inscricoes': ' '.join(inscricoes.get_text(' ', strip=True).split())
            if inscricoes
            else '',
            'categoria': ', '.join(
                ' '.join(categoria.get_text(' ', strip=True).split())
                for categoria in categorias
            ),
        }

        if not edital['identificacao'] and not edital['titulo']:
            continue

        editais[urljoin(BASE_URL, link['href'])] = edital

    return editais


def _normalizar(texto):
    return ' '.join(texto.casefold().split())


def _consta_no_historico_legado(edital, historico_legado):
    registros = [_normalizar(registro) for registro in historico_legado]
    identificacao = _normalizar(edital['identificacao'])
    if identificacao and any(identificacao in registro for registro in registros):
        return True

    campos = (
        _normalizar(edital['titulo']),
        _normalizar(edital['inscricoes']),
        _normalizar(edital['categoria']),
    )
    return bool(
        len(campos[0]) >= 20
        and all(campos)
        and any(all(campo in registro for campo in campos) for registro in registros)
    )


def formatar_mensagem(url, edital, anterior=None):
    """Monta um alerta curto; em atualizações, inclui somente campos alterados."""
    if anterior is None:
        linhas = ['🆕 Novo edital', edital['identificacao']]
        for campo in ('titulo', 'inscricoes', 'categoria'):
            if edital[campo]:
                linhas.append(f'{CAMPOS_EDITAL[campo]}: {edital[campo]}')
    else:
        linhas = ['🔄 Edital atualizado', edital['identificacao']]
        for campo, rotulo in CAMPOS_EDITAL.items():
            valor_anterior = anterior.get(campo, '')
            valor_atual = edital.get(campo, '')
            if valor_anterior != valor_atual:
                anterior_exibido = valor_anterior or 'não informado'
                atual_exibido = valor_atual or 'removido'
                linhas.append(
                    f'{rotulo}: {anterior_exibido} → {atual_exibido}'
                )

    linhas.extend(('', f'🔗 {url}'))
    return '\n'.join(linhas)


def enviar_telegram(mensagem):
    """Envia a mensagem e informa se o Telegram a aceitou."""
    token = os.environ.get('TELEGRAM_TOKEN')
    chat_id = os.environ.get('TELEGRAM_CHAT_ID')

    if not token or not chat_id:
        print('Erro: TELEGRAM_TOKEN ou TELEGRAM_CHAT_ID não configurados.')
        return False

    url = f'https://api.telegram.org/bot{token}/sendMessage'
    payload = {
        'chat_id': chat_id,
        'text': mensagem,
        'disable_web_page_preview': True,
    }

    try:
        resposta = requests.post(url, data=payload, timeout=10)
    except requests.RequestException as erro:
        print(f'Falha na conexão com o Telegram: {erro}')
        return False

    if not resposta.ok:
        print(f'Erro ao enviar para o Telegram: {resposta.text}')
        return False

    try:
        resultado = resposta.json()
    except ValueError:
        print('Erro ao enviar para o Telegram: resposta inválida.')
        return False

    if not resultado.get('ok'):
        print(f"Erro ao enviar para o Telegram: {resultado.get('description', resultado)}")
        return False

    return True


def monitorar():
    historico, historico_legado = carregar_historico()
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
    }

    try:
        resposta = requests.get(URL_PORTAL, headers=headers, timeout=15)
        resposta.raise_for_status()
    except requests.RequestException as erro:
        print(f'Erro ao acessar o portal do IMD: {erro}')
        return False

    editais = extrair_editais(resposta.text)
    if not editais:
        print('Nenhum edital encontrado; histórico preservado.')
        return True

    novos = 0
    atualizados = 0
    falhas_envio = 0
    historico_alterado = False

    for url, edital in editais.items():
        anterior = historico.get(url)

        if anterior is None and _consta_no_historico_legado(edital, historico_legado):
            historico[url] = edital
            historico_alterado = True
            continue

        if anterior == edital:
            continue

        mensagem = formatar_mensagem(url, edital, anterior)
        if not enviar_telegram(mensagem):
            falhas_envio += 1
            continue

        historico[url] = edital
        historico_alterado = True
        if anterior is None:
            novos += 1
        else:
            atualizados += 1

    if historico_alterado:
        salvar_historico(historico, historico_legado)

    if novos or atualizados:
        print(f'Sucesso: {novos} novo(s) e {atualizados} atualizado(s) notificado(s).')
    else:
        print('Nenhum edital novo ou atualizado nesta verificação.')

    if falhas_envio:
        print(
            f'Erro: {falhas_envio} edital(is) não foi/foram enviado(s) ao Telegram.',
            'Confirme TELEGRAM_TOKEN e TELEGRAM_CHAT_ID.',
        )
        return False

    return True


if __name__ == '__main__':
    sys.exit(0 if monitorar() else 1)
