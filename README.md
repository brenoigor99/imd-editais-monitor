# 📢 Monitor de Editais - IMD / UFRN

Bot em Python desenvolvido para monitorar automaticamente o portal de editais do Instituto Metrópole Digital (IMD/UFRN) e enviar notificações via Telegram quando um edital novo for publicado ou um card existente for alterado. O GitHub Actions verifica a página a cada 15 minutos; a execução pode sofrer atrasos por limitações do agendamento do GitHub.

## 🚀 Funcionalidades

- **Web Scraping:** Raspa periodicamente o portal de editais utilizando `requests` e `BeautifulSoup`.
- **Persistência de Estado:** Mantém um histórico local (`editais_vistos.json`) para evitar alertas duplicados.
- **Notificação Via Telegram:** Envia alertas curtos por edital; em atualizações, mostra somente os campos que mudaram.
- **Execução Automatizada:** Agendado via **GitHub Actions** para rodar periodicamente sem necessidade de servidor dedicado.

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