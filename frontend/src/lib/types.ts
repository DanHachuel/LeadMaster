// Tipos compartilhados entre frontend e backend (ver backend/services/*.py).

export type Etapa = 'leads' | 'em_contato' | 'proposta' | 'fechado';
export const ETAPAS: Etapa[] = ['leads', 'em_contato', 'proposta', 'fechado'];

export const ETAPA_LABEL: Record<Etapa, string> = {
  leads: 'Novos Leads',
  em_contato: 'Em Contato',
  proposta: 'Proposta',
  fechado: 'Fechado',
};

export interface Lead {
  id: string;
  nome: string;
  telefone: string;
  email: string;
  fonte: string;
  etapa: Etapa;
  cnpj?: string;
  empresa?: string;
  endereco?: string;
  cidade?: string;
  observacoes?: string;
  score?: number;
  tags: string[];
  extras?: Record<string, unknown>;
  resumo_ia?: string;
  criado_em: string;
  atualizado_em: string;
}

export type StatusCampanha = 'rascunho' | 'em_andamento' | 'pausada' | 'concluida' | 'erro';

export interface EventoCampanha {
  lead_id: string;
  status: 'enviado' | 'erro';
  mensagem: string;
  momento: string;
}

export interface Campanha {
  id: string;
  nome: string;
  canal: 'texto' | 'audio';
  template: string;
  lead_ids: string[];
  status: StatusCampanha;
  total: number;
  enviadas: number;
  erros: number;
  criado_em: string;
  iniciada_em?: string;
  concluida_em?: string;
  eventos: EventoCampanha[];
}

export interface Cadencia {
  id: string;
  nome: string;
  etapa_gatilho: string;
  dias_espera: number;
  acao: string;
  ativo: boolean;
  criado_em?: string;
  atualizado_em?: string;
  ultimas_execucoes?: { lead_id: string; lead_nome?: string; acao: string; descricao: string; executada_em: string }[];
}

export interface SugestaoCrm {
  lead_id: string;
  lead_nome: string;
  de: Etapa;
  para: Etapa;
  confianca: number;
  motivo: string;
}

export interface Conexao {
  geral: boolean;
  llm: boolean;
  openoutreach: boolean;
}

export interface Metricas {
  conexao: Conexao;
  taxa_entrega: number;
  taxa_erro: number;
  total_enviadas: number;
  total_erros: number;
  leads_total: number;
  leads_por_etapa: Record<Etapa, number>;
  campanhas: { enviadas: number; erros: number; total: number };
  perfil: { nome: string; licenca: { ativa: boolean; expira_em: string; restam_dias: number | null } };
}

export interface AppConfig {
  perfil: { nome: string; licenca: { ativa: boolean; expira_em: string; restam_dias: number | null } };
  llm: { provedor: string; base_url: string; api_key: string; api_key_configurado?: boolean; modelo: string };
  integracoes: {
    openoutreach: { url: string; enabled: boolean; send_path: string };
    pipecat: { url: string };
    whatsapp: {
      gateway_type: string;
      gateway_url: string;
      api_key: string;
      api_key_configurado?: boolean;
      session_id: string;
      enabled: boolean;
    };
  };
  extratores: {
    google_maps_cli: string;
    google_maps_args: string;
    igmapper_cli: string;
    igmapper_args: string;
    scrapling_cli: string;
    cnpj_api_url: string;
    cnpj_provedor_busca: string;
    timeout_maps_segundos?: number;
    timeout_instagram_segundos?: number;
  };
  agentes: {
    disparo: { templates: { texto: string; audio: string }; minha_empresa: string; delay_entre_envios_segundos: number };
    atendimento: { modo: string };
  };
  webhook: { url: string; eventos: string[] };
}

export interface ResultadoExtracao {
  leads: Partial<Lead>[];
  comando?: string;
  provedor?: string;
}

export interface ScrapersStatus {
  maps: boolean;
  instagram: boolean;
  caminhos: { maps: string };
  bin_dir: string;
  aviso?: string;
  atualizado?: boolean;
}

export interface RelatorioResumo {
  campanhas: number;
  enviadas: number;
  erros: number;
  taxa_sucesso: number;
  ativas: number;
  concluidas: number;
}

export interface RelatorioCampanha {
  id: string;
  nome: string;
  status: string;
  enviadas: number;
  erros: number;
  total: number;
  iniciada_em?: string | null;
  concluida_em?: string | null;
  criado_em?: string | null;
}

export interface RelatorioDia {
  dia: string;
  enviadas: number;
  erros: number;
}

export interface Relatorios {
  resumo: RelatorioResumo;
  por_campanha: RelatorioCampanha[];
  por_dia: RelatorioDia[];
}
