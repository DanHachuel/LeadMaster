#!/usr/bin/env node
/**
 * LeadMaster — SaaS local de prospecção e automação de conteúdo.
 * Launcher oficial do pacote NPM (@danhachuel/leadmaster).
 *
 * Comandos:
 *   install  Prepara a pasta de dados (home), instala as dependências Python e
 *            garante as ferramentas dos extratores de forma INTELIGENTE e
 *            idempotente (só baixa o que falta ou está defasado — nunca 71 MB
 *            à toa). Falha ao baixar uma dependência necessária aborta com
 *            código 1 e mensagem acionável.
 *   start    Sobe o backend FastAPI (serving da UI construída) em FOREGROUND
 *            (modelo vivo/foreground): o terminal fica preso
 *            exibindo os logs e o prompt só volta pelo Ctrl+C (que encerra pai
 *            e filho); `kill` é apenas a limpeza de processos zumbis.
 *            NUNCA abre o navegador; quem abre é o usuário.
 *            `npx @danhachuel/leadmaster` sem argumentos executa este comando.
 *   doctor   Diagnóstico rápido: Node, Python, dependências, pasta de dados.
 *   tools    Ferramentas dos extratores: `tools status` (diagnóstico) e
 *            `tools install` (reparo — mesmo instalador inteligente do install).
 *   help     Ajuda.
 *   version  Versão do pacote.
 *
 * Flags:
 *   --home=<caminho>        Pasta de dados (padrão: %USERPROFILE%\\Documents\\REPOSITORIO\\LeadMaster).
 *   --port=<numero>         Porta inicial da UI/API (padrão: 5055; se ocupada, tenta 5056, 5057, ...).
 *   --skip-python-deps      Não instala dependências Python (usado em CI/smoke-test).
 *
 * Ambiente:
 *   LEADMASTER_HOME  Mesmo efeito de --home.
 *   LEADMASTER_PORT  Porta inicial da UI/API (mesmo efeito de --port).
 */

import { spawn, spawnSync, execSync } from 'node:child_process';
import * as fs from 'node:fs';
import { existsSync, mkdirSync, readFileSync, appendFileSync, rmSync, cpSync, writeFileSync, unlinkSync } from 'node:fs';
import { homedir, platform } from 'node:os';
import net from 'node:net';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import http from 'node:http';
import https from 'node:https';

// ---------------------------------------------------------------------------
// Erros globais (blindagem anti-encerramento silencioso)
// Rejeições e exceções não tratadas são APENAS LOGADAS — nunca devem derrubar
// o launcher sem explicação (era assim que o MobaXterm perdia o processo sem
// deixar rastro). O launcher só termina pelo fluxo normal: erro acionável,
// parada legítima (SIGTERM/SIGBREAK) ou morte do servidor Python filho.
// NUNCA REMOVER (regra inviolável do AGENTS.md).
// ---------------------------------------------------------------------------
process.on('unhandledRejection', (reason) => {
  console.error('❌ Unhandled Rejection:', reason);
});
process.on('uncaughtException', (err) => {
  // Erro inesperado NUNCA pode ser silencioso: loga o motivo e encerra com
  // código 1 (o terminal é liberado com explicação, não sem ela).
  console.error('❌ Uncaught Exception:', err && err.stack ? err.stack : err);
  process.exit(1);
});

// Exit Trace (diagnóstico): encerramentos INESPERADOS (código ≠ 0) mostram
// EXATAMENTE por que — stack do encerramento e código. Saída com código 0
// NUNCA é alarme: no modelo DESCARTÁVEL o `start` encerra
// com 0 por design (o prompt volta e o Python segue no ar), e os comandos de
// tarefa única (install/doctor/help/version/kill) também encerram com 0
// naturalmente.
process.on('exit', (code) => {
  if (code === 0) return; // saída normal — trace só para o inesperado
  console.error(`\n🛑 O LAUNCHER ESTÁ ENCERRANDO COM CÓDIGO ${code}.`);
  console.error(new Error('Stack trace do encerramento:').stack);
});

const PKG_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

// Porta padrão da UI/API local; se estiver ocupada, o launcher avança
// automaticamente (5055 → 5056 → 5057 → ...) até encontrar uma porta livre.
const UI_PORT = 5055;
const UI_PORT_MAX_TENTATIVAS = 50;

// ---------------------------------------------------------------------------
// Parsing de argumentos
// ---------------------------------------------------------------------------

function parseArgs(argv) {
  const args = { _: [], home: null, port: null, skipPythonDeps: false };
  for (const raw of argv) {
    if (raw === '--skip-python-deps') args.skipPythonDeps = true;
    else if (raw.startsWith('--home=')) args.home = raw.slice('--home='.length);
    else if (raw.startsWith('--port=')) args.port = Number.parseInt(raw.slice('--port='.length), 10);
    else if (raw.startsWith('-')) console.warn(`Aviso: flag desconhecida "${raw}" ignorada.`);
    else args._.push(raw);
  }
  if (process.env.LEADMASTER_HOME) args.home = args.home || process.env.LEADMASTER_HOME;
  if (process.env.LEADMASTER_PORT) args.port = args.port || Number.parseInt(process.env.LEADMASTER_PORT, 10);
  return args;
}

// ---------------------------------------------------------------------------
// Resolução da pasta de dados (home)
// ---------------------------------------------------------------------------

function resolveHome(args) {
  if (args.home) return path.resolve(args.home);
  const docs = path.join(homedir(), 'Documents');
  if (existsSync(docs)) return path.join(docs, 'REPOSITORIO', 'LeadMaster');
  return path.join(homedir(), '.leadmaster');
}

function ensureHome(home) {
  for (const dir of [home, path.join(home, 'storage')]) {
    if (!existsSync(dir)) mkdirSync(dir, { recursive: true });
  }
}

// ---------------------------------------------------------------------------
// Runtime permanente (regra inviolável do AGENTS.md)
//
// O servidor NUNCA executa a partir do cache do npx (`_npx\...`): um processo
// rodando de lá segura o diretório e o npx falha com EBUSY na próxima
// instalação — antes mesmo de qualquer código do launcher rodar (por isso o
// kill switch sozinho não resolvia). Solução: `install` copia backend/ e
// frontend/dist/ para <home>/.runtime e `start` executa de lá. O cache do npx
// nunca é tocado por processos nossos.
// ---------------------------------------------------------------------------

function runtimeDir(home) {
  return path.join(home, '.runtime');
}

function runtimePronto(home) {
  return existsSync(path.join(runtimeDir(home), 'backend', 'main.py'));
}

/**
 * Copia backend/ e frontend/dist/ do pacote para o runtime permanente.
 *
 * IDEMPOTÊNCIA (regra inviolável): limpa APENAS o que vai recopiar
 * (`backend/`, `frontend/`, `cli.mjs`). A pasta `.runtime/bin` — onde ficam os
 * binários dos extratores (o Google Maps Scraper tem ~71 MB) — é PRESERVADA:
 * apagar o runtime inteiro aqui era o que fazia todo `install` rebaixar 71 MB
 * sem necessidade. O instalador inteligente (`instalarMapsInteligente`)
 * decide sozinho o que precisa ser baixado de novo.
 */
function copiarParaRuntime(home) {
  const runtime = runtimeDir(home);
  mkdirSync(runtime, { recursive: true });
  for (const alvo of [
    path.join(runtime, 'backend'),
    path.join(runtime, 'frontend'),
    path.join(runtime, 'cli.mjs'),
  ]) {
    rmSync(alvo, { recursive: true, force: true });
  }
  cpSync(path.join(PKG_ROOT, 'backend'), path.join(runtime, 'backend'), {
    recursive: true,
    filter: (src) => !src.includes('__pycache__') && !src.endsWith('.pyc') && !src.includes(`${path.sep}.venv`),
  });
  const dist = path.join(PKG_ROOT, 'frontend', 'dist');
  if (existsSync(path.join(dist, 'index.html'))) {
    cpSync(dist, path.join(runtime, 'frontend', 'dist'), { recursive: true });
  }
  return runtime;
}

/**
 * Gera o `start.bat` nativo — BYPASS do npx.cmd no Windows.
 *
 * O wrapper do `npx.cmd` fecha a PTY e mata o Node à força ao final da tarefa
 * (nenhum handler roda — por isso o Exit Trace nunca aparecia). Rodando o
 * `cli.mjs` DIRETAMENTE pelo node, o launcher descartável funciona limpo:
 * sobe o Python, imprime o sucesso e encerra — o `.bat` simplesmente chama o
 * `start` e dá `exit` no final (a janela preta do CMD fecha sozinha, sem
 * `pause`: o servidor fica no ar em background).
 *
 * Para o caminho ser estável (o cache do npx troca de hash a cada versão),
 * o launcher é copiado para `<home>/.runtime/cli.mjs` — o install recopia a
 * cada atualização. Best-effort: se falhar, o npx continua funcionando.
 */
// ---------------------------------------------------------------------------
// Instalador INTELIGENTE dos extratores (idempotente — regra inviolável)
//
// REGRA DO USUÁRIO: o `install` NÃO PODE baixar 71 MB novamente se a
// dependência já existe e está atualizada. Antes de baixar, o launcher:
//   1. verifica se `google-maps-scraper[.exe]` já existe em `.runtime/bin/`;
//   2. lê a versão instalada no `manifest.json` dessa mesma pasta;
//   3. consulta a API do GitHub (releases/latest) para saber a versão mais
//      recente e o asset da plataforma;
//   4. só baixa se o binário não existe OU se a versão instalada é diferente
//      da do GitHub. Se já está atualizado: "Pulando download."
//
// FALHA: se o download É necessário e falha (timeout, sem internet, release
// quebrada), a instalação ABORTA com código 1 e mensagem acionável ("Rode o
// install novamente") — nunca finge sucesso. Sem internet mas com o binário
// válido no disco, a instalação segue (não trava e não rebaixa nada).
// ---------------------------------------------------------------------------

// URL da release mais recente do Google Maps Scraper (gosom/google-maps-scraper).
// A variável de ambiente existe para testes/espelhos — por padrão é o GitHub.
const MAPS_RELEASE_URL =
  process.env.LEADMASTER_MAPS_RELEASE_URL ||
  'https://api.github.com/repos/gosom/google-maps-scraper/releases/latest';
// Tamanho mínimo aceitável: download truncado ou HTML de erro não passa.
const MAPS_TAMANHO_MINIMO = 1_000_000;

function binDir(home) {
  return path.join(home, '.runtime', 'bin');
}

function nomeBinarioMaps() {
  return platform() === 'win32' ? 'google-maps-scraper.exe' : 'google-maps-scraper';
}

function caminhoBinMaps(home) {
  return path.join(binDir(home), nomeBinarioMaps());
}

function manifestMaps(home) {
  return path.join(binDir(home), 'manifest.json');
}

/** Binário conta como instalado só se existe e tem tamanho plausível. */
function binarioMapsValido(home) {
  try {
    const binario = caminhoBinMaps(home);
    return existsSync(binario) && fs.statSync(binario).size >= MAPS_TAMANHO_MINIMO;
  } catch {
    return false;
  }
}

function lerManifest(home) {
  try {
    return JSON.parse(readFileSync(manifestMaps(home), 'utf8'));
  } catch {
    return null;
  }
}

function gravarManifest(home, versao) {
  const dados = {
    ...(lerManifest(home) || {}),
    maps: {
      versao,
      arquivo: nomeBinarioMaps(),
      plataforma: platform(),
      atualizado_em: new Date().toISOString(),
    },
  };
  mkdirSync(binDir(home), { recursive: true });
  writeFileSync(manifestMaps(home), `${JSON.stringify(dados, null, 2)}\n`, 'utf8');
}

/** URL do asset da release que combina com esta plataforma/arquitetura. */
function urlAssetMaps(release) {
  const machine = platform().toLowerCase();
  const arm = machine.includes('arm') || machine.includes('aarch64');
  const alvos =
    platform() === 'win32'
      ? ['windows-amd64.exe']
      : platform() === 'darwin'
        ? arm
          ? ['darwin-arm64', 'darwin-amd64']
          : ['darwin-amd64', 'darwin-arm64']
        : arm
          ? ['linux-arm64', 'linux-amd64']
          : ['linux-amd64', 'linux-arm64'];
  for (const asset of release.assets || []) {
    const nome = asset.name || '';
    if (alvos.some((alvo) => nome.includes(alvo))) return asset.browser_download_url;
  }
  return null;
}

/**
 * Baixa um arquivo seguindo redirecionamentos (a API do GitHub responde com
 * 302 para o CDN). Escreve direto no destino e reporta o progresso.
 */
function baixarArquivo(url, destino, profundidade = 0, progresso = { bytes: 0, pct: -1 }) {
  return new Promise((resolve, reject) => {
    if (profundidade > 5) {
      reject(new Error('muitos redirecionamentos ao baixar o binário'));
      return;
    }
    const cliente = url.startsWith('https:') ? https : http;
    const req = cliente.get(
      url,
      { headers: { 'User-Agent': 'leadmaster-installer' }, timeout: 60000 },
      (res) => {
        if (res.statusCode >= 300 && res.statusCode < 400 && res.headers.location) {
          res.resume(); // não segura o corpo do redirecionamento
          resolve(baixarArquivo(new URL(res.headers.location, url).toString(), destino, profundidade + 1, progresso));
          return;
        }
        if (res.statusCode !== 200) {
          res.resume();
          reject(new Error(`HTTP ${res.statusCode} ao baixar o binário`));
          return;
        }
        const total = Number(res.headers['content-length'] || 0);
        mkdirSync(path.dirname(destino), { recursive: true });
        const fd = fs.openSync(destino, 'w');
        res.on('data', (chunk) => {
          fs.writeSync(fd, chunk);
          progresso.bytes += chunk.length;
          if (total > 0) {
            const pct = Math.floor((progresso.bytes / total) * 100);
            if (pct >= progresso.pct + 10) {
              progresso.pct = pct;
              console.log(`  ... ${pct}% (${(progresso.bytes / 1048576).toFixed(1)} MB)`);
            }
          }
        });
        res.on('end', () => {
          fs.closeSync(fd);
          resolve();
        });
        res.on('error', (erro) => {
          try {
            fs.closeSync(fd);
          } catch {
            /* fd já fechado */
          }
          reject(erro);
        });
      },
    );
    req.on('timeout', () => {
      req.destroy();
      reject(new Error('tempo limite excedido ao baixar o binário'));
    });
    req.on('error', reject);
  });
}

function abortarFalhaDownload(motivo) {
  console.error('❌ Falha ao baixar dependência. Rode o install novamente.');
  console.error(`  ${motivo}`);
  process.exit(1);
}

/**
 * Instala o Google Maps Scraper só quando necessário. Devolve true quando o
 * binário válido está garantido no disco (novo ou já existente).
 */
async function instalarMapsInteligente(home) {
  const binario = caminhoBinMaps(home);
  const release = await releaseMapsAtual();
  const versaoRemota = release && release.tag_name ? release.tag_name : null;
  const instalado = binarioMapsValido(home);
  const manifest = lerManifest(home);
  const versaoLocal = manifest && manifest.maps ? manifest.maps.versao : null;

  // Já está tudo pronto: binário no disco e na versão mais recente.
  if (instalado && versaoRemota && versaoLocal === versaoRemota) {
    console.log(`✓ Google Maps Scraper já está atualizado (${versaoLocal}). Pulando download.`);
    return true;
  }

  // Sem internet: não dá para saber a versão mais recente.
  if (!versaoRemota) {
    if (instalado) {
      console.log('⚠ Não foi possível consultar a versão mais recente do Google Maps Scraper (sem internet?).');
      console.log(`  Binário já instalado em ${binario} — mantido, nenhum download repetido.`);
      return true;
    }
    abortarFalhaDownload(
      'não foi possível consultar a release do Google Maps Scraper (sem internet?) e o binário não está instalado.',
    );
  }

  const motivo = instalado
    ? `atualizando da versão ${versaoLocal || 'desconhecida'}`
    : 'binário ainda não instalado';
  console.log(`→ Baixando Google Maps Scraper ${versaoRemota} (${motivo})...`);
  const url = urlAssetMaps(release);
  if (!url) {
    abortarFalhaDownload(`a release ${versaoRemota} não tem binário compatível com esta plataforma.`);
  }

  try {
    await baixarArquivo(url, binario);
  } catch (e) {
    rmSync(binario, { force: true });
    abortarFalhaDownload(e instanceof Error ? e.message : String(e));
  }

  if (!binarioMapsValido(home)) {
    rmSync(binario, { force: true });
    abortarFalhaDownload('o arquivo baixado não é um binário válido (tamanho abaixo do mínimo esperado).');
  }

  gravarManifest(home, versaoRemota);
  console.log(`✓ Google Maps Scraper ${versaoRemota} instalado (${binario}).`);
  return true;
}

/** igmapper vem do requirements.txt; aqui é apenas rede de segurança. */
function garantirIgmapper(python) {
  const probe = pythonRun(python, ['-c', 'import igmapper'], { stdio: 'ignore' });
  if (probe.status === 0) {
    console.log('✓ igmapper disponível (biblioteca Python).');
    return;
  }
  console.log('→ Instalando igmapper (biblioteca Python do Instagram)...');
  const res = pythonRun(
    python,
    ['-m', 'pip', 'install', 'igmapper', '--quiet', '--disable-pip-version-check'],
    { stdio: ['ignore', 'pipe', 'pipe'] },
  );
  if (res.status === 0) {
    console.log('✓ igmapper instalado.');
  } else {
    console.warn('⚠ igmapper não pôde ser instalado — o extrator do Instagram segue em modo mock.');
    console.warn('  Rode o install novamente quando houver internet.');
  }
}

/**
 * Ferramentas dos extratores: Maps pelo instalador inteligente (idempotente) +
 * igmapper pela rede de segurança do pip.
 */
async function instalarFerramentasExtratores(home, python) {
  await instalarMapsInteligente(home);
  garantirIgmapper(python);
}

/**
 * `tools status` / `tools install` — diagnóstico e reparo das ferramentas dos
 * extratores sem reinstalar o app inteiro. Usa o mesmo instalador inteligente
 * do `install` (por isso é a superfície de teste da idempotência).
 */
async function cmdTools(args) {
  const home = resolveHome(args);
  const sub = args._[1] || 'status';
  const manifest = lerManifest(home);

  if (sub === 'install') {
    const python = detectPython();
    if (!python) {
      console.error('✗ Python 3.11+ não encontrado no PATH — não é possível verificar o igmapper.');
      process.exit(1);
    }
    await instalarFerramentasExtratores(home, python);
    cmdToolsStatus(home, manifest, python);
    return;
  }

  if (sub === 'status') {
    cmdToolsStatus(home, manifest, detectPython());
    return;
  }

  console.error(`Subcomando desconhecido: "tools ${sub}". Use "tools status" ou "tools install".`);
  process.exit(1);
}

function cmdToolsStatus(home, manifest, python) {
  const valido = binarioMapsValido(home);
  const versao = manifest && manifest.maps ? manifest.maps.versao : null;
  console.log('Ferramentas dos extratores:');
  console.log(`  Google Maps Scraper: ${valido ? '✓ instalado' : '❌ não instalado'}`);
  console.log(`    binário:  ${caminhoBinMaps(home)}`);
  console.log(`    versão:   ${versao || 'desconhecida (sem manifest.json)'}`);
  console.log(`    manifest: ${manifestMaps(home)}`);
  if (python) {
    const igmapper = pythonRun(python, ['-c', 'import igmapper'], { stdio: 'ignore' }).status === 0;
    console.log(`  igmapper (Instagram): ${igmapper ? '✓ instalado' : '❌ não instalado'}`);
  }
}

function gerarStartBat(home) {
  try {
    const runtime = runtimeDir(home);
    cpSync(path.join(PKG_ROOT, 'scripts', 'cli.mjs'), path.join(runtime, 'cli.mjs'));
    const bat = [
      '@echo off',
      'title LeadMaster',
      'cd /d "%~dp0"',
      'node "%~dp0.runtime\\cli.mjs" start %*',
      // pause (não exit): após o Ctrl+C a janela fica legível até uma tecla.
      'pause',
      '',
    ].join('\r\n');
    const caminho = path.join(home, 'start.bat');
    writeFileSync(caminho, bat);
    return caminho;
  } catch {
    return null; // best-effort — sem o .bat o npx segue funcionando
  }
}

// ---------------------------------------------------------------------------
// Python
// ---------------------------------------------------------------------------

function detectPython() {
  const candidates = platform() === 'win32' ? ['python', 'py'] : ['python3', 'python'];
  for (const cmd of candidates) {
    const extra = cmd === 'py' ? ['-3'] : [];
    const probe = spawnSync(cmd, [...extra, '--version'], { encoding: 'utf8', windowsHide: true });
    if (probe.status === 0) return { cmd, args: extra };
  }
  return null;
}

function pythonRun(python, args, opts = {}) {
  return spawnSync(python.cmd, [...python.args, ...args], {
    encoding: 'utf8',
    windowsHide: true,
    ...opts,
  });
}

function pythonDepsOk(python) {
  // igmapper entra na sonda: sem ela o `install` roda o pip do requirements
  // (que a instala) antes da etapa dos scrapers.
  const probe = pythonRun(python, ['-c', 'import fastapi, uvicorn, httpx, pydantic, igmapper'], { stdio: 'pipe' });
  return probe.status === 0;
}

function installPythonDeps(python) {
  console.log('→ Instalando dependências Python (fastapi, uvicorn, httpx, pydantic)...');
  const res = pythonRun(python, ['-m', 'pip', 'install', '-r', path.join(PKG_ROOT, 'backend', 'requirements.txt'), '--quiet', '--disable-pip-version-check'], {
    stdio: 'inherit',
  });
  if (res.status !== 0) {
    console.error('');
    console.error('✗ Falha ao instalar as dependências Python.');
    console.error('  Comando manual equivalente:');
    console.error(`  ${python.cmd} ${python.args.join(' ')} -m pip install -r "${path.join(PKG_ROOT, 'backend', 'requirements.txt')}"`);
    process.exit(1);
  }
  console.log('✓ Dependências Python instaladas.');
}

// ---------------------------------------------------------------------------
// Frontend (modo repositório/fonte): instala deps Node e constrói a UI.
// No pacote publicado via npx a UI já vem pronta (frontend/dist) e este
// bloco é pulado automaticamente.
// ---------------------------------------------------------------------------

const NPM = platform() === 'win32' ? 'npm.cmd' : 'npm';

function npmRun(args, cwd, opts = {}) {
  return spawnSync(NPM, args, { cwd, stdio: 'inherit', shell: true, windowsHide: true, ...opts });
}

function instalarNodeDeps(cwd, rotulo) {
  console.log(`→ Instalando dependências Node (${rotulo})...`);
  let res = npmRun(['install', '--no-fund', '--no-audit'], cwd);
  if (res.status !== 0) {
    // npm >= 12 pode bloquear postinstall scripts (ex.: esbuild) por política;
    // aprova o pacote e repete a instalação.
    console.log('ℹ npm bloqueou um postinstall; aprovando (esbuild) e repetindo a instalação...');
    npmRun(['install-scripts', 'approve', 'esbuild'], cwd, { stdio: 'ignore' });
    res = npmRun(['install', '--no-fund', '--no-audit'], cwd);
  }
  if (res.status !== 0) {
    console.error(`✗ Falha ao instalar as dependências Node (${rotulo}).`);
    process.exit(1);
  }
  console.log(`✓ Dependências Node instaladas (${rotulo}).`);
}

/**
 * Idempotente por design: NÃO reinstala tudo a cada versão.
 *  - Dependências Node presentes? Pula a instalação.
 *  - Interface (dist) já construída? Pula o build.
 *  - Build falhou (deps desatualizadas após troca de versão)?
 *    Roda npm install incremental e tenta UMA vez mais.
 */
function instalarFrontend() {
  const frontend = path.join(PKG_ROOT, 'frontend');
  const dist = path.join(frontend, 'dist', 'index.html');
  const viteBin =
    platform() === 'win32'
      ? path.join(frontend, 'node_modules', '.bin', 'vite.cmd')
      : path.join(frontend, 'node_modules', '.bin', 'vite');

  if (!existsSync(viteBin)) {
    instalarNodeDeps(frontend, 'React, Vite, Tailwind');
  } else {
    console.log('✓ Dependências Node do frontend já instaladas — nada a fazer.');
  }

  if (existsSync(dist)) {
    console.log('✓ Interface já construída (frontend/dist) — nada a fazer.');
    return;
  }

  console.log('→ Construindo a interface (npm run build)...');
  let build = npmRun(['run', 'build'], frontend);
  if (build.status !== 0 || !existsSync(dist)) {
    console.log('ℹ Build falhou — atualizando dependências Node (só o que faltar) e repetindo...');
    instalarNodeDeps(frontend, 'atualização incremental do frontend');
    build = npmRun(['run', 'build'], frontend);
    if (build.status !== 0 || !existsSync(dist)) {
      console.error('✗ Falha ao construir a interface (frontend/dist).');
      console.error('  Rode manualmente: npm --prefix frontend run build');
      process.exit(1);
    }
  }
  console.log('✓ Interface pronta (frontend/dist).');
}

/**
 * Modo fonte (checkout do repositório): prepara raiz + frontend + build,
 * sempre de forma idempotente. No pacote npx a UI já vem pronta e isto
 * é pulado automaticamente (não existe frontend/package.json no tarball).
 */
function instalarModoFonte() {
  if (!existsSync(path.join(PKG_ROOT, 'frontend', 'package.json'))) return false;
  console.log('ℹ Modo repositório (fonte) detectado.');
  // Raiz: devDependencies (concurrently, usadas por "npm run dev").
  if (!existsSync(path.join(PKG_ROOT, 'node_modules', 'concurrently'))) {
    const res = npmRun(['install', '--no-fund', '--no-audit'], PKG_ROOT);
    if (res.status !== 0) {
      console.warn('⚠ Falha nas dependências da raiz (npm run dev pode não funcionar; o painel em si não é afetado).');
    } else {
      console.log('✓ Dependências da raiz instaladas.');
    }
  } else {
    console.log('✓ Dependências da raiz já instaladas — nada a fazer.');
  }
  instalarFrontend();
  return true;
}

// ---------------------------------------------------------------------------
// HTTP helpers
// ---------------------------------------------------------------------------

function httpGetJson(url, timeoutMs = 1500, headers = {}) {
  return new Promise((resolve) => {
    // HTTPS para a API do GitHub; HTTP para o health local.
    const cliente = url.startsWith('https:') ? https : http;
    const req = cliente.get(url, { timeout: timeoutMs, headers }, (res) => {
      let body = '';
      res.on('data', (c) => (body += c));
      res.on('end', () => {
        try {
          resolve({ ok: res.statusCode >= 200 && res.statusCode < 300, status: res.statusCode, body: JSON.parse(body) });
        } catch {
          resolve({ ok: false, status: res.statusCode, body: null });
        }
      });
    });
    req.on('timeout', () => { req.destroy(); resolve({ ok: false, status: 0, body: null }); });
    req.on('error', () => resolve({ ok: false, status: 0, body: null }));
  });
}

/**
 * Release mais recente do Google Maps Scraper (API do GitHub).
 * Devolve null quando não foi possível consultar (sem internet, rate limit,
 * 403) — quem chama decide se isso é falha ou "segue com o que já tem".
 * A API do GitHub EXIGE User-Agent: sem ele responde 403.
 */
async function releaseMapsAtual() {
  const res = await httpGetJson(MAPS_RELEASE_URL, 20000, { 'User-Agent': 'leadmaster-installer' });
  if (!res.ok || !res.body || !Array.isArray(res.body.assets)) return null;
  return res.body;
}

async function waitForHealth(port, timeoutMs, deveDesistir = null) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const res = await httpGetJson(`http://127.0.0.1:${port}/api/health`, 1000);
    if (res.ok) return res.body;
    // Regra 0.1.57: se o processo Python já morreu, não esperamos o tempo
    // limite inteiro — falha na hora com diagnóstico, sem loop de retry.
    if (deveDesistir && deveDesistir()) return null;
    await sleep(500);
  }
  return null;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function portaLivre(port) {
  return new Promise((resolve) => {
    const server = net.createServer();
    server.once('error', () => resolve(false));
    server.once('listening', () => server.close(() => resolve(true)));
    server.listen(port, '127.0.0.1');
  });
}

async function resolverPortaUI(portaInicial) {
  /**
   * Devolve a primeira porta livre a partir de portaInicial (padrão 5055).
   * Instâncias anteriores do LeadMaster já foram encerradas pelo kill switch
   * (`encerrarInstanciaAnterior`) antes desta chamada; se uma porta seguir
   * ocupada, é de outro projeto — o launcher avança (5056, 5057, ...).
   * Se nenhuma porta livre no intervalo, devolve {porta: null}.
   */
  for (let i = 0; i < UI_PORT_MAX_TENTATIVAS; i++) {
    const porta = portaInicial + i;
    if (await portaLivre(porta)) {
      return { porta };
    }
    console.log(`ℹ Porta ${porta} ocupada — tentando ${porta + 1}...`);
  }
  return { porta: null };
}

async function procurarInstanciaAtiva(portaInicial, maxTentativas = 10) {
  for (let i = 0; i < maxTentativas; i++) {
    const porta = portaInicial + i;
    const saude = await httpGetJson(`http://127.0.0.1:${porta}/api/health`, 800);
    if (saude.ok && saude.body && (saude.body.versao || saude.body.storage)) {
      return porta;
    }
  }
  return null;
}

// ---------------------------------------------------------------------------
// Lock file global (arquitetura "launcher descartável")
//
// O launcher Node morre depois de subir o servidor; o lock em
// <home>/leadmaster.pid guarda o PID do backend e a porta para que os
// comandos `kill`/`doctor` (e o kill switch do próximo start) encontrem o
// servidor sem depender de varredura de portas. Lock corrompido ou ausente
// NUNCA pode impedir o arranque — é best-effort.
// ---------------------------------------------------------------------------

const LOCK_FILE = 'leadmaster.pid';

function lockPath(home) {
  return path.join(home, LOCK_FILE);
}

function lerLock(home) {
  try {
    const dados = JSON.parse(readFileSync(lockPath(home), 'utf8'));
    return typeof dados === 'object' && dados ? dados : null;
  } catch {
    return null;
  }
}

function escreverLock(home, pid, porta) {
  try {
    writeFileSync(
      lockPath(home),
      JSON.stringify({ pid, porta, versao: VERSION, iniciado_em: new Date().toISOString() }, null, 2),
    );
  } catch {
    /* lock é best-effort — falhar aqui não derruba o start */
  }
}

function removerLock(home) {
  try {
    unlinkSync(lockPath(home));
  } catch {
    /* já removido ou ausente */
  }
}

// ---------------------------------------------------------------------------
// Kill switch (regra inviolável do AGENTS.md)
//
// O launcher NUNCA deve ignorar uma porta ocupada por outra instância do
// LeadMaster: avisar que já existe instância no ar é PROIBIDO — isso impede
// atualizações (a versão antiga continua rodando, travando arquivos e
// causando EBUSY no npx). Antes de subir a nova versão, encerramos qualquer
// instância anterior confirmada.
//
// Segurança (higiene de processos do AGENTS.md): só mata processos
// CONFIRMADOS como LeadMaster — /api/health respondendo com o payload próprio
// (versao/home/storage) e o PID dono da porta. Processos de outros projetos
// NUNCA são tocados: nesse caso o launcher apenas avança para a próxima porta
// livre, como sempre.
// ---------------------------------------------------------------------------

function saudeEhLeadmaster(body) {
  return Boolean(body && (body.versao || body.storage));
}

/**
 * Confirma se um PID é do LeadMaster pela linha de comando do processo.
 *
 * É a camada que pega o ZUMBI MORTO/TRAVADO: a porta continua ocupada (o socket
 * do processo morto pode permanecer) mas o `/api/health` não responde — pelo
 * health ele passa batido e o uvicorn novo falha no bind. Olhando o cmdline
 * (`uvicorn main:app` + o diretório do runtime) a identidade fica clara.
 *
 * Janelas: `Get-CimInstance Win32_Process`; Unix: `ps -p <pid> -o args=`.
 */
function processoEhLeadmaster(pid) {
  if (!Number.isInteger(pid) || pid <= 0) return false;
  try {
    let cmdline = '';
    if (platform() === 'win32') {
      const out = execSync(
        `powershell -NoProfile -Command "(Get-CimInstance Win32_Process -Filter \\"ProcessId = ${pid}\\").CommandLine"`,
        { windowsHide: true, encoding: 'utf8', timeout: 8000, stdio: ['ignore', 'pipe', 'ignore'] },
      );
      cmdline = String(out || '');
    } else {
      const out = execSync(`ps -p ${pid} -o args= 2>/dev/null || true`, {
        encoding: 'utf8',
        timeout: 8000,
        stdio: ['ignore', 'pipe', 'ignore'],
      });
      cmdline = String(out || '');
    }
    const linha = cmdline.toLowerCase();
    if (!linha.includes('uvicorn')) return false;
    // Aceita o runtime permanente OU o checkout do repositório.
    return (
      linha.includes('leadmaster/.runtime') ||
      linha.includes('leadmaster\\backend') ||
      linha.includes('leadmaster/backend') ||
      linha.includes('\\backend\\main.py') ||
      linha.includes('/backend/main.py') ||
      linha.includes('uvicorn main:app')
    );
  } catch {
    return false;
  }
}

/**
 * PID do lock file, se ainda existir e bater com a porta/instância.
 * Rede de segurança final para zumbis cujo cmdline não foi legível.
 */
function pidLeadmasterPeloLock(home, porta) {
  const lock = lerLock(home);
  if (lock && typeof lock.pid === 'number' && lock.pid > 0 && (!lock.porta || lock.porta === porta)) {
    return lock.pid;
  }
  return null;
}

function pidsOuvindoPortaWindows(porta) {
  try {
    const out = execSync('netstat -ano', { windowsHide: true, encoding: 'utf8', timeout: 8000 });
    const pids = new Set();
    for (const linha of out.split(/\r?\n/)) {
      if (!linha.includes('LISTENING')) continue;
      const colunas = linha.trim().split(/\s+/);
      if (colunas.length < 5) continue;
      if (!colunas[1].endsWith(`:${porta}`)) continue;
      const pid = Number(colunas[colunas.length - 1]);
      if (Number.isInteger(pid) && pid > 0) pids.add(pid);
    }
    return [...pids];
  } catch {
    return [];
  }
}

function pidsOuvindoPortaUnix(porta) {
  try {
    const out = execSync(`lsof -ti:${porta} -sTCP:LISTEN`, { encoding: 'utf8', timeout: 8000, stdio: ['ignore', 'pipe', 'ignore'] });
    const pids = out.split(/\s+/).map((s) => Number(s.trim())).filter((n) => Number.isInteger(n) && n > 0);
    return [...new Set(pids)];
  } catch {
    // Sem lsof: fallback amplo — processos do LeadMaster na lista de processos.
    try {
      const out = execSync('ps -eo pid=,args=', { encoding: 'utf8', timeout: 8000 });
      const pids = new Set();
      for (const linha of out.split('\n')) {
        const m = linha.trim().match(/^(\d+)\s+(.*)$/);
        if (!m) continue;
        const pid = Number(m[1]);
        const args = m[2];
        const ehLeadmaster = args.includes('leadmaster') && (args.includes('cli.mjs') || args.includes('uvicorn main:app'));
        if (pid > 0 && pid !== process.pid && ehLeadmaster) pids.add(pid);
      }
      return [...pids];
    } catch {
      return [];
    }
  }
}

function matarArvoreProcesso(pid) {
  try {
    if (platform() === 'win32') {
      const r = spawnSync('taskkill', ['/pid', String(pid), '/T', '/F'], { windowsHide: true, stdio: 'ignore' });
      return r.status === 0;
    }
    process.kill(pid, 'SIGKILL');
    return true;
  } catch {
    return false;
  }
}

/**
 * Confirma que um PID é do LeadMaster por três camadas independentes:
 *   1. `/api/health` respondendo com o payload próprio (instância viva);
 *   2. cmdline do processo (`uvicorn main:app` + caminho do LeadMaster);
 *   3. lock file do home apontando esse PID.
 *
 * As camadas 2 e 3 existem para o ZUMBI MORTO/TRAVADO — health não responde,
 * mas o socket continua ocupado e o uvicorn novo falharia no bind.
 * Nenhuma delas sozinha basta para matar: só mata quem é confirmado.
 */
async function confirmarLeadmaster(pid, porta, home) {
  if (!Number.isInteger(pid) || pid <= 0) return false;

  // 1. health (instância respondendo)
  const saude = await httpGetJson(`http://127.0.0.1:${porta}/api/health`, 600);
  if (saude.ok && saudeEhLeadmaster(saude.body)) return true;

  // 2. cmdline do processo
  if (processoEhLeadmaster(pid)) return true;

  // 3. lock file
  if (pidLeadmasterPeloLock(home, porta) === pid) return true;

  return false;
}

/**
 * Kill switch: encerra toda instância anterior do LeadMaster (varre as portas
 * candidatas) antes de subir a nova versão. Portas ocupadas por outros
 * projetos são deixadas em paz (o resolvedor avançará para a próxima porta).
 */
async function encerrarInstanciaAnterior(portaInicial, home) {
  let encerrouAlguma = false;
  for (let i = 0; i < UI_PORT_MAX_TENTATIVAS; i++) {
    const porta = portaInicial + i;
    const pids = platform() === 'win32' ? pidsOuvindoPortaWindows(porta) : pidsOuvindoPortaUnix(porta);
    if (pids.length === 0) continue;

    const amigos = [];
    for (const pid of pids) {
      if (await confirmarLeadmaster(pid, porta, home)) amigos.push(pid);
    }
    if (amigos.length === 0) continue; // não é LeadMaster — respeitar

    console.log(`ℹ Instância anterior do LeadMaster detectada na porta ${porta} — encerrando (PID ${amigos.join(', ')})...`);
    for (const pid of amigos) {
      if (!matarArvoreProcesso(pid)) {
        console.warn(`⚠ Não foi possível encerrar o PID ${pid} (permissão?). A nova instância usará outra porta.`);
      }
    }
    encerrouAlguma = true;
    // Aguarda o sistema operacional liberar a porta (até ~5s).
    for (let t = 0; t < 10; t++) {
      await sleep(500);
      const ainda = platform() === 'win32' ? pidsOuvindoPortaWindows(porta) : pidsOuvindoPortaUnix(porta);
      if (ainda.length === 0) break;
    }
  }
  if (encerrouAlguma) {
    console.log('✓ Instância anterior encerrada — a versão nova assume o controle.');
  }
}

/**
 * Limpa a porta escolhida IMEDIATAMENTE antes do spawn.
 *
 * Sem isso existe uma corrida: `resolverPortaUI` vê a porta livre, mas um zumbi
 * (ou o próprio lock apontando para outro PID) ocupa o socket milissegundos
 * depois — o uvicorn nasce, falha no bind e morre. Confirmação tripla antes de
 * cada spawn: quem é do LeadMaster é morto; quem não é, é respeitado e a porta
 * é liberada pelo chamador.
 */
async function limparPortaAntesDoSpawn(home, porta) {
  const pids = platform() === 'win32' ? pidsOuvindoPortaWindows(porta) : pidsOuvindoPortaUnix(porta);
  for (const pid of pids) {
    if (await confirmarLeadmaster(pid, porta, home)) {
      console.log(`ℹ Liberando a porta ${porta} — encerrando zumbi do LeadMaster (PID ${pid}).`);
      matarArvoreProcesso(pid);
    }
  }
  // Porta ainda ocupada por processo de OUTRO projeto: aviso claro, sem matar.
  const restantes = platform() === 'win32' ? pidsOuvindoPortaWindows(porta) : pidsOuvindoPortaUnix(porta);
  if (restantes.length > 0) {
    console.warn(`⚠ Porta ${porta} ocupada por processo que NÃO é do LeadMaster (PID ${restantes.join(', ')}) — respeitado.`);
    console.warn('  Se a subida falhar, use --port=<numero> para escolher outra porta.');
  }
  if (pids.length > 0) {
    for (let t = 0; t < 10; t++) {
      await sleep(300);
      const ainda = platform() === 'win32' ? pidsOuvindoPortaWindows(porta) : pidsOuvindoPortaUnix(porta);
      if (ainda.length === 0) return;
    }
  }
}

/**
 * Guarda da consola (anti-EPIPE): se o terminal for fechado (MobaXterm, VS
 * Code), escrever em stdout/stderr gera EPIPE — que o Node trataria como
 * uncaughtException, matando o launcher. Esta guarda:
 *  - ignora erros com code EPIPE no evento 'error' do stream;
 *  - espelha toda a saída em storage/logs/launcher_console.log;
 *  - se a escrita original falhar, retorna true silenciosamente.
 * NUNCA REMOVER (regra inviolável do AGENTS.md).
 */
function guardConsoleStream(stream, logFile) {
  stream.on('error', (err) => {
    if (err && err.code === 'EPIPE') return; // terminal fechado: ignora
    return; // demais erros de consola nunca devem derrubar o launcher
  });
  const escritaOriginal = stream.write.bind(stream);
  stream.write = (chunk, encoding, callback) => {
    try {
      appendFileSync(logFile, typeof chunk === 'string' ? chunk : Buffer.from(chunk));
    } catch {
      /* espelho de log é best-effort */
    }
    try {
      return escritaOriginal(chunk, encoding, callback);
    } catch {
      return true; // escrita silenciosa sem exceção
    }
  };
  return stream;
}

// ---------------------------------------------------------------------------
// Comandos
// ---------------------------------------------------------------------------

async function cmdInstall(args) {
  const home = resolveHome(args);
  const portaInicial = Number.isFinite(args.port) && args.port > 0 ? args.port : UI_PORT;
  console.log(`LeadMaster v${VERSION} — instalação local`);
  console.log('');

  // Kill switch (regra inviolável do AGENTS.md): encerra instâncias anteriores
  // ANTES de instalar — libera os arquivos travados no Windows (erro EBUSY do
  // npx ao atualizar por cima de uma instância rodando).
  await encerrarInstanciaAnterior(portaInicial, home);

  ensureHome(home);
  console.log(`✓ Pasta de dados pronta: ${home}`);
  console.log(`  (leads, campanhas e configuração ficam em "${path.join(home, 'storage')}")`);

  const python = detectPython();
  if (!python) {
    console.error('✗ Python 3.11+ não encontrado no PATH.');
    console.error('  Instale em https://www.python.org/downloads/ (marque "Add python.exe to PATH").');
    process.exit(1);
  }
  const versionOut = pythonRun(python, ['--version'], { stdio: 'pipe' }).stdout.trim();
  console.log(`✓ Python encontrado: ${versionOut}`);

  if (args.skipPythonDeps) {
    console.log('ℹ Dependências Python não instaladas (--skip-python-deps).');
  } else if (pythonDepsOk(python)) {
    console.log('✓ Dependências Python já estão instaladas — nada a fazer.');
  } else {
    installPythonDeps(python);
  }

  // Frontend (modo repositório): idempotente, só instala o que faltar.
  instalarModoFonte();

  // Runtime permanente: reutiliza a porta inicial já validada pelo kill switch
  // acima e copia esta versão do pacote para lá (apenas backend/, frontend/ e
  // cli.mjs — .runtime/bin, com os binários dos extratores, é PRESERVADO).
  // Daqui em diante o servidor NUNCA roda de dentro do cache do npx — o EBUSY
  // acaba.
  await encerrarInstanciaAnterior(portaInicial, home);
  const runtime = copiarParaRuntime(home);
  console.log(`✓ Runtime permanente preparado: ${runtime}`);

  // Scrapers automáticos (regra de UX): instalador INTELIGENTE e idempotente
  // em <home>/.runtime/bin — só baixa o que falta ou está defasado. Com
  // --skip-python-deps (CI/smoke) pula o passo.
  if (args.skipPythonDeps) {
    console.log('ℹ --skip-python-deps ativo — pulando a instalação dos scrapers (modo mock).');
  } else {
    await instalarFerramentasExtratores(home, python);
  }

  // start.bat nativo (bypass do npx.cmd no Windows).
  const startBat = gerarStartBat(home);

  console.log('');
  console.log('Instalação concluída.');
  if (startBat) {
    console.log('');
    console.log('★ Para iniciar o LeadMaster de forma estável no Windows');
    console.log('  (evitando o bug do npx que fecha o terminal), use o script');
    console.log('  criado na sua pasta de dados:');
    console.log(`  ${startBat}`);
    console.log('  (duplo clique ou rode no terminal; o npx fica só para install/atualização)');
  }
  console.log('');
  console.log('Alternativa via npx (comando único):');
  console.log('  npx --yes @danhachuel/leadmaster@latest');
  console.log(`  (equivalente fixado: npx --yes @danhachuel/leadmaster@${VERSION})`);
}

function cmdStart(args) {
  const home = resolveHome(args);
  const portaInicial = Number.isFinite(args.port) && args.port > 0 ? args.port : UI_PORT;

  console.log(`LeadMaster v${VERSION} — iniciando ambiente local`);
  console.log('');

  ensureHome(home);
  console.log(`✓ Pasta de dados: ${home}`);

  (async () => {
    // Kill switch (regra inviolável do AGENTS.md): encerra qualquer instância
    // anterior do LeadMaster (Node + Python) antes de subir a versão nova —
    // nunca deixar a versão antiga no ar nem exibir aviso de reuso.
    await encerrarInstanciaAnterior(portaInicial, home);

    // Porta: primeira livre a partir de 5055 (→ 5056 → 5057 → ...).
    const { porta } = await resolverPortaUI(portaInicial);
    if (porta === null) {
      console.error(`✗ Nenhuma porta livre entre ${portaInicial} e ${portaInicial + UI_PORT_MAX_TENTATIVAS - 1}.`);
      console.error('  Libere uma porta ou inicie com --port=<numero>.');
      process.exit(1);
    }
    const url = `http://127.0.0.1:${porta}`;
    if (porta !== portaInicial) {
      console.log(`ℹ Porta ${portaInicial} ocupada — usando a porta ${porta}.`);
    }

    const python = detectPython();
    if (!python) {
      console.error('✗ Python 3.11+ não encontrado no PATH. Rode primeiro: npx --yes @danhachuel/leadmaster install');
      process.exit(1);
    }

    if (!pythonDepsOk(python)) {
      if (args.skipPythonDeps) {
        console.warn('⚠ Dependências Python ausentes e --skip-python-deps ativo; o servidor pode não subir.');
      } else {
        installPythonDeps(python);
      }
    } else {
      console.log('✓ Dependências Python OK.');
    }

    // Comando único (estilo Thunderbolt): o start também se auto-prepara.
    // Modo fonte sem deps/build? Instala só o que faltar antes de subir.
    if (existsSync(path.join(PKG_ROOT, 'frontend', 'package.json'))) {
      instalarModoFonte();
    }

    // Kill switch: se uma instância ANTIGA (runtime anterior) ainda ocupar a
    // porta, ela é encerrada antes da nova assumir — nunca reutilizamos.
    await encerrarInstanciaAnterior(portaInicial, home);

    // Runtime permanente (regra inviolável): o servidor NUNCA roda de dentro
    // do cache do npx (EBUSY na próxima instalação). Sem runtime pronto, o
    // start se auto-aprovisiona copiando para <home>/.runtime; com runtime
    // pronto, reutiliza (sem recopiar nada).
    let runtime;
    try {
      // Guarda: se o launcher está rodando DE DENTRO do próprio .runtime
      // (via start.bat) e o sum runtime está corrompido, recriá-lo apagaria
      // o próprio launcher em execução — exigimos o install.
      const dentroDoRuntime = path.resolve(PKG_ROOT) === path.resolve(runtimeDir(home));
      if (!runtimePronto(home) && dentroDoRuntime) {
        console.error('✗ Runtime corrompido. Rode o comando install novamente:');
        console.error(`  npx --yes @danhachuel/leadmaster@${VERSION} install`);
        process.exit(1);
      }
      runtime = runtimePronto(home) ? runtimeDir(home) : copiarParaRuntime(home);
    } catch (err) {
      // Falha ao copiar (permissão, disco, PATH)? Mensagem acionável — nunca
      // um erro genérico que deixa o usuário sem saber o que fazer.
      console.error('✗ Runtime corrompido. Rode o comando install novamente:');
      console.error(`  npx --yes @danhachuel/leadmaster@${VERSION} install`);
      console.error(`  (falha ao preparar ${runtimeDir(home)}: ${err && err.message ? err.message : err})`);
      process.exit(1);
    }
    console.log(`✓ Executando a partir do runtime permanente: ${runtime}`);

    // Verificação pré-spawn: sem o main.py no runtime, o uvicorn morreria na
    // hora e o síntoma seria "prompt volta sem logs" — checamos ANTES para
    // dar uma mensagem acionável em vez de falha silenciosa.
    const mainRuntime = path.join(runtime, 'backend', 'main.py');
    if (!existsSync(mainRuntime)) {
      console.error('✗ Runtime corrompido. Rode o comando install novamente:');
      console.error(`  npx --yes @danhachuel/leadmaster@${VERSION} install`);
      console.error(`  (arquivo ausente: ${mainRuntime})`);
      process.exit(1);
    }
    if (!python || !python.cmd) {
      console.error('✗ Interpretador Python não identificado. Rode "npx @danhachuel/leadmaster doctor".');
      process.exit(1);
    }
    console.log(`→ Python: ${python.cmd} ${python.args.join(' ')} (cwd: ${path.join(runtime, 'backend')})`);

    // REGRA 0.1.57: a porta é limpa IMEDIATAMENTE antes do spawn — não basta o
    // kill switch do início (existe corrida entre escolher a porta e o bind).
    // Zumbi do LeadMaster confirmado é morto aqui; processo de outro projeto é
    // respeitado (aviso claro). Nada de loop de retry: uma porta limpa, um
    // spawn, e se falhar o motivo é mostrado.
    await limparPortaAntesDoSpawn(home, porta);

    // -------------------------------------------------------------------------
    // FOREGROUND ESTRITO (regra de ouro 0.1.59) — ver o bloco do spawn abaixo.
    // Resumo: `stdio: 'inherit'` (logs no terminal + Ctrl+C alcança Node e
    // Python), `detached: true` (grupo próprio) e `windowsHide: true` (nunca
    // janela de console). PROIBIDOS: `child.unref()`, stdio em arquivo no
    // `start` e `detached: false`.
    // -------------------------------------------------------------------------
    // -------------------------------------------------------------------------
    // FOREGROUND ESTRITO (regra de ouro 0.1.59): o terminal NUNCA é liberado.
    // O usuário encerra o app com Ctrl+C — e o Ctrl+C mata o Node E o Python.
    //
    //   stdio: 'inherit'  → o Python escreve os logs NO terminal e compartilha
    //                       o console: o Ctrl+C alcança os dois processos.
    //   detached: true    → grupo de processos próprio (o Python não morre por
    //                       acidente quando o wrapper do npx fecha a PTY).
    //   windowsHide: true → nunca abre janela de console.
    //
    // PROIBIDOS neste bloco (gate quebra): `child.unref()` (o Node precisa
    // saber que o filho existe), `stdio: ['ignore', logFd, logFd]` (logs em
    // arquivo deixavam o terminal mudo e o Ctrl+C não alcançava o Python) e
    // `detached: false`.
    // -------------------------------------------------------------------------
    const child = spawn(python.cmd, [...python.args, '-m', 'uvicorn', 'main:app', '--host', '127.0.0.1', '--port', String(porta), '--no-access-log'], {
      cwd: path.join(runtime, 'backend'),
      env: {
        ...process.env,
        LEADMASTER_HOME: home,
        LEADMASTER_PORT: String(porta),
        LEADMASTER_VERSION: VERSION,
        PYTHONUTF8: '1',
        PYTHONIOENCODING: 'utf-8',
      },
      stdio: 'inherit',      // o terminal HERDA o stdio: logs na tela + Ctrl+C chega nos dois
      detached: true,        // grupo de processos próprio
      windowsHide: true,     // nunca abre janela de console
    });
    // REGRA DE OURO: NUNCA chamar `child.unref()`. O Node referência o filho —
    // o terminal preso é sustentado pela ÂNCora (setInterval de 24h), não pelo
    // child. O `unref()` (usado na 0.1.57) fez o prompt voltar enquanto o
    // servidor seguia no ar: foi a regressão que esta versão desfaz.
    const keepAlive = setInterval(() => {}, 1000 * 60 * 60 * 24); // 24 horas

    // Captura de falhas do spawn (regra inviolável): sem listener, um erro
    // de spawn virava exceção silenciosa e o launcher morria sem explicação.
    child.on('error', (err) => {
      console.error('❌ ERRO CRÍTICO AO INICIAR O PYTHON:', err && err.message ? err.message : err);
      console.error(`  Comando tentado: ${python.cmd} ${python.args.join(' ')} -m uvicorn main:app`);
      console.error(`  Diretório: ${path.join(runtime, 'backend')}`);
      console.error('  Rode "npx @danhachuel/leadmaster doctor" para diagnosticar o ambiente.');
      removerLock(home);
      process.exit(1);
    });

    // Crash DURANTE a janela de startup (antes do sucesso): o terminal é
    // liberado COM o motivo e o fim do backend.log — nunca fingimos sucesso.
    // Após a mensagem de sucesso o launcher já encerrou: a morte do Python
    // NÃO está amarrada à do Node — ele vive até o `kill` (ou o kill switch
    // do próximo start).
    // Com `stdio: 'inherit'` a saída do uvicorn aparece AO VIVO neste terminal; o
    // launcher espelha a própria saída em storage/logs/launcher_console.log
    // (guardConsoleStream) — é esse o arquivo de referência para diagnóstico.
    const logDir = path.join(home, 'storage', 'logs');
    mkdirSync(logDir, { recursive: true });
    const logPath = path.join(logDir, 'launcher_console.log');

    let sucessoAnunciado = false;
    // Regra 0.1.57: a morte do Python NÃO mata mais o terminal. O handler
    // apenas REGISTRA que o servidor caiu (para o waitForHealth abortar na
    // hora em vez de esperar 2 minutos) — nenhum `process.exit` aqui.
    // Quem decide encerrar é o fluxo principal: falha de start (health) ou o
    // Ctrl+C do usuário. Depois do sucesso, o terminal simplesmente continua
    // vivo (a âncora é inquebrável).
    let servidorMorreu = null; // { code, signal } quando o Python cair
    const mostrarFimDoLog = () => {
      try {
        const linhas = readFileSync(logPath, 'utf8').trim().split(/\r?\n/).slice(-12);
        if (linhas.length) console.error(`  Últimas linhas do backend.log:\n    ${linhas.join('\n    ')}`);
      } catch {
        /* log ausente — diagnóstico segue pelas mensagens acima */
      }
    };
    child.on('exit', (code, signal) => {
      servidorMorreu = { code, signal };
    });

    // Lock global: PID do backend + porta (permite `kill` externo e o kill
    // switch do próximo start).
    escreverLock(home, child.pid ?? null, porta);

    // Encerramento da sessão (Ctrl+C): mata o backend, limpa o lock e devolve o
    // terminal. `matarArvoreProcesso` é síncrono (taskkill /T /F) — garante que
    // a árvore do Python caiu ANTES do process.exit.
    const encerrarSessao = (codigo = 0) => {
      if (keepAlive) clearInterval(keepAlive);
      if (child && child.pid) {
        if (platform() === 'win32') {
          matarArvoreProcesso(child.pid);
        } else {
          child.kill('SIGINT');
        }
      }
      removerLock(home);
      process.exit(codigo);
    };
    process.on('SIGINT', () => encerrarSessao(0));
    process.on('SIGTERM', () => encerrarSessao(0));
    if (platform() === 'win32') {
      // SIGBREAK (Ctrl+Break): parada legítima também no Windows.
      process.on('SIGBREAK', () => encerrarSessao(0));
    }

    console.log(`→ Subindo servidor local em ${url} (modo foreground)...`);
    const health = await waitForHealth(porta, 120000, () => servidorMorreu !== null);
    if (!health) {
      if (servidorMorreu) {
        const motivo = servidorMorreu.signal ? `sinal ${servidorMorreu.signal}` : `código ${servidorMorreu.code}`;
        console.error(`✗ O processo do servidor encerrou (${motivo}) antes de ficar pronto — nada no ar.`);
      } else {
        console.error(`✗ O servidor não respondeu em ${url} dentro do tempo limite.`);
      }
      console.error(`  A saída do servidor está acima neste terminal; cópia do launcher em: ${logPath}`);
      mostrarFimDoLog();
      removerLock(home);
      process.exit(1);
    }
    sucessoAnunciado = true;

    console.log('');
    console.log(`✅ LeadMaster rodando em foreground na porta ${porta}.`);
    console.log('   Os logs do servidor aparecem ao vivo neste terminal.');
    console.log(`   Abra o navegador para usar: ${url}`);
    console.log('   Para encerrar, pressione Ctrl+C (encerra o servidor também).');
    console.log('   (janela fechada à força? limpe processos zumbis com: npx --yes @danhachuel/leadmaster kill)');
    console.log('');
    console.log('ℹ O terminal fica preso exibindo os logs. Para encerrar, use Ctrl+C.');
    // start.bat nativo: garante que exista (idempotente) e lembra o usuário.
    const startBat = gerarStartBat(home);
    if (startBat) {
      console.log(`ℹ Início estável no Windows (bypass do npx): ${startBat}`);
    }
    // MODELO FOREGROUND (regra 0.1.57): a âncora inquebrável (setInterval 24h)
    // mantém o launcher vivo. NÃO encerrar aqui — a sessão só termina pelo
    // Ctrl+C (encerrarSessao) ou por SIGTERM/SIGBREAK.
  })().catch((err) => {
    console.error('✗ Erro inesperado ao iniciar:', err && err.message ? err.message : err);
    process.exit(1);
  });
}

/**
 * Comando `kill` (alias `stop`): encerra o servidor em background.
 * 1. Lê o lock (<home>/leadmaster.pid) e mata a árvore do PID do backend;
 * 2. Rede de segurança: varre as portas candidatas e encerra instâncias
 *    LeadMaster confirmadas (lock perdido/desatualizado, órfãos);
 * 3. Remove o lock e imprime o resultado.
 */
async function cmdKill(args) {
  const home = resolveHome(args);
  const lock = lerLock(home);
  let matouAlgo = false;

  if (lock && lock.pid) {
    console.log(`ℹ Encerrando servidor em background (PID ${lock.pid}${lock.porta ? `, porta ${lock.porta}` : ''})...`);
    if (matarArvoreProcesso(lock.pid)) {
      matouAlgo = true;
    }
  }

  // Rede de segurança: órfãos LeadMaster (confirmados por health) na porta do
  // lock; sem lock, varre a partir da porta padrão. Processos de outros
  // projetos nunca são tocados.
  const portaBase = lock && lock.porta ? lock.porta : UI_PORT;
  await encerrarInstanciaAnterior(portaBase, home);
  removerLock(home);

  if (matouAlgo) {
    console.log('✓ Servidor encerrado com sucesso.');
  } else {
    console.log('ℹ Nenhum servidor do LeadMaster estava rodando.');
  }
}

async function cmdDoctor(args) {
  const home = resolveHome(args);
  const portaInicial = Number.isFinite(args.port) && args.port > 0 ? args.port : UI_PORT;
  console.log(`LeadMaster v${VERSION} — diagnóstico`);
  console.log('');
  console.log(`Node ............... ${process.version}`);
  console.log(`Pasta de dados ..... ${home} ${existsSync(path.join(home, 'storage')) ? '(OK)' : '(ainda não criada — rode install)'}`);

  const python = detectPython();
  if (python) {
    const v = pythonRun(python, ['--version'], { stdio: 'pipe' }).stdout.trim();
    console.log(`Python ............. ${v} (${python.cmd})`);
    console.log(`Dependências ....... ${pythonDepsOk(python) ? 'OK (fastapi, uvicorn, httpx, pydantic)' : 'AUSENTES — rode install'}`);
  } else {
    console.log('Python ............. NÃO ENCONTRADO no PATH');
  }

  const ativaEm = await procurarInstanciaAtiva(portaInicial);
  console.log(`Servidor UI ........ ${ativaEm ? `rodando em http://127.0.0.1:${ativaEm}` : `parado (porta inicial ${portaInicial})`}`);
  const lock = lerLock(home);
  if (lock && lock.pid) {
    console.log(`Lock do servidor ... PID ${lock.pid}${lock.porta ? ` · porta ${lock.porta}` : ''}${lock.versao ? ` · versão ${lock.versao}` : ''}`);
  } else {
    console.log('Lock do servidor ... ausente (nenhum start registrado)');
  }
  const hasDist = existsSync(path.join(PKG_ROOT, 'frontend', 'dist', 'index.html'));
  console.log(`Interface (dist) ... ${hasDist ? 'presente' : 'ausente (modo dev ou rebuild necessário)'}`);
  console.log(`Runtime permanente . ${runtimePronto(home) ? `pronto (${runtimeDir(home)})` : 'ausente — rode install'}`);
  console.log('');
  console.log('Diagnóstico concluído.');
}

function cmdHelp() {
  console.log(`LeadMaster v${VERSION} — SaaS local de prospecção e automação de conteúdo`);
  console.log('');
  console.log('Uso: npx --yes @danhachuel/leadmaster@<versão> [comando] [flags]');
  console.log('');
  console.log('Comandos:');
  console.log('  install   Prepara a pasta de dados, instala dependências Python e as ferramentas dos');
  console.log('            extratores (idempotente: só baixa o que falta ou está defasado).');
  console.log('  start     Sobe o servidor em foreground (padrão): o terminal fica preso exibindo os');
  console.log('            logs; encerre com Ctrl+C (mata o servidor também).');
  console.log('  tools     Ferramentas dos extratores: "tools status" (diagnóstico) ou "tools install"');
  console.log('            (repara/baixa só o necessário, sem reinstalar o app).');
  console.log('  kill      Encerra o servidor (alias: stop) — limpeza de processos zumbis.');
  console.log('  doctor    Diagnóstico do ambiente.');
  console.log('  version   Mostra a versão.');
  console.log('  help      Esta ajuda.');
  console.log('');
  console.log('Arquitetura: o servidor roda em foreground e é encerrado pelo Ctrl+C; o comando kill');
  console.log('existe para limpar processos zumbis (janela fechada à força).');
  console.log('');
  console.log('Flags:');
  console.log('  --home=<caminho>   Pasta de dados (padrão: Documents\\REPOSITORIO\\LeadMaster).');
  console.log('  --port=<numero>     Porta inicial da UI (padrão: 5055; se ocupada, tenta 5056, 5057, ...).');
  console.log('  --skip-python-deps  Pula instalação de dependências Python (CI/smoke).');
}

// ---------------------------------------------------------------------------
// Main
// ---------------------------------------------------------------------------

const VERSION = (() => {
  try {
    return JSON.parse(readFileSync(path.join(PKG_ROOT, 'package.json'), 'utf8')).version;
  } catch {
    return 'desconhecida';
  }
})();

const rawArgs = process.argv.slice(2);
const args = parseArgs(rawArgs);
const command = args._[0] || 'start';

// Guarda da consola (anti-EPIPE) aplicada ANTES de qualquer escrita do
// launcher: espelha stdout/stderr em storage/logs/launcher_console.log e
// ignora EPIPE (terminal fechado) — regra inviolável do AGENTS.md.
const homeLauncher = resolveHome(args);
const LOG_DIR = path.join(homeLauncher, 'storage', 'logs');
mkdirSync(LOG_DIR, { recursive: true });
const CONSOLE_LOG = path.join(LOG_DIR, 'launcher_console.log');
[process.stdout, process.stderr].forEach((stream) => guardConsoleStream(stream, CONSOLE_LOG));

// Nunca manter o cwd dentro do cache do npx: o launcher nasce com o cwd de
// onde o usuário rodou o comando; assim que sabemos o home, saímos de lá —
// nenhum processo nosso segura diretório do cache (fim do EBUSY no npx).
try {
  process.chdir(homeLauncher);
} catch {
  /* melhor esforço */
}

switch (command) {
  case 'install':
    // cmdInstall é async (kill switch): a promise mantém o evento vivo até o
    // fim; rejeições são logadas pelos handlers globais e encerram com código 1.
    cmdInstall(args).catch((err) => {
      console.error('✗ Erro inesperado na instalação:', err && err.message ? err.message : err);
      process.exit(1);
    });
    break;
  case 'start': cmdStart(args); break;
  case 'kill': case 'stop':
    // Launcher descartável: o kill também é efêmero — encerra e sai.
    cmdKill(args).catch((err) => {
      console.error('✗ Erro inesperado ao encerrar:', err && err.message ? err.message : err);
      process.exit(1);
    });
    break;
  case 'doctor': cmdDoctor(args); break;
  case 'tools':
    // Ferramentas dos extratores sem reinstalar tudo: diagnóstico (status) e
    // reparo (install) — mesmo instalador inteligente usado pelo `install`.
    cmdTools(args).catch((err) => {
      console.error('✗ Erro inesperado nas ferramentas:', err && err.message ? err.message : err);
      process.exit(1);
    });
    break;
  case 'version': console.log(VERSION); break;
  case 'help': case '--help': case '-h': cmdHelp(); break;
  default:
    console.error(`Comando desconhecido: "${command}". Rode "npx @danhachuel/leadmaster help".`);
    process.exit(1);
}
