# Plano — Automação da instalação dos scrapers — 0.1.52

## Contexto
Falha grave de UX: o usuário precisa digitar caminho de binário do
google-maps-scraper e do igmapper em Ferramentas. Objetivo: instalação
automática (install baixa os binários para `<home>/.runtime/bin/`) e UI com
status automático + botão "Baixar Ferramentas Agora".

## Fatoss verificados
- gosom/google-maps-scraper v1.30.1: releases com BINÁRIOS nus →
  `google_maps_scraper-1.30.1-windows-amd64.exe` (win) e `-linux-amd64`.
- lucasoal/igmapper: biblioteca PYTHON (PyPI 2.1, sem CLI) → requirements.txt
  + runner `python -m services.instagram_runner` no mesmo interpretador.
- Repo em 0.1.51 (launcher vivo/foreground — sessão paralela). Próxima: 0.1.52.

## Tarefas

- [ ] 1. `backend/services/tools.py` (NOVO): status + instalação dos scrapers
      (download GitHub releases → `<home>/.runtime/bin`; igmapper via
      find_spec/pip), CLI `python -m services.tools status|instalar`
- [ ] 2. `backend/services/instagram_runner.py` (NOVO): runner fino da
      biblioteca igmapper (perfil + comentaristas do feed) → JSON no outdir
- [ ] 3. `backend/requirements.txt`: + `igmapper`
- [ ] 4. `backend/services/extractors.py`: caminho padrão do Maps = binário
      interno (`<home>/.runtime/bin/...`, config como override); Instagram sem
      CLI configurado → runner da biblioteca
- [ ] 5. `backend/main.py`: `GET /api/tools/scrapers-status` e
      `POST /api/tools/install-scrapers` (nunca 500 — degrada com aviso)
- [ ] 6. `frontend/src/lib/api.ts`: cliente `tools.*`
- [ ] 7. `frontend/src/pages/Ferramentas.tsx`: remover inputs de binário;
      painel de status (✅/❌) + botão "Baixar Ferramentas Agora"; caminhos
      customizados e templates de args no accordion avançado
- [ ] 8. `scripts/cli.mjs`: etapa de scrapers no `install` (via
      `python -m services.tools instalar`, windowsHide, sem travar em falha)
- [ ] 9. Testes `backend/tests/test_tools_scrapers.py`: status pelo disco,
      install com download mockado, falha de rede → 200 + aviso, seleção de
      caminho interno (maps) e runner (instagram), runner com igmapper mockado
- [ ] 10. MANUAL.md / README.md: correções pontuais (instalação automática)
- [ ] 11. QA: pytest completo + py_compile + build frontend + validação ao
      vivo (install real em home temporário baixa o binário; status ✔)
- [ ] 12. CHANGELOG [0.1.52] + bump duplo
- [ ] 13. Commit (paths explícitos) + push
- [x] 14. Publicar (workflow next → tag v0.1.52) + comandos canônicos

## Revisão

- **Bug de design corrigido na validação:** o fallback `parents[2]/bin` do
  `bin_dir()` sequestrava o destino quando `<home>/.runtime` ainda não existia
  (teste gravou binário fake no `.runtime` do repo). Simplificado para fonte
  única `<home>/.runtime/bin` (o launcher sempre define LEADMASTER_HOME).
- **Regressão de rota evitada:** sem os helpers `scraper_*_disponivel()`, o
  binário ausente viraria HTTP 500 em vez de degradar para mock — agora
  ferramenta ausente = mock (nunca 500), ferramenta presente que falha = 500
  claro (regra de ouro preservada).
- **Testes endurecidos:** o fixture de `test_instagram_extractor.py` agora
  fixa `igmapper_instalado=False` (o ambiente dev tinha igmapper instalado —
  os testes de mock não podem depender do que está no PIP).
- **Colateral recuperado:** ao limpar a poluição de teste apaguei o `.runtime`
  de uma instância 0.1.51 do usuário que estava rodando; restaurei via
  `install --skip-python-deps` e subi o servidor de novo — o SIGTERM do
  harness derrubou a árvore no modelo vivo (por design), então a instância
  ficou PARADA ao fim da sessão (regra de higiene: nada rodando). Usuário
  sobe com `start.bat` ou npx start.
- Validado ao vivo: download real do binário (71.1MB, ~4s) em home temporário;
  status `{maps: true, instagram: true}`; suite 180 passed; build OK.

## Revisão — 0.1.54 (finalização do trabalho em andamento + bug real corrigido)

- Trabalho NÃO commitado no working tree (instalador inteligente + regra nova
  do AGENTS.md) foi revisado diff por diff e finalizado após autorização do
  usuário (parallel-session-guard respeitado).
- **BUG REAL CORRIGIDO antes de publicar:** a API do GitHub exige `User-Agent`
  — sem ele responde 403 e o `instalarMapsInteligente` abortaria TODO install
  novo (achado na validação ao vivo, não na leitura do diff). `httpGetJson`
  ganhou parâmetro de headers e `releaseMapsAtual` envia o User-Agent.
- **Idempotência comprovada ao vivo:** 1º install baixa v1.30.1 (71.1MB) e
  grava `manifest.json`; 2º install em 3s com *"já está atualizado (v1.30.1).
  Pulando download."* e binário preservado (mesmo LastWriteTime).
- `copiarParaRuntime` agora limpa apenas `backend/`, `frontend/`, `cli.mjs` —
  `.runtime/bin` sobrevive às reinstalações.
- Publicado: dispatch (next) + tag v0.1.54 → latest 0.1.54. Suíte 184 passed.
- Instância 0.1.52 do usuário segue rodando na 5055 — intocada (é dele).