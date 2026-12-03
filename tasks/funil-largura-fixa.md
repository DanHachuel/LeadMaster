# Plano — Funil com formato fixo (independente da quantidade) — 0.1.50

## Contexto
Bug de UI em `frontend/src/pages/Funil.tsx`: a largura das fatias era calculada
a partir da quantidade (`pct = quantidade/base * 100` + `style={{ width }}`).
Com poucos leads (ex.: 21 → 2) a barra encolhia e o texto quebrava.
Regra do usuário: **a quantidade NUNCA afeta o gráfico visual do funil** — ela
é apenas um número informativo dentro da fatia.

## Tarefas

- [x] 1. `Funil.tsx` — remover `base`/`pct`/`style={{ width }}` e aplicar
      larguras fixas por etapa: `w-full max-w-3xl`, `w-[80%] max-w-2xl`,
      `w-[60%] max-w-xl`, `w-[40%] max-w-md`, todas com `mx-auto`
- [x] 2. `Funil.tsx` — texto em linha única (`whitespace-nowrap`),
      `flex items-center justify-center` e altura `h-16`; quantidade só no
      texto (`{nome} • {qtd}`)
- [x] 3. `Funil.tsx` — gargalo mantém laranja/vermelho com as larguras fixas;
      etapas com quantidade 0 continuam visíveis no formato fixo
- [x] 4. QA — build do frontend + pytest dos testes do funil
- [ ] 5. `CHANGELOG.md` + bump duplo (0.1.49 → 0.1.50)
- [ ] 6. Commit (paths explícitos) + push
- [ ] 7. Publicar (workflow next → tag) + comandos com versão canônica

## Revisão

- `git log --oneline -1` → `316d93a fix: funil com largura fixa por etapa -
  quantidade nunca altera o desenho (0.1.50)`
- Build: ts + vite limpos; bundle verificado (`mx-auto h-16`,
  `whitespace-nowrap`, larguras fixas presentes em `dist/`)
- pytest `test_funnel_routes.py`: 4 passed
- Versões bumpadas (raiz + frontend, package.json e locks): 0.1.49 → 0.1.50
- Publicado via workflow: dispatch (next) + tag v0.1.50 (latest).
  Registry final: latest=0.1.50, next=0.1.50
- Colisão evitada: sessão paralela publicou 0.1.49 (extratores) durante a
  sessão — renumerei para 0.1.50 e commitei apenas os meus paths.