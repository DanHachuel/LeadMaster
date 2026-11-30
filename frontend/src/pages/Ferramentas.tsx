import { useCallback, useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '../lib/api';
import type { AppConfig } from '../lib/types';
import { Accordion } from '../components/Accordion';
import { useToast } from '../components/Toast';
import { cn } from '../lib/format';

/**
 * Ferramentas = configuração central (config.json). Lei de Miller: seções em
 * cards agrupados. Lei de Hick: detalhes avançados em accordions.
 * Segredos: backend devolve vazios + flag "_configurado" — aqui mostramos
 * "configurado" e enviamos vazio para NÃO apagar (regra do backend).
 */
export function Ferramentas({ onConfigSalva }: { onConfigSalva?: (config: AppConfig) => void }) {
  const { toast } = useToast();
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [salvando, setSalvando] = useState(false);
  const [testando, setTestando] = useState('');
  const [baixando, setBaixando] = useState(false);

  const carregar = useCallback(async () => {
    const c = await api.config.obter();
    setConfig(c);
  }, []);

  useEffect(() => {
    carregar().catch((e) => toast('erro', e.message));
  }, [carregar, toast]);

  // Status automático das ferramentas dos extratores (vem da API; polling
  // leve enquanto o painel está aberto — react-state-guard).
  const { data: scrapers, refetch: recarregarScrapers } = useQuery({
    queryKey: ['scrapers-status'],
    queryFn: () => api.tools.scrapersStatus(),
    refetchInterval: 15000,
  });

  const baixarFerramentas = async () => {
    setBaixando(true);
    try {
      const r = await api.tools.instalarScrapers();
      await recarregarScrapers();
      if (r.maps && r.instagram) {
        toast('sucesso', 'Ferramentas instaladas — os extratores reais estão prontos.');
      } else {
        toast('erro', r.aviso || 'Não foi possível instalar as ferramentas — o modo mock continua ativo.');
      }
    } catch (e) {
      toast('erro', e instanceof Error ? e.message : 'Falha ao baixar as ferramentas.');
    } finally {
      setBaixando(false);
    }
  };

  if (!config) {
    return (
      <div className="text-center text-gray-400 py-16">
        <i className="fas fa-spinner fa-spin text-2xl" />
      </div>
    );
  }

  const atualizar = (patch: (c: AppConfig) => void) => {
    setConfig((atual) => {
      if (!atual) return atual;
      const copia: AppConfig = JSON.parse(JSON.stringify(atual));
      patch(copia);
      return copia;
    });
  };

  const salvar = async () => {
    setSalvando(true);
    try {
      const novo = await api.config.salvar(config);
      setConfig(novo);
      onConfigSalva?.(novo);
      toast('sucesso', 'Configurações salvas localmente (config.json).');
    } catch (e) {
      toast('erro', e instanceof Error ? e.message : 'Falha ao salvar configurações.');
    } finally {
      setSalvando(false);
    }
  };

  const testarLlm = async () => {
    setTestando('llm');
    try {
      const r = await api.config.testarLlm();
      toast(r.ok ? 'sucesso' : 'erro', r.ok ? `LLM respondeu: ${r.resposta}` : r.mensagem ?? 'Falha no teste.');
    } finally {
      setTestando('');
    }
  };

  return (
    <div className="space-y-6 max-w-4xl">
      {/* LLM */}
      <Cartao titulo="LLM (agentes de IA)" icone="fas fa-brain">
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <Campo rotulo="Base URL" valor={config.llm.base_url} onChange={(v) => atualizar((c) => { c.llm.base_url = v; })} placeholder="https://api.openai.com/v1" />
          <Campo rotulo="Modelo" valor={config.llm.modelo} onChange={(v) => atualizar((c) => { c.llm.modelo = v; })} placeholder="gpt-4o-mini" />
          <CampoSecreto
            rotulo="API Key"
            configurado={!!config.llm.api_key_configurado}
            onChange={(v) => atualizar((c) => { c.llm.api_key = v; })}
          />
        </div>
        <AcaoTestar rotulo="Testar conexão LLM" carregando={testando === 'llm'} onClick={testarLlm} />
      </Cartao>

      {/* Extratores — instalação automática dos scrapers (sem configuração manual) */}
      <Cartao titulo="Extratores de leads" icone="fas fa-magnifying-glass-location">
        <div className="flex flex-wrap items-center gap-3">
          <StatusFerramenta rotulo="Google Maps Scraper" instalado={!!scrapers?.maps} />
          <StatusFerramenta rotulo="igmapper (Instagram)" instalado={!!scrapers?.instagram} />
          {(!scrapers?.maps || !scrapers?.instagram) && (
            <button
              onClick={baixarFerramentas}
              disabled={baixando}
              className="px-5 py-2 text-xs font-medium text-white bg-gradient-to-r from-indigo-500 to-purple-500 rounded-lg hover:opacity-90 transition disabled:opacity-60 shadow-sm"
            >
              <i className={cn('fas fa-download mr-2', baixando && 'fa-spin')} />
              {baixando ? 'Baixando...' : 'Baixar Ferramentas Agora'}
            </button>
          )}
        </div>
        <p className="text-[11px] text-gray-400">
          Instalação automática: o comando <code className="bg-gray-100 rounded px-1">install</code> já baixa essas
          ferramentas. Sem elas, os extratores funcionam em modo mock (dados de teste) — a extração real é ativada
          sozinha assim que as ferramentas estão instaladas.
        </p>
        <Accordion titulo="Configurações avançadas dos scrapers" icone="fas fa-sliders">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <Campo
              rotulo="Google Maps Scraper — binário customizado (opcional)"
              valor={config.extratores.google_maps_cli}
              onChange={(v) => atualizar((c) => { c.extratores.google_maps_cli = v; })}
              placeholder="Vazio = binário instalado automaticamente"
            />
            <Campo
              rotulo="igmapper — CLI customizada (opcional)"
              valor={config.extratores.igmapper_cli}
              onChange={(v) => atualizar((c) => { c.extratores.igmapper_cli = v; })}
              placeholder="Vazio = biblioteca igmapper (pip)"
            />
          </div>
          <AreaTexto
            rotulo="Google Maps — template de argumentos"
            valor={config.extratores.google_maps_args}
            onChange={(v) => atualizar((c) => { c.extratores.google_maps_args = v; })}
            linhas={2}
          />
          <AreaTexto
            rotulo="igmapper — template de argumentos (CLI customizada)"
            valor={config.extratores.igmapper_args}
            onChange={(v) => atualizar((c) => { c.extratores.igmapper_args = v; })}
            linhas={2}
          />
        </Accordion>
        <Accordion titulo="CNPJ e Scrapling" icone="fas fa-building">
          <Campo
            rotulo="BrasilAPI (consulta direta) — URL base"
            valor={config.extratores.cnpj_api_url}
            onChange={(v) => atualizar((c) => { c.extratores.cnpj_api_url = v; })}
            placeholder="https://brasilapi.com.br/api/cnpj/v1"
          />
          <Campo
            rotulo="Provedor de busca CNAE/UF — URL"
            valor={config.extratores.cnpj_provedor_busca}
            onChange={(v) => atualizar((c) => { c.extratores.cnpj_provedor_busca = v; })}
            placeholder="https://api.opencnpj.org"
          />
          <Campo
            rotulo="Scrapling — binário (scraping profundo)"
            valor={config.extratores.scrapling_cli}
            onChange={(v) => atualizar((c) => { c.extratores.scrapling_cli = v; })}
            placeholder="Caminho do CLI Scrapling"
          />
        </Accordion>
        <Accordion titulo="Timeouts de segurança (segundos)" icone="fas fa-clock">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <CampoNum
              rotulo="Extrator Google Maps"
              valor={config.extratores.timeout_maps_segundos ?? 300}
              onChange={(v) => atualizar((c) => { c.extratores.timeout_maps_segundos = v; })}
            />
            <CampoNum
              rotulo="Extrator Instagram"
              valor={config.extratores.timeout_instagram_segundos ?? 120}
              onChange={(v) => atualizar((c) => { c.extratores.timeout_instagram_segundos = v; })}
            />
          </div>
          <p className="text-[11px] text-gray-400">
            Tempo máximo de execução dos scrapers reais. Ao estourar, a extração falha com mensagem
            clara (HTTP 500) e nada é salvo.
          </p>
        </Accordion>
      </Cartao>

      {/* OpenOutreach + pipecat */}
      <Cartao titulo="Agentes — integrações" icone="fas fa-robot">
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <Campo
            rotulo="OpenOutreach — URL"
            valor={config.integracoes.openoutreach.url}
            onChange={(v) => atualizar((c) => { c.integracoes.openoutreach.url = v; })}
            placeholder="http://localhost:9090"
          />
          <label className="flex items-center gap-2 text-sm text-gray-600 bg-indigo-50 border border-indigo-100 rounded-lg px-3 py-2.5 cursor-pointer h-fit mt-5">
            <input
              type="checkbox"
              checked={config.integracoes.openoutreach.enabled}
              onChange={(e) => atualizar((c) => { c.integracoes.openoutreach.enabled = e.target.checked; })}
              className="w-4 h-4 accent-indigo-500"
            />
            OpenOutreach ativo
          </label>
        </div>
        <Campo
          rotulo="pipecat — URL (atendimento por voz)"
          valor={config.integracoes.pipecat.url}
          onChange={(v) => atualizar((c) => { c.integracoes.pipecat.url = v; })}
          placeholder="http://localhost:5000"
        />
      </Cartao>

      {/* WhatsApp — gateway local */}
      <Cartao titulo="WhatsApp — gateway (OpenWA/WAHA)" icone="fab fa-whatsapp">
        <label className="flex items-center gap-2 text-sm text-gray-600 bg-green-50 border border-green-200 rounded-lg px-3 py-2.5 cursor-pointer">
          <input
            type="checkbox"
            checked={config.integracoes.whatsapp.enabled}
            onChange={(e) => atualizar((c) => { c.integracoes.whatsapp.enabled = e.target.checked; })}
            className="w-4 h-4 accent-green-500"
          />
          Usar gateway real (sem esta opção, os disparos são simulados)
        </label>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label className="block text-xs font-medium text-gray-500 mb-1">Tipo de gateway</label>
            <select
              value={config.integracoes.whatsapp.gateway_type}
              onChange={(e) => atualizar((c) => { c.integracoes.whatsapp.gateway_type = e.target.value; })}
              className="w-full px-3 py-2 text-sm border border-gray-200 rounded-lg focus:ring-2 focus:ring-indigo-400 outline-none"
            >
              <option value="openwa">OpenWA (padrão)</option>
              <option value="waha">WAHA</option>
            </select>
          </div>
          <CampoSecreto
            rotulo="API Key do gateway"
            configurado={!!config.integracoes.whatsapp.api_key_configurado}
            onChange={(v) => atualizar((c) => { c.integracoes.whatsapp.api_key = v; })}
          />
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <Campo
            rotulo="URL do gateway"
            valor={config.integracoes.whatsapp.gateway_url}
            onChange={(v) => atualizar((c) => { c.integracoes.whatsapp.gateway_url = v; })}
            placeholder="http://127.0.0.1:2785"
          />
          <Campo
            rotulo="ID da sessão"
            valor={config.integracoes.whatsapp.session_id}
            onChange={(v) => atualizar((c) => { c.integracoes.whatsapp.session_id = v; })}
            placeholder="default"
          />
        </div>
      </Cartao>

      {/* Perfil */}
      <Cartao titulo="Perfil e licença" icone="fas fa-user">
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <Campo rotulo="Seu nome" valor={config.perfil.nome} onChange={(v) => atualizar((c) => { c.perfil.nome = v; })} />
          <Campo rotulo="Expira em" valor={config.perfil.licenca.expira_em} onChange={(v) => atualizar((c) => { c.perfil.licenca.expira_em = v; })} />
          <CampoNum
            rotulo="Dias restantes (vazio = infinito)"
            valor={config.perfil.licenca.restam_dias ?? 0}
            onChange={(v) => atualizar((c) => { c.perfil.licenca.restam_dias = v > 0 ? v : null; })}
          />
        </div>
      </Cartao>

      {/* Salvar — botão grande (Fitts) */}
      <div className="flex justify-end">
        <button
          onClick={salvar}
          disabled={salvando}
          className="px-8 py-3 text-sm font-medium text-white bg-gradient-to-r from-indigo-500 to-purple-500 rounded-lg hover:opacity-90 transition disabled:opacity-60 shadow-sm"
        >
          <i className={cn('fas fa-save mr-2', salvando && 'fa-spin')} />
          {salvando ? 'Salvando...' : 'Salvar configurações'}
        </button>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Sub-componentes
// ---------------------------------------------------------------------------

function Cartao({ titulo, icone, children }: { titulo: string; icone: string; children: React.ReactNode }) {
  return (
    <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-6 space-y-4">
      <h3 className="text-sm font-semibold text-gray-800 flex items-center gap-2">
        <i className={cn(icone, 'text-indigo-400')} /> {titulo}
      </h3>
      {children}
    </div>
  );
}

function Campo({
  rotulo,
  valor,
  onChange,
  placeholder,
  tipo = 'text',
}: {
  rotulo: string;
  valor: string;
  onChange: (valor: string) => void;
  placeholder?: string;
  tipo?: string;
}) {
  return (
    <div>
      <label className="block text-xs font-medium text-gray-500 mb-1">{rotulo}</label>
      <input
        type={tipo}
        value={valor}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        className="w-full px-3 py-2 text-sm border border-gray-200 rounded-lg focus:ring-2 focus:ring-indigo-400 outline-none"
      />
    </div>
  );
}

function CampoNum({ rotulo, valor, onChange }: { rotulo: string; valor: number; onChange: (valor: number) => void }) {
  return (
    <div>
      <label className="block text-xs font-medium text-gray-500 mb-1">{rotulo}</label>
      <input
        type="number"
        value={valor ?? 0}
        onChange={(e) => onChange(Number(e.target.value) || 0)}
        className="w-full px-3 py-2 text-sm border border-gray-200 rounded-lg focus:ring-2 focus:ring-indigo-400 outline-none"
      />
    </div>
  );
}

function CampoSecreto({
  rotulo,
  configurado,
  onChange,
}: {
  rotulo: string;
  configurado: boolean;
  onChange: (valor: string) => void;
}) {
  // von Restorff + prevenção de erros: alternar visibilidade da chave sem
  // precisar apagar/redigitar — olho sempre visível ao lado do campo.
  const [visivel, setVisivel] = useState(false);
  return (
    <div>
      <label className="block text-xs font-medium text-gray-500 mb-1">
        {rotulo} {configurado && <span className="text-green-600">• configurado</span>}
      </label>
      <div className="relative">
        <input
          type={visivel ? 'text' : 'password'}
          onChange={(e) => onChange(e.target.value)}
          placeholder={configurado ? '•••••••• (deixe vazio para manter)' : 'cole a chave aqui'}
          className="w-full px-3 py-2 pr-10 text-sm border border-gray-200 rounded-lg focus:ring-2 focus:ring-indigo-400 outline-none"
        />
        <button
          type="button"
          onClick={() => setVisivel((v) => !v)}
          title={visivel ? 'Ocultar chave' : 'Mostrar chave'}
          aria-label={visivel ? 'Ocultar chave' : 'Mostrar chave'}
          className="absolute inset-y-0 right-0 px-3 text-gray-400 hover:text-indigo-600 transition"
        >
          <i className={visivel ? 'fas fa-eye-slash' : 'fas fa-eye'} />
        </button>
      </div>
    </div>
  );
}

function AreaTexto({
  rotulo,
  valor,
  onChange,
  linhas = 3,
}: {
  rotulo: string;
  valor: string;
  onChange: (valor: string) => void;
  linhas?: number;
}) {
  return (
    <div>
      <label className="block text-xs font-medium text-gray-500 mb-1">{rotulo}</label>
      <textarea
        value={valor}
        onChange={(e) => onChange(e.target.value)}
        rows={linhas}
        className="w-full px-3 py-2 text-xs font-mono border border-gray-200 rounded-lg focus:ring-2 focus:ring-indigo-400 outline-none"
      />
    </div>
  );
}

function StatusFerramenta({ rotulo, instalado }: { rotulo: string; instalado: boolean }) {
  // Status automático vindo da API (von Restorff: verde/vermelho direto).
  return (
    <div
      className={cn(
        'flex items-center gap-2 rounded-lg border px-3 py-2 text-sm',
        instalado ? 'border-green-200 bg-green-50 text-green-700' : 'border-red-200 bg-red-50 text-red-700',
      )}
    >
      <i className={instalado ? 'fas fa-circle-check' : 'fas fa-circle-xmark'} />
      <span>
        {rotulo}: {instalado ? 'Instalado' : 'Não instalado'}
      </span>
    </div>
  );
}

function AcaoTestar({ rotulo, onClick, carregando }: { rotulo: string; onClick: () => void; carregando: boolean }) {
  return (
    <button
      onClick={onClick}
      disabled={carregando}
      className="text-xs text-indigo-600 hover:text-indigo-800 font-medium disabled:opacity-50"
    >
      <i className={cn('fas fa-vial-circle-check mr-1', carregando && 'fa-spin')} /> {rotulo}
    </button>
  );
}
