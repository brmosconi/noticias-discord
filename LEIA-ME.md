# Notícias do Feeder no Discord

Este robô lê os feeds do seu `feeds.opml` (exportado do Feeder) e posta as notícias novas
em canais do Discord. Ele roda sozinho no GitHub Actions, de graça, sem precisar deixar o PC ligado.

Por padrão, só a pasta **Games** está ativada. As outras pastas (Entretenimento, Maringá e Notícias)
podem ir para outros canais. Veja o passo 5.

---

## 1. Crie o webhook no Discord

1. No canal que vai receber as notícias: **Editar canal → Integrações → Webhooks → Novo webhook**.
2. Dê um nome (por exemplo, "Notícias de Games") e, se quiser, um avatar.
3. Clique em **Copiar URL do webhook**. Guarde essa URL: ela funciona como uma senha do canal.

## 2. Crie o repositório no GitHub

1. Em github.com, clique em **New repository**, dê um nome (ex.: `noticias-discord`) e crie.
   - **Público ou privado?** Público é ilimitado no Actions. Privado tem uma cota de minutos
     grátis por mês, e a cada 30 minutos cabe nela. A cada 15 minutos, não.
     A URL do webhook fica protegida nos *secrets* de qualquer forma.
2. Envie todos os arquivos desta pasta, **incluindo a pasta `.github`**.
   Pelo site: **Add file → Upload files** e arraste o conteúdo da pasta.
   - Atenção: algumas versões do Windows escondem pastas que começam com ponto.
     Se a `.github` não aparecer, ative "Itens ocultos" no Explorador de Arquivos.

## 3. Cadastre a URL do webhook como "secret"

1. No repositório: **Settings → Secrets and variables → Actions → New repository secret**.
2. Nome: `WEBHOOK_GAMES`. Valor: a URL copiada no passo 1.

## 4. Ligue e teste

1. Vá na aba **Actions**. Se o GitHub pedir, clique para ativar os workflows.
2. Abra **Notícias para o Discord → Run workflow**.
3. A **primeira rodada não posta nada**: ela só registra as notícias atuais como "já vistas",
   para não despejar dezenas de matérias antigas no canal. A partir da segunda rodada,
   só entra o que for novo. Se quiser ver funcionando na hora, rode de novo alguns minutos depois.
4. Depois disso, ele roda sozinho a cada 30 minutos. O GitHub às vezes atrasa esses horários
   em alguns minutos, o que é normal.

## 5. Mandar outras pastas para outros canais

1. Crie um webhook no canal desejado (passo 1).
2. Crie o secret com o nome indicado no `config.toml`. Por exemplo, `WEBHOOK_MARINGA`.
3. No `config.toml`, tire o `#` da linha da pasta, por exemplo `"Maringá" = "WEBHOOK_MARINGA"`.

Para mais de um canal na mesma pasta, ou para uma pasta nova no OPML, adicione uma linha
em `[categorias]` e uma linha correspondente no bloco `env:` de `.github/workflows/noticias.yml`.

## 6. Ajustes do dia a dia (tudo no `config.toml`)

| O que você quer | Onde mexer |
|---|---|
| Bloquear notícias com certas palavras no título | `bloquear` (os bloqueios do Feeder, como "ranked", já valem) |
| Tirar um site específico do Discord | `ignorar_feeds` |
| Postar menos de uma vez | `max_por_execucao` |
| Ignorar notícias velhas | `max_idade_horas` |
| Mudar a frequência | linha `cron` em `.github/workflows/noticias.yml` |

**Para adicionar ou remover sites:** exporte o OPML de novo no Feeder, renomeie para `feeds.opml`
e substitua o arquivo no repositório. Feeds novos também passam por uma "primeira leitura silenciosa".

## Observações

- **Reddit:** o Reddit costuma bloquear acessos vindos de servidores como os do GitHub.
  Se os feeds do Reddit aparecerem como "com problema" no log, coloque-os em `ignorar_feeds`.
  O restante continua funcionando normalmente.
- **Ver o que aconteceu:** na aba Actions, clique em uma execução e abra o passo "Buscar feeds e postar".
  O log mostra quantas notícias foram postadas e quais feeds falharam.
- **Testar no seu PC (opcional):** com Python instalado, rode `pip install -r requirements.txt` e depois
  `DRY_RUN=1 python rss_discord.py` (no Windows PowerShell: `$env:DRY_RUN=1; python rss_discord.py`).
  Isso mostra o que seria postado, sem enviar nada.
