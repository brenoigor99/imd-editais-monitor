# 📢 Monitor de Editais - IMD / UFRN

Bot em Python desenvolvido para monitorar automaticamente o portal de editais do Instituto Metrópole Digital (IMD/UFRN) e enviar notificações via Telegram quando um edital novo for publicado ou um card existente for alterado. O GitHub Actions verifica a página a cada 15 minutos; a execução pode sofrer atrasos por limitações do agendamento do GitHub.

## 🚀 Funcionalidades

- **Publicações do edital:** Avisa sobre documentos novos ou alterados na página de cada edital (retificações, homologações e resultados).
- **Web Scraping:** Raspa periodicamente o portal de editais utilizando `requests` e `BeautifulSoup`.
- **Persistência de Estado:** Mantém um histórico local (`editais_vistos.json`) para evitar alertas duplicados.
- **Notificação Via Telegram:** Envia alertas curtos por edital; em atualizações, mostra somente os campos que mudaram.
- **Execução Automatizada:** Agendado via **GitHub Actions** para rodar periodicamente sem necessidade de servidor dedicado.

## 🔔 Escolher editais para acompanhar

No Telegram, envie `/editais` ao bot para ver os editais em andamento e os
documentos já publicados em cada um. Cada edital mostra somente a ação
disponível: **Acompanhar** ou **Parar**. Os avisos de novos editais também
mostram apenas a ação correspondente ao estado atual. Use `/seguidos` para ver
os editais acompanhados e seus documentos, inclusive os que já foram encerrados.
Cliques repetidos na mesma ação não geram confirmações duplicadas.

Quando um edital passar para “Encerrados”, ele sai de `/editais`. Se você o
estiver acompanhando, continuará recebendo publicações posteriores; ele ficará
em `/seguidos`, onde poderá parar de acompanhar.

Como o monitor roda a cada 15 minutos, pode levar até 15 minutos para processar
uma escolha. A lista também pode ser editada diretamente em `editais_seguidos.json`:

```json
[
  "907",
  "910"
]
```

O ID é o número no fim do link do edital, depois de `/portal/visualizar/`.
Avisos sobre editais novos continuam sendo enviados para todos; publicações
posteriores, como homologações e resultados, só são enviadas para os IDs listados.
Com a lista vazia (`[]`), nenhuma publicação posterior é enviada. O monitor
começa a avisar a partir das próximas publicações, sem reenviar documentos antigos.
As escolhas feitas no Telegram são salvas automaticamente pelo GitHub Actions.

## 🛠️ Tecnologias Utilizadas

- **Python 3**
- **BeautifulSoup4** & **Requests** (Scraping HTTP)
- **Telegram Bot API** (Notificações)
- **GitHub Actions** (CI/CD & Cron Job)

## 🔧 Configuração e Execução Local

### 1. Clonar o repositório
```bash
git clone https://github.com/brenoigor99/imd-editais-monitor.git
cd imd-editais-monitor