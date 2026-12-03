# Plano — Instalador Inteligente (idempotente) + fim do download via UI — 0.1.54

## Contexto
Duas exigências do usuário:
1. **Nada de botão na UI** — quem rodou o `install` tem tudo pronto; a tela de
   Ferramentas não pode oferecer "Baixar Ferramentas Agora".
2. **Install idempotente** — não pode baixar 71MB de novo se a dependência já
   existe e está atualizada.

**Causa raiz encontrada:** `copiarParaRuntime()` em `scripts/cli.mjs` fazia
`rmSync(runtime, { recursive: true })` — apagava **`.runtime/bin` inteiro**
(contendo o binário de ~71MB já baixado) antes de instalar os scrapers. Ou
seja: todo install rebaixava tudo, mesmo com o binário perfeito no disco.

## Tarefas

- [x] 1. `copiarParaRuntime` passa a limpar apenas `backend/`, `frontend/` e
      `cli.mjs`, preservando `.runtime/bin` (correção da causa raiz)
- [x] 2. Instalador inteligente 100% Node: `manifest.json` em `.runtime/bin/`,
      consulta à API do GitHub (`releases/latest`, com `User-Agent` exigido
      pela API), pulo do download quando binário existe E versão bate
      ("✓ Google Maps Scraper já está atualizado (vX.Y.Z). Pulando download."),
      download só quando necessário, com progresso e validação de tamanho
- [x] 3. Falha no download necessário aborta com código 1 e a mensagem
      "❌ Falha ao baixar dependência. Rode o install novamente." (sem rede +
      binário válido = segue, não aborta; detecção de download corrompido)
- [x] 4. Frontend — botão removido (`Ferramentas.tsx`) e método
      `instalarScrapers` (`api.ts`); aviso vermelho acionável quando o binário
      não existe. Polling de 15s mantido. (feito na 0.1.53)
- [x] 5. Backend — rota `POST /api/tools/install-scrapers` removida;
      mantida apenas `GET /api/tools/scrapers-status` (feito na 0.1.53)
- [x] 6. Testes — `test_instalador_idempotente.py` com 8 casos (idempotência,
      versão defasada, corrompido, sem rede, release sem asset); suíte 192 passed
- [x] 7. `AGENTS.md` + skill `windows-runtime-guard` — regra do instalador
      idempotente + correção da §0 defasada da skill (launcher vivo)
- [x] 8. Mensagens acionáveis de `extractors.py` / `instagram_runner.py` sem
      menção ao botão removido
- [x] 9. QA: pytest completo (192 passed) + build frontend + `node --check`
- [ ] 10. Commit dos testes + push + publicar 0.1.54

## Revisão

- Causa raiz corrigida: `rmSync(runtime)` → limpeza seletiva preservando `bin/`
- Bug de validação ao vivo corrigido: API do GitHub exige `User-Agent`
  (sem ele responde 403 e TODO install novo abortaria)
- `tools status|install`: diagnóstico/repoto sem reinstalar o app — também é a
  superfície de teste da idempotência (sem kill switch/build/pip)
- Sessão paralela publicou 0.1.53 durante a sessão; trabalho dela preservado e
  complementado (a 0.1.53 fez a parte "obrigatório/aborta"; a 0.1.54 fez a
  idempotência por versão com `manifest.json`)