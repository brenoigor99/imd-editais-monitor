import json
import os
import re
import sys
import time
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

HISTORICO_FILE = 'editais_vistos.json'
EDITAIS_SEGUIDOS_FILE = 'editais_seguidos.json'
BASE_URL = 'https://portal.imd.ufrn.br'
URL_PORTAL = f'{BASE_URL}/portal/editais'

CAMPOS_EDITAL = {
    'identificacao': 'Edital',
    'titulo': 'Seleção',
    'inscricoes': 'Prazo',
    'categoria': 'Categoria',
}


def _carregar_dados():
    """Carrega o histórico novo ou os textos salvos pelas versões anteriores."""
    if not os.path.exists(HISTORICO_FILE):
        return {}, [], {}, 0

    try:
        with open(HISTORICO_FILE, 'r', encoding='utf-8') as arquivo:
            dados = json.load(arquivo)
    except (OSError, json.JSONDecodeError) as erro:
        raise RuntimeError(f'Erro ao carregar histórico: {erro}') from erro

    if isinstance(dados, list) and all(isinstance(item, str) for item in dados):
        return {}, dados, {}, 0

    if (
        isinstance(dados, dict)
        and dados.get('version') in (2, 3, 4)
        and isinstance(dados.get('paginas', {}), dict)
        and isinstance(dados.get('telegram_offset', 0), int)
        and not isinstance(dados.get('telegram_offset', 0), bool)
        and dados.get('telegram_offset', 0) >= 0
        and isinstance(dados.get('items'), dict)
        and isinstance(dados.get('legacy', []), list)
        and all(
            isinstance(url, str) and isinstance(edital, dict)
            for url, edital in dados['items'].items()
        )
        and all(isinstance(item, str) for item in dados.get('legacy', []))
        and all(
            isinstance(url, str)
            and isinstance(publicacoes, list)
            and all(
                isinstance(publicacao, dict)
                and all(
                    isinstance(publicacao.get(campo), str)
                    for campo in ('data', 'nome', 'link')
                )
                for publicacao in publicacoes
            )
            for url, publicacoes in dados.get('paginas', {}).items()
        )
    ):
        return (
            dados['items'],
            dados.get('legacy', []),
            dados.get('paginas', {}),
            dados.get('telegram_offset', 0),
        )

    raise ValueError('Formato inválido no arquivo de histórico de editais.')


def carregar_historico():
    historico, historico_legado, _, _ = _carregar_dados()
    return historico, historico_legado


def salvar_historico(historico, historico_legado, paginas, telegram_offset):
    """Salva os dados usados para detectar novas publicações e alterações."""
    with open(HISTORICO_FILE, 'w', encoding='utf-8') as arquivo:
        json.dump(
            {
                'version': 4,
                'items': historico,
                'legacy': historico_legado,
                'paginas': paginas,
                'telegram_offset': telegram_offset,
            },
            arquivo,
            ensure_ascii=False,
            indent=2,
        )


def carregar_editais_seguidos():
    """Carrega os IDs dos editais para os quais enviar atualizações."""
    try:
        with open(EDITAIS_SEGUIDOS_FILE, 'r', encoding='utf-8') as arquivo:
            ids = json.load(arquivo)
    except FileNotFoundError:
        return set()
    except (OSError, json.JSONDecodeError) as erro:
        raise RuntimeError(f'Erro ao carregar a lista de editais seguidos: {erro}') from erro

    if not isinstance(ids, list) or not all(
        isinstance(identificador, str) and identificador.isdigit()
        for identificador in ids
    ):
        raise ValueError(
            'Formato inválido em editais_seguidos.json: '
            'use uma lista de IDs numéricos como strings.'
        )

    return set(ids)


def salvar_editais_seguidos(ids):
    with open(EDITAIS_SEGUIDOS_FILE, 'w', encoding='utf-8') as arquivo:
        json.dump(sorted(ids), arquivo, ensure_ascii=False, indent=2)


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


def extrair_urls_editais_em_andamento(html):
    """Retorna os links que o portal apresenta na seção Em andamento."""
    soup = BeautifulSoup(html, 'html.parser')
    urls = set()

    for link in soup.select('a[href*="/portal/visualizar/"]'):
        card = link.find_parent(class_='box-card')
        if card and 'border-color-andamento' in card.get('class', []):
            urls.add(urljoin(BASE_URL, link['href']))

    return urls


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


def enviar_telegram(mensagem, reply_markup=None):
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
    if reply_markup is not None:
        payload['reply_markup'] = json.dumps(reply_markup, ensure_ascii=False)

    try:
        resposta = requests.post(url, data=payload, timeout=10)
    except requests.RequestException as erro:
        print(f'Falha na conexão com o Telegram ({type(erro).__name__}).')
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


def teclado_edital(url, ids_seguidos):
    identificador = urlsplit(url).path.rstrip('/').rsplit('/', 1)[-1]
    if not identificador.isdigit():
        return None

    if identificador in ids_seguidos:
        acao = {
            'text': f'🔕 Parar {identificador}',
            'callback_data': f'u:{identificador}',
        }
    else:
        acao = {
            'text': f'✅ Acompanhar {identificador}',
            'callback_data': f's:{identificador}',
        }

    return {
        'inline_keyboard': [[acao]],
    }


def _responder_callback_query(callback_id, texto):
    token = os.environ.get('TELEGRAM_TOKEN')
    if not token:
        return False

    try:
        resposta = requests.post(
            f'https://api.telegram.org/bot{token}/answerCallbackQuery',
            data={'callback_query_id': callback_id, 'text': texto},
            timeout=10,
        )
    except requests.RequestException as erro:
        print(
            'Falha ao confirmar o botão do Telegram '
            f'({type(erro).__name__}).'
        )
        return False

    try:
        resultado = resposta.json()
    except ValueError:
        resultado = {}

    if (
        not isinstance(resultado, dict)
        or not resposta.ok
        or not resultado.get('ok')
    ):
        print('O Telegram não confirmou o botão; a escolha será processada mesmo assim.')
        return False

    return True


def _formatar_menu_editais(editais, paginas, ids_seguidos):
    mensagens = []
    for url, edital in editais.items():
        identificador = urlsplit(url).path.rstrip('/').rsplit('/', 1)[-1]
        if not identificador.isdigit():
            continue

        nome = edital.get('identificacao') or edital.get('titulo') or identificador
        linhas = [f'{nome} (ID {identificador})']
        publicacoes = paginas.get(url, [])
        if publicacoes:
            linhas.extend(f'📄 {publicacao["nome"]}' for publicacao in publicacoes)
        else:
            linhas.append('Ainda sem publicações registradas.')

        teclado = teclado_edital(url, ids_seguidos)
        if teclado is not None:
            mensagens.append(('\n'.join(linhas), teclado))

    return mensagens


def processar_atualizacoes_telegram(
    telegram_offset,
    ids_seguidos,
    editais_em_andamento,
    editais_conhecidos,
    paginas,
):
    """Processa comandos e cliques recebidos desde a última execução."""
    token = os.environ.get('TELEGRAM_TOKEN')
    chat_id = os.environ.get('TELEGRAM_CHAT_ID')
    if not token or not chat_id:
        print('Aviso: interação do Telegram ignorada; faltam as credenciais.')
        return telegram_offset, False, True

    try:
        resposta = requests.get(
            f'https://api.telegram.org/bot{token}/getUpdates',
            params={
                'offset': telegram_offset,
                'timeout': 0,
                'allowed_updates': json.dumps(['message', 'callback_query']),
            },
            timeout=10,
        )
    except requests.RequestException as erro:
        print(
            'Falha ao buscar interações do Telegram '
            f'({type(erro).__name__}).'
        )
        return telegram_offset, False, False

    try:
        resultado = resposta.json()
    except ValueError:
        print('Erro: resposta inválida ao buscar interações do Telegram.')
        return telegram_offset, False, False

    if not isinstance(resultado, dict) or not resposta.ok or not resultado.get('ok'):
        descricao = (
            resultado.get('description', 'resposta inválida')
            if isinstance(resultado, dict)
            else 'resposta inválida'
        )
        print(f'Erro ao buscar interações do Telegram: {descricao}')
        return telegram_offset, False, False

    atualizacoes = resultado.get('result')
    if not isinstance(atualizacoes, list):
        print('Erro: lista de interações inválida na resposta do Telegram.')
        return telegram_offset, False, False

    atualizacao_seguinte = telegram_offset
    lista_alterada = False
    interacoes_ok = True

    for atualizacao in atualizacoes:
        if not isinstance(atualizacao, dict):
            continue

        identificador_atualizacao = atualizacao.get('update_id')
        if isinstance(identificador_atualizacao, int):
            atualizacao_seguinte = max(
                atualizacao_seguinte,
                identificador_atualizacao + 1,
            )

        mensagem = atualizacao.get('message') or {}
        if not isinstance(mensagem, dict):
            mensagem = {}
        chat = mensagem.get('chat') or {}
        if not isinstance(chat, dict):
            chat = {}
        texto_mensagem = mensagem.get('text')
        comando = (
            re.fullmatch(r'/(\w+)(?:@\w+)?', texto_mensagem.strip())
            if isinstance(texto_mensagem, str)
            else None
        )
        if str(chat.get('id', '')) == str(chat_id) and comando:
            nome_comando = comando.group(1).casefold()
            if nome_comando == 'editais':
                menu = editais_em_andamento
                vazio = 'No momento, não há editais em andamento.'
            elif nome_comando == 'seguidos':
                menu = {
                    url: edital
                    for url, edital in editais_conhecidos.items()
                    if urlsplit(url).path.rstrip('/').rsplit('/', 1)[-1]
                    in ids_seguidos
                }
                ids_encontrados = {
                    urlsplit(url).path.rstrip('/').rsplit('/', 1)[-1]
                    for url in menu
                }
                for identificador in ids_seguidos - ids_encontrados:
                    url = f'{BASE_URL}/portal/visualizar/{identificador}'
                    menu[url] = {'identificacao': f'Edital {identificador}'}
                vazio = 'Você ainda não acompanha nenhum edital.'
            else:
                menu = None
                vazio = ''

            if menu is not None:
                mensagens = _formatar_menu_editais(menu, paginas, ids_seguidos)
                if not mensagens:
                    if not enviar_telegram(vazio):
                        interacoes_ok = False
                else:
                    for texto, teclado in mensagens:
                        if not enviar_telegram(texto, reply_markup=teclado):
                            interacoes_ok = False

        callback = atualizacao.get('callback_query') or {}
        if not isinstance(callback, dict) or not callback:
            continue

        callback_message = callback.get('message') or {}
        if not isinstance(callback_message, dict):
            callback_message = {}
        callback_chat = callback_message.get('chat') or {}
        if not isinstance(callback_chat, dict):
            callback_chat = {}
        if str(callback_chat.get('id', '')) != str(chat_id):
            callback_id = callback.get('id')
            if isinstance(callback_id, str):
                _responder_callback_query(callback_id, 'Esse botão não pertence a este chat.')
            continue

        callback_data = callback.get('data')
        correspondencia = (
            re.fullmatch(r'([su]):(\d+)', callback_data)
            if isinstance(callback_data, str)
            else None
        )
        if not correspondencia:
            callback_id = callback.get('id')
            if isinstance(callback_id, str):
                _responder_callback_query(callback_id, 'Opção inválida.')
            continue

        acao, identificador = correspondencia.groups()
        if acao == 's':
            alterou = identificador not in ids_seguidos
            if alterou:
                ids_seguidos.add(identificador)
                confirmacao = (
                    f'Pronto! Você receberá publicações do edital {identificador}.'
                )
            else:
                confirmacao = f'Você já acompanha o edital {identificador}.'
        else:
            alterou = identificador in ids_seguidos
            if alterou:
                ids_seguidos.remove(identificador)
                confirmacao = (
                    f'Você não receberá mais publicações do edital {identificador}.'
                )
            else:
                confirmacao = f'O edital {identificador} já não está acompanhado.'

        lista_alterada = alterou or lista_alterada
        callback_id = callback.get('id')
        if isinstance(callback_id, str):
            _responder_callback_query(callback_id, confirmacao)
        if alterou and not enviar_telegram(confirmacao):
            interacoes_ok = False

    return atualizacao_seguinte, lista_alterada, interacoes_ok


def baixar(url, tentativas=3, timeout=15, intervalo=5):
    """Baixa uma página, repetindo tentativas em falhas de rede."""
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
    }

    for tentativa in range(1, tentativas + 1):
        try:
            resposta = requests.get(url, headers=headers, timeout=timeout)
            resposta.raise_for_status()
            return resposta.text
        except requests.RequestException as erro:
            print(f'Tentativa {tentativa}/{tentativas} falhou em {url}: {erro}')
            if tentativa < tentativas:
                time.sleep(intervalo * tentativa)

    return None


def extrair_publicacoes(html, url):
    """Extrai documentos publicados na tabela da página de um edital."""
    publicacoes = []

    for linha in BeautifulSoup(html, 'html.parser').select('tr'):
        colunas = linha.find_all(['td', 'th'], recursive=False)
        if len(colunas) < 2:
            continue

        data = re.search(r'\d{2}/\d{2}/\d{4}', colunas[0].get_text(' ', strip=True))
        nome = ' '.join(colunas[1].get_text(' ', strip=True).split())
        if not data or not nome:
            continue

        link = linha.select_one('a[href]')
        publicacoes.append({
            'data': data.group(),
            'nome': nome,
            'link': urljoin(url, link['href']) if link else '',
        })

    return publicacoes


def verificar_publicacoes(urls, editais, paginas, editais_seguidos):
    """Avisa sobre documentos novos nas páginas dos editais."""
    lidas = enviadas = falhas_envio = falhas_leitura = 0

    for url in urls:
        html = baixar(url, tentativas=2, timeout=8, intervalo=2)
        if html is None:
            falhas_leitura += 1
            continue

        lidas += 1
        atuais = extrair_publicacoes(html, url)
        # A primeira leitura registra o estado atual sem reenviar publicações antigas.
        if url not in paginas:
            paginas[url] = atuais
            continue

        if not atuais:
            print(f'Aviso: nenhuma publicação reconhecida em {url}')
            continue

        identificador = urlsplit(url).path.rstrip('/').rsplit('/', 1)[-1]
        selecionado = identificador in editais_seguidos

        for publicacao in atuais:
            if publicacao in paginas[url]:
                continue

            if not selecionado:
                paginas[url].append(publicacao)
                continue

            edital = editais.get(url, {})
            linhas = [
                '📄 Nova publicação no edital',
                edital.get('identificacao') or edital.get('titulo', ''),
                f"{publicacao['nome']} ({publicacao['data']})",
                '',
                f'🔗 {url}',
            ]
            if publicacao['link']:
                linhas.append(f"⬇️ {publicacao['link']}")

            if enviar_telegram(
                '\n'.join(linhas),
                reply_markup=teclado_edital(url, editais_seguidos),
            ):
                paginas[url].append(publicacao)
                enviadas += 1
            else:
                falhas_envio += 1

    return lidas, enviadas, falhas_envio, falhas_leitura


def monitorar():
    historico, historico_legado, paginas, telegram_offset = _carregar_dados()
    editais_seguidos = carregar_editais_seguidos()
    html = baixar(URL_PORTAL)
    if html is None:
        print('Erro ao acessar o portal do IMD após as tentativas.')
        return False

    editais = extrair_editais(html)
    if not editais:
        print('Erro: nenhum edital encontrado; histórico preservado.')
        return False

    urls_em_andamento = extrair_urls_editais_em_andamento(html)
    editais_em_andamento = {
        url: edital for url, edital in editais.items() if url in urls_em_andamento
    }
    editais_conhecidos = {**historico, **editais}

    offset_anterior = telegram_offset
    telegram_offset, lista_seguidos_alterada, interacoes_ok = (
        processar_atualizacoes_telegram(
            telegram_offset,
            editais_seguidos,
            editais_em_andamento,
            editais_conhecidos,
            paginas,
        )
    )
    if lista_seguidos_alterada:
        salvar_editais_seguidos(editais_seguidos)

    novos = 0
    atualizados = 0
    falhas_envio = 0
    historico_alterado = False

    for url, edital in editais_em_andamento.items():
        anterior = historico.get(url)

        if anterior is None and _consta_no_historico_legado(edital, historico_legado):
            historico[url] = edital
            historico_alterado = True
            continue

        if anterior == edital:
            continue

        mensagem = formatar_mensagem(url, edital, anterior)
        if not enviar_telegram(
            mensagem,
            reply_markup=teclado_edital(url, editais_seguidos),
        ):
            falhas_envio += 1
            continue

        historico[url] = edital
        historico_alterado = True
        if anterior is None:
            novos += 1
        else:
            atualizados += 1

    urls = list(dict.fromkeys([*editais, *paginas]))
    paginas_antes = json.dumps(paginas, sort_keys=True)
    lidas, publicacoes, falhas_publicacoes, falhas_leitura = verificar_publicacoes(
        urls, {**historico, **editais}, paginas, editais_seguidos
    )
    print(
        f'Páginas lidas: {lidas}/{len(urls)}; '
        f'falhas de leitura: {falhas_leitura}; '
        f'publicações notificadas: {publicacoes}.'
    )

    if (
        historico_alterado
        or json.dumps(paginas, sort_keys=True) != paginas_antes
        or telegram_offset != offset_anterior
    ):
        salvar_historico(
            historico,
            historico_legado,
            paginas,
            telegram_offset,
        )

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

    if falhas_publicacoes:
        print(f'Erro: {falhas_publicacoes} publicação(ões) não enviada(s) ao Telegram.')
        return False

    if falhas_leitura:
        print(f'Erro: {falhas_leitura} página(s) de edital não puderam ser lidas.')
        return False

    if not interacoes_ok:
        print('Erro ao processar interações do Telegram.')
        return False

    if not lidas:
        print('Erro: não foi possível ler a página de nenhum edital.')
        return False

    return True


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--testar':
        html = baixar(sys.argv[2])
        publicacoes = extrair_publicacoes(html or '', sys.argv[2])
        for publicacao in publicacoes:
            print(publicacao['data'], '|', publicacao['nome'], '|', publicacao['link'])
        print(f'{len(publicacoes)} publicação(ões) encontrada(s).')
        sys.exit(0 if publicacoes else 1)
    sys.exit(0 if monitorar() else 1)
