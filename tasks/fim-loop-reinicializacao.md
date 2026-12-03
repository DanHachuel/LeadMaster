# Plano — Fim do loop de reinicialização + kill switch antes do start — 0.1.57

## Sintoma relatado
"O Python tentou subir 3 vezes (PIDs 26896, 34552, 25516), falhou todas e matou
o terminal."

## Causa raiz encontrada (investigação do `cmdStart`)

1. **NÃO existe loop de retry do Python.** O `cmdStart` spawna 1 processo; os
   3 PIDs vêm de starts sucessivos. O que existe de errado é o
   **`child.on('exit')`** (linha ~1135) que chama `process.exit()` em dois
   ramos — inclusive pós-sucesso. Foi ele que matou o terminal.
2. **O kill switch só mata zumbi confirmado pelo `/api/health`.** Um zumbi
   *morto ou travado* (porta ocupada, health não responde) passa batido →
   `resolverPortaUI` avança para 5056 → o uvicorn novo sobe, mas a raiz do
   sintoma (porta 5055 ocupada por processo não reconhecido) continua. Pior: se
   o zumbi renasce/muda de estado entre a escolha da porta e o `spawn`, o
   uvicorn falha no **bind** ("address already in use") → morre na hora →
   `child.on('exit')` → terminal morto. **É a cadeia completa do sintoma.**
3. **Comentários contraditórios** no bloco do spawn: um diz "arquitetura
   descartável... `child.unref()`", o outro diz "NUNCA usar unref no child".
   O código real não tem unref. A confusão precisa acabar.

## Tarefas

- [x] 1. Kill switch reforçado: confirma LeadMaster por health **OU** cmdline
      do processo (uvicorn main:app + caminho do LeadMaster) **OU** lock file —
      zumbi morto/travado passa a ser detectado e morto
- [x] 2. Verificação de porta IMEDIATAMENTE antes do `spawn` (mata a race entre
      `resolverPortaUI` e o bind) — zumbi confirmado é limpo na hora
- [x] 3. Spawn: `detached: true` + `child.unref()`; comentários contraditórios
      substituídos por um único bloco que descreve o modelo real
- [x] 4. **Remover o `child.on('exit')` que chama `process.exit()`** — flag
      `servidorMorreu` + `waitForHealth` aborta em ~500 ms (diagnóstico
      imediato sem matar o Node); nunca fingir sucesso continua via health
- [x] 5. Pós-sucesso: sessão NÃO é encerrada (terminal vivo independente do
      Python); âncora `setInterval` 24h mantida; Ctrl+C/SIGTERM/SIGBREAK matam a
      árvore com `taskkill /T /F` e removem o lock
- [x] 6. Gate `test_launcher_protections.py` reescrito para o modelo novo
      (exige unref + âncora; PROÍBE exit atrelado ao child)
- [x] 7. `AGENTS.md` + skill `windows-runtime-guard` + `README.md` (regra do
      start.bat vs npx "gritada")
- [x] 8. QA: pytest completo, `node --check`, build
- [x] 9. `CHANGELOG.md` + bump duplo (0.1.56 → 0.1.57)
- [x] 10. Commit + push + publicar (workflow next → tag v0.1.57)

## Decisão de segurança (a relatar ao usuário)
O pedido "mate o processo que está na porta" foi implementado de forma
**confirmada**: health LeadMaster, cmdline do processo ou lock file. Processos
de OUTROS projetos nunca são mortos (higiene do AGENTS.md) — nesse caso o
launcher avisa de forma visível e usa a próxima porta livre.

## Revisão

- **Não existia loop de retry do Python** — o `cmdStart` sempre spawnou 1
  processo. Os múltiplos PIDs vinham de starts sucessivos; o que matava o
  terminal era o `child.on('exit')` → `process.exit()`.
- **Bug latente eliminado:** `pararTudo(1)` não existia desde a 0.1.51 —
  a falha de health gerava `ReferenceError` em vez da mensagem acionável.
- Kill switch agora com confirmação tripla (health, cmdline, lock) + limpeza
  da porta imediatamente antes do spawn.
- Gate `test_launcher_protections.py` reescrito: 16 testes, exige `unref()` e
  âncora, proíbe exit atrelado ao child. Suíte: **193 passed**.
- Decisão de segurança: processos de outros projetos nunca são mortos — nesse
  caso o launcher avisa e avança de porta.