# Calcio Hub

Portal pessoal sobre futebol europeu, com a Serie A em primeiro lugar: tabela, jogos com horário de Brasília e da Itália, análise tática dos 20 clubes, desfalques, Coppa Italia, seleção, Champions, Europa League, Conference, outras ligas e vídeos.

## Como fica no ar

1. Em **Settings → Pages**, escolha **Deploy from a branch**, branch `main`, pasta `/ (root)` e salve.
2. Em poucos minutos o site aparece em `https://nacaosixers.github.io/calcio-hub/`.
3. Em **Actions**, abra **Atualizar dados** e clique em **Run workflow** para a primeira rodada do robô.

## O que se atualiza sozinho

| Camada | Arquivo | Quem atualiza | Frequência |
| --- | --- | --- | --- |
| Placares, tabela, artilharia, calendário, outras ligas e manchetes | `data/live.json` | Robô do GitHub Actions (`scripts/update.py`) | A cada 15 minutos |
| Análises táticas, desfalques, notícias resumidas e textos | `data/editorial.json` | Rotina diária do Claude | Uma vez por dia |

Com a página aberta, ela confere os dois arquivos a cada 5 minutos e quando você volta para a aba.

O robô só grava quando algo muda (ou a cada 6 horas, como sinal de vida). Se uma fonte falhar, a seção anterior é mantida. O diagnóstico da última rodada fica em `data/debug.json`.

## Fontes do robô

- Endpoints públicos da ESPN para placares e tabelas (Serie A, Coppa Italia, Champions, Europa League, Conference, Premier League, La Liga, Bundesliga e Ligue 1).
- Feeds RSS de Football Italia, Gazzetta, ESPN, BBC Sport e ge: apenas título, link e horário.

## Arquivos

- `index.html`: o site inteiro (Tailwind e Lucide via CDN), com uma cópia de segurança dos dados embutida.
- `scripts/update.py`: robô de dados, só biblioteca padrão do Python.
- `scripts/embed.py`: copia os JSON para dentro do `index.html`.
- `.github/workflows/update.yml`: agenda do robô.

Escudos e camisas são ilustrações originais feitas com as cores de cada clube; não são logotipos oficiais nem fotos de jogadores.
