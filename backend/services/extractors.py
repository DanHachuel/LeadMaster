"""Extratores de leads: Google Maps, Instagram e CNPJ.

Princípios:
- Nenhuma extração importa automaticamente: o frontend pré-visualiza e o
  usuário confirma a importação.
- Toda integração externa falha graciosamente com instruções acionáveis.
- Os comandos de CLI usam templates de argumentos configuráveis, porque as
  flags dos projetos upstream podem variar entre versões.
"""

import csv
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import httpx

from . import flags as proc_flags
from . import storage
from . import tools


class ExtratorNaoConfigurado(Exception):
    pass


class ExtratorErro(Exception):
    pass


def _conf() -> dict:
    return storage.get_config()["extratores"]


def scraper_maps_disponivel() -> bool:
    """Há binário REAL do Maps? (config customizado ou o instalado automático)."""
    conf = _conf()
    cli = (conf.get("google_maps_cli") or "").strip() or str(tools.caminho_bin_maps())
    return bool(cli) and Path(cli).exists()


def scraper_instagram_disponivel() -> bool:
    """Há extrator REAL de Instagram? (CLI customizada ou biblioteca igmapper)."""
    conf = _conf()
    cli = (conf.get("igmapper_cli") or "").strip()
    if cli:
        return Path(cli).exists()
    return tools.igmapper_instalado()


def _timeout_extrator(chave: str, padrao: int) -> int:
    """Timeout de segurança configurável por extrator (Ferramentas → Extratores)."""
    try:
        return max(5, int(_conf().get(chave, padrao)))
    except (TypeError, ValueError):
        return padrao


def _novo_lead_parcial() -> dict:
    return {"tags": [], "observacoes": "", "score": 50}


# ---------------------------------------------------------------------------
# Google Maps (gosom/google-maps-scraper via CLI)
# ---------------------------------------------------------------------------

def extrair_google_maps(palavra_chave: str, localizacao: str, max_resultados: int = 100) -> dict:
    conf = _conf()
    # Padrão: binário instalado automaticamente em <home>/.runtime/bin pelo
    # `install` (ou por Ferramentas → "Baixar Ferramentas Agora"). O caminho
    # do config sobrescreve (versão customizada do usuário) — fallback.
    cli = (conf.get("google_maps_cli") or "").strip() or str(tools.caminho_bin_maps())
    if not cli or not Path(cli).exists():
        raise ExtratorNaoConfigurado(
            "Google Maps Scraper não encontrado. Rode o comando install (ou Ferramentas → "
            "Extratores → \"Baixar Ferramentas Agora\") para instalá-lo automaticamente."
        )
    with tempfile.TemporaryDirectory(prefix="leadmaster-maps-") as tmp:
        outdir = Path(tmp)
        args_template = conf.get(
            "google_maps_args",
            '--kw "{palavra_chave}" --loc "{localizacao}" --lang pt --email --max {max_resultados} --outdir "{outdir}"',
        )
        cmd = [cli] + _formatar_args(
            args_template,
            palavra_chave=palavra_chave,
            localizacao=localizacao,
            max_resultados=max_resultados,
            outdir=str(outdir),
        )
        try:
            resultado = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=_timeout_extrator("timeout_maps_segundos", 300),
                shell=False,
                creationflags=proc_flags.creationflags(),
            )
        except subprocess.TimeoutExpired as e:
            raise ExtratorErro(
                f"Timeout na extração do Google Maps após {_timeout_extrator('timeout_maps_segundos', 300)}s. "
                "Aumente o timeout em Ferramentas → Extratores ou reduza a quantidade de resultados."
            ) from e
        except FileNotFoundError as e:
            raise ExtratorNaoConfigurado(f"Não foi possível executar o CLI do Google Maps Scraper: {e}") from e
        if resultado.returncode != 0:
            raise ExtratorErro(
                f"Google Maps Scraper terminou com código {resultado.returncode}: {resultado.stderr[-400:]}. "
                "Confira as flags do template em Ferramentas → Extratores."
            )
        leads = _parse_resultados_diretorio(outdir, fonte="Google Maps")
    return {"leads": leads, "comando": " ".join(cmd[:4]) + " ..."}


# ---------------------------------------------------------------------------
# Instagram (lucasoal/igmapper via CLI)
# ---------------------------------------------------------------------------

def extrair_instagram(profile_url: str, limit: int = 10) -> dict:
    conf = _conf()
    # CLI customizada (campo avançado do config) tem prioridade; vazio = padrão.
    cli = (conf.get("igmapper_cli") or "").strip()
    if cli and Path(cli).exists():
        with tempfile.TemporaryDirectory(prefix="leadmaster-ig-") as tmp:
            outdir = Path(tmp)
            args_template = conf.get("igmapper_args", "--profile {url} --limit {limit} --outdir {outdir}")
            cmd = [cli] + _formatar_args(
                args_template,
                url=profile_url,
                limit=max(1, int(limit or 10)),
                outdir=str(outdir),
            )
            try:
                resultado = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=_timeout_extrator("timeout_instagram_segundos", 120),
                    shell=False,
                    creationflags=proc_flags.creationflags(),
                )
            except subprocess.TimeoutExpired as e:
                raise ExtratorErro(
                    f"Timeout na extração do Instagram após {_timeout_extrator('timeout_instagram_segundos', 120)}s. "
                    "Aumente o timeout em Ferramentas → Extratores."
                ) from e
            except FileNotFoundError as e:
                raise ExtratorNaoConfigurado(f"Não foi possível executar o igmapper: {e}") from e
            if resultado.returncode != 0:
                raise ExtratorErro(f"igmapper terminou com código {resultado.returncode}: {resultado.stderr[-400:]}")
            leads = _parse_resultados_diretorio(outdir, fonte="Instagram")
        if not leads:
            raise ExtratorErro(
                "igmapper rodou mas não retornou dados reconhecíveis. Confira o formato de saída "
                "(esperado CSV/JSON com username, full_name, followers, phone, email)."
            )
        return {"leads": leads, "comando": " ".join(cmd[:4]) + " ..."}
    # Padrão: biblioteca igmapper (pip) via runner no mesmo interpretador.
    return extrair_instagram_biblioteca(profile_url, limit)


def extrair_instagram_biblioteca(profile_url: str, limit: int = 10) -> dict:
    """Extração real via biblioteca igmapper (instalada pelo `install`)."""
    with tempfile.TemporaryDirectory(prefix="leadmaster-ig-") as tmp:
        outdir = Path(tmp)
        backend_dir = Path(__file__).resolve().parent.parent
        cmd = [
            sys.executable,
            "-m",
            "services.instagram_runner",
            "--url",
            profile_url,
            "--limit",
            str(max(1, int(limit or 10))),
            "--outdir",
            str(outdir),
        ]
        try:
            resultado = subprocess.run(
                cmd,
                cwd=str(backend_dir),
                capture_output=True,
                text=True,
                timeout=_timeout_extrator("timeout_instagram_segundos", 120),
                shell=False,
                creationflags=proc_flags.creationflags(),
            )
        except subprocess.TimeoutExpired as e:
            raise ExtratorErro(
                f"Timeout na extração do Instagram após {_timeout_extrator('timeout_instagram_segundos', 120)}s. "
                "Aumente o timeout em Ferramentas → Extratores."
            ) from e
        except FileNotFoundError as e:
            raise ExtratorNaoConfigurado(f"Não foi possível executar o interpretador Python: {e}") from e
        if resultado.returncode != 0:
            raise ExtratorErro(f"Extração do Instagram falhou: {(resultado.stderr or '').strip()[-400:]}")
        leads = _parse_resultados_diretorio(outdir, fonte="Instagram")
    if not leads:
        raise ExtratorErro(
            "O igmapper rodou mas não retornou leads reconhecíveis para este perfil. "
            "Perfis privados ou bloqueados retornam vazio."
        )
    return {"leads": leads, "comando": " ".join(cmd[:4]) + " ..."}


# ---------------------------------------------------------------------------
# CNPJ — consulta direta (BrasilAPI) e busca por CNAE/UF (provedor configurável)
# ---------------------------------------------------------------------------

# Placeholder do provedor de busca: enquanto a URL em Ferramentas → Extratores
# for este valor, o extrator trabalha em modo MOCK (até 100 empresas fictícias) —
# estabilidade e anti-bloqueio nesta fase. URL diferente = provedor real.
CNPJ_PROVEDOR_PADRAO = "https://api.opencnpj.org"
CNPJ_API_PADRAO = "https://brasilapi.com.br/api/cnpj/v1"


def _so_digitos(texto: str) -> str:
    return "".join(c for c in texto or "" if c.isdigit())


def consulta_cnpj(cnpj: str) -> dict:
    cnpj = _so_digitos(cnpj)
    if len(cnpj) != 14:
        raise ExtratorErro("CNPJ inválido: use 14 dígitos (com ou sem pontuação).")
    base = (_conf().get("cnpj_api_url") or CNPJ_API_PADRAO).rstrip("/")
    url = f"{base}/{cnpj}"
    try:
        r = httpx.get(url, timeout=30)
    except httpx.HTTPError as e:
        raise ExtratorErro(f"Falha ao consultar a API de CNPJ ({base}): {e}") from e
    if r.status_code == 404:
        raise ExtratorErro("CNPJ não encontrado na API consultada.")
    if r.status_code >= 400:
        raise ExtratorErro(f"API de CNPJ ({base}) respondeu HTTP {r.status_code}: {r.text[:200]}")
    d = r.json()
    endereco = " ".join(
        p
        for p in [
            d.get("logradouro"),
            d.get("numero"),
            d.get("bairro"),
        ]
        if p
    )
    lead = _novo_lead_parcial()
    lead.update(
        {
            "nome": d.get("razao_social") or d.get("nome_fantasia") or "",
            "empresa": d.get("nome_fantasia") or d.get("razao_social") or "",
            "cnpj": cnpj,
            "telefone": d.get("ddd_telefone_1") or "",
            "endereco": endereco,
            "cidade": f"{d.get('municipio', '')}/{d.get('uf', '')}",
            "email": "",
            "fonte": "CNPJ",
            "etapa": "leads",
        }
    )
    lead["score"] = 55
    return lead


def buscar_cnpj_cnae(cnae: str, uf: str, quantidade: int = 20) -> dict:
    """Busca empresas por CNAE + UF no provedor configurável (padrão: OpenCNPJ).

    O formato pode variar; o parser é tolerante (aceita lista, {"results": ...},
    {"data": ...} e vários nomes de campos).
    """
    conf = _conf()
    base = (conf.get("cnpj_provedor_busca") or CNPJ_PROVEDOR_PADRAO).rstrip("/")
    params = {"cnae": _so_digitos(cnae), "uf": uf.strip().upper(), "quantidade": str(max(1, min(quantidade, 100)))}
    try:
        r = httpx.get(base, params=params, timeout=60)
    except httpx.HTTPError as e:
        raise ExtratorErro(
            f"Falha ao consultar o provedor de busca ({base}): {e}. "
            "Verifique a URL do provedor em Ferramentas → Extratores."
        ) from e
    if r.status_code >= 400:
        raise ExtratorErro(
            f"Provedor de busca ({base}) respondeu HTTP {r.status_code}: {r.text[:200]}. "
            "O provedor é configurável em Ferramentas → Extratores."
        )
    try:
        corpo = r.json()
    except ValueError:
        raise ExtratorErro(f"Provedor de busca devolveu resposta não-JSON: {r.text[:200]}")
    itens = []
    if isinstance(corpo, list):
        itens = corpo
    elif isinstance(corpo, dict):
        itens = corpo.get("results") or corpo.get("data") or corpo.get("items") or []
    leads = []
    for item in itens[:quantidade]:
        if not isinstance(item, dict):
            continue
        lead = _novo_lead_parcial()
        lead.update(
            {
                "nome": _primeiro(item, "razao_social", "nome", "razaoSocial", "company_name"),
                "empresa": _primeiro(item, "nome_fantasia", "fantasia", "nomeFantasia", "trade_name") or "",
                "cnpj": _so_digitos(_primeiro(item, "cnpj", "cnpj_raiz", "document")),
                "telefone": _primeiro(item, "telefone", "phone", "ddd_telefone_1") or "",
                "email": _primeiro(item, "email", "contact_email") or "",
                "cidade": f"{_primeiro(item, 'municipio', 'city', 'municipio') or ''}/{_primeiro(item, 'uf', 'state', 'uf') or ''}",
                "fonte": "CNPJ",
                "etapa": "leads",
            }
        )
        lead["score"] = 45
        leads.append(lead)
    return {"leads": leads, "provedor": base}


# ---------------------------------------------------------------------------
# CNPJ — mock para teste inicial (empresas fictícias por CNAE/UF)
# ---------------------------------------------------------------------------

_FANTASIAS_MOCK = [
    "Tecno", "Solar", "Sabores", "Constrular", "Saúde Viva",
    "Agro Forte", "Moda Urbana", "Log Mais", "Clean House", "InfoSul",
]

_SUFIXOS_MOCK = ["Ltda", "Serviços", "Comércio", "Indústria", "Tech", "Soluções"]

_PORTES_MOCK = ["ME", "EPP", "Médio", "Grande"]

_CIDADES_MOCK = ["São Paulo", "Campinas", "Santos", "Ribeirão Preto", "Sorocaba", "São José dos Campos"]


def gerar_mock_cnpj(cnae: str, uf: str, limit: int = 10) -> list:
    """Gera até 100 empresas fictícias (leads B2B) por CNAE + UF para teste.

    Usado enquanto o provedor de busca por CNAE não estiver configurado com uma
    URL real em Ferramentas → Extratores — evita bloqueios e garante
    estabilidade nesta fase. Com provedor real configurado, `buscar_cnpj_cnae`
    é usada no lugar (degradação graciosa para mock em falha/rate-limit).
    O teto de 100 evita travar o servidor se o usuário pedir 1.000.000.
    """
    quantidade = max(5, min(int(limit or 10), 100))
    uf = (uf or "SP").strip().upper()[:2]
    cnae_limpo = _so_digitos(cnae)
    cnae_fmt = (cnae or "").strip() or (f"{cnae_limpo[:4]}-{cnae_limpo[4:5]}/{cnae_limpo[5:]}" if cnae_limpo else "6201-5/00")
    leads = []
    for i in range(quantidade):
        fantasia = f"{_FANTASIAS_MOCK[i % len(_FANTASIAS_MOCK)]} {_SUFIXOS_MOCK[i % len(_SUFIXOS_MOCK)]}"
        raiz = 10_000_000 + i * 1_373
        ordem = f"{raiz:08d}0001{10 + (i % 90):02d}"
        cnpj = f"{ordem[:2]}.{ordem[2:5]}.{ordem[5:8]}/{ordem[8:12]}-{ordem[12:]}"
        ddd = 11 + (i * 7) % 88
        capital = round(50_000 + i * 137_500, -3)
        leads.append(
            {
                "nome": fantasia,
                "empresa": fantasia,
                "cnpj": cnpj,
                "telefone": f"({ddd}) 3{2000 + i:04d}-{3000 + i:04d}",
                "email": f"contato@{fantasia.split()[0].lower()}{i + 1}.com.br",
                "endereco": f"Avenida Central, {100 + i * 13} - Centro",
                "cidade": f"{_CIDADES_MOCK[i % len(_CIDADES_MOCK)]}/{uf}",
                "fonte": "CNPJ",
                "etapa": "leads",
                "score": 45 + (i * 5) % 45,
                "tags": ["cnpj", "b2b"],
                "extras": {
                    "porte": _PORTES_MOCK[i % len(_PORTES_MOCK)],
                    "capital_social": capital,
                    "cnae": cnae_fmt,
                    "municipio": _CIDADES_MOCK[i % len(_CIDADES_MOCK)],
                    "uf": uf,
                },
            }
        )
    return leads


def enriquecer_com_site(website: str) -> dict:
    """Scraping profundo de contatos no site da empresa, via Scrapling (opcional)."""
    conf = _conf()
    cli = conf.get("scrapling_cli", "")
    if not cli or not Path(cli).exists():
        raise ExtratorNaoConfigurado(
            "Scrapling não configurado. Instale https://github.com/D4Vinci/Scrapling "
            "e informe o caminho em Ferramentas → Extratores."
        )
    try:
        resultado = subprocess.run(
            [cli, "extract", website],
            capture_output=True,
            text=True,
            timeout=300,
            shell=False,
            creationflags=proc_flags.creationflags(),
        )
    except FileNotFoundError as e:
        raise ExtratorNaoConfigurado(f"Não foi possível executar o Scrapling: {e}") from e
    if resultado.returncode != 0:
        raise ExtratorErro(f"Scrapling falhou: {resultado.stderr[-400:]}")
    return {"saidas": resultado.stdout[-2000:]}


# ---------------------------------------------------------------------------
# Google Maps — mock para teste inicial (anti-bloqueio de IP)
# ---------------------------------------------------------------------------

_NOMES_MOCK = [
    "Bella Massa", "Sabor & Cia", "Cantinho da Esquina", "Estrela do Bairro",
    "Ponto Certo", "Casa Nova", "Primeira Opção", "Rei do Sabor", "Vila Feliz",
    "Coracao Paulista",
]

_PREFIXOS_MOCK = ["Pizzaria", "Restaurante", "Lanches", "Comida", "Marmitaria"]


def gerar_mock_maps(keyword: str, location: str, limit: int = 10) -> list:
    """Gera até 100 leads fictícios do Google Maps para teste inicial.

    Usado quando o scraper real (gosom/google-maps-scraper) não está configurado
    — evita bloqueios de IP nos primeiros testes. Quando o CLI está configurado,
    `extrair_google_maps` (com flags de isolamento) é usada no lugar.
    O teto de 100 evita travar o servidor se o usuário pedir 1.000.000.
    """
    quantidade = max(5, min(int(limit or 10), 100))
    leads = []
    for i in range(quantidade):
        primeiro = _NOMES_MOCK[i % len(_NOMES_MOCK)]
        prefixo = _PREFIXOS_MOCK[i % len(_PREFIXOS_MOCK)]
        nome = f"{prefixo} {primeiro}"
        ddd = 11 + (i * 3) % 88
        telefone = f"({ddd}) 9{1000 + i:04d}-{4000 + i:04d}"
        slug = primeiro.lower().replace(" ", "").replace("&", "e")
        leads.append(
            {
                "nome": nome,
                "telefone": telefone,
                "email": f"contato@{slug}{i + 1}.com.br",
                "fonte": "Google Maps",
                "etapa": "leads",
                "empresa": nome,
                "endereco": f"Rua das Palmeiras, {100 + i * 7} - Centro",
                "cidade": location,
                "score": 45 + (i * 5) % 40,
                "tags": ["google-maps"],
                "extras": {"avaliacao": round(4.2 + (i % 8) * 0.1, 1), "qtd_avaliacoes": 30 + i * 9},
            }
        )
    return leads


# ---------------------------------------------------------------------------
# Instagram — mock para teste inicial (anti-bloqueio de conta)
# ---------------------------------------------------------------------------

_HANDLES_MOCK = [
    "ju.moreira", "rafa.santos", "carol.dias", "pedro.lima", "bia.rocha",
    "thi.alves", "fer.mendes", "lu.gabriel", "nai.barbosa", "vi.carvalho",
]

_PRIMEIROS_MOCK = ["Juliana", "Rafael", "Carolina", "Pedro", "Beatriz", "Thiago", "Fernanda", "Lucas", "Naiane", "Vitor"]


def gerar_mock_instagram(profile_url: str, limit: int = 10) -> list:
    """Gera até 100 leads fictícios de seguidores do Instagram para teste.

    Usado quando o igmapper (lucasoal/igmapper) não está configurado — evita
    bloqueios de conta nos primeiros testes. Com o CLI configurado em
    Ferramentas, `extrair_instagram` (com flags de isolamento) é usada no lugar.
    O teto de 100 evita travar o servidor se o usuário pedir 1.000.000.
    """
    quantidade = max(5, min(int(limit or 10), 100))
    perfil = (profile_url or "").rstrip("/").split("/")[-1] or "perfil"
    leads = []
    for i in range(quantidade):
        handle = _HANDLES_MOCK[i % len(_HANDLES_MOCK)]
        nome = f"{_PRIMEIROS_MOCK[i % len(_PRIMEIROS_MOCK)]} Seguidores {i + 1:02d}"
        ddd = 21 + (i * 5) % 79
        telefone = f"({ddd}) 9{2000 + i:04d}-{5000 + i:04d}"
        leads.append(
            {
                "nome": nome,
                "telefone": telefone,
                "email": f"{handle}{i + 1}@gmail.com",
                "fonte": "Instagram",
                "etapa": "leads",
                "empresa": nome,
                "cidade": "São Paulo/SP",
                "score": 40 + (i * 6) % 40,
                "tags": ["instagram"],
                "extras": {
                    "username": handle,
                    "perfil_origem": perfil,
                    "seguidores": 800 + i * 137,
                    "bio": f"seguidor de @{perfil}",
                },
            }
        )
    return leads


# ---------------------------------------------------------------------------
# Utilitários de parsing tolerante
# ---------------------------------------------------------------------------

def _primeiro(d: dict, *chaves: str):
    for chave in chaves:
        if d.get(chave):
            return d[chave]
    return ""


def _formatar_args(template: str, **valores: str) -> list[str]:
    """Converte '--kw "a b" --n 5' em ['--kw', 'a b', '--n', '5'] respeitando aspas."""
    texto = template.format(**valores)
    partes, atual, aspas = [], "", None
    for ch in texto:
        if ch in "\"'":
            aspas = None if aspas == ch else ch
            continue
        if ch == " " and not aspas:
            if atual:
                partes.append(atual)
            atual = ""
        else:
            atual += ch
    if atual:
        partes.append(atual)
    return partes


def _mapear_linha(linha: dict, fonte: str) -> dict:
    lead = _novo_lead_parcial()
    nome = _primeiro(linha, "nome", "name", "title", "razao_social", "full_name", "username")
    lead.update(
        {
            "nome": nome or "Sem nome",
            "telefone": _primeiro(linha, "telefone", "phone", "phone_number", "public_phone", "ddd_telefone_1"),
            "email": _primeiro(linha, "email", "email_address", "business_email"),
            "empresa": _primeiro(linha, "empresa", "company", "site_name", "nome_fantasia"),
            "endereco": _primeiro(linha, "endereco", "address", "full_address", "street"),
            "cidade": _primeiro(linha, "cidade", "city", "locality"),
            "site": _primeiro(linha, "site", "website", "web_site"),
            "fonte": fonte,
            "etapa": "leads",
        }
    )
    extras = {}
    if _primeiro(linha, "rating", "nota"):
        extras["avaliacao"] = linha.get("rating") or linha.get("nota")
    if _primeiro(linha, "reviews", "avaliacoes"):
        extras["qtd_avaliacoes"] = linha.get("reviews") or linha.get("avaliacoes")
    if _primeiro(linha, "followers", "seguidores"):
        extras["seguidores"] = linha.get("followers") or linha.get("seguidores")
    if _primeiro(linha, "biography", "bio"):
        extras["bio"] = (linha.get("biography") or linha.get("bio"))[:200]
    lead["extras"] = extras
    lead["score"] = 40 + (10 if lead["telefone"] else 0) + (10 if lead["email"] else 0)
    return lead


def _parse_resultados_diretorio(outdir: Path, fonte: str) -> list:
    leads = []
    for arquivo in sorted(outdir.iterdir()):
        if arquivo.suffix.lower() == ".csv":
            with arquivo.open(encoding="utf-8-sig", newline="") as fh:
                for linha in csv.DictReader(fh):
                    lead = _mapear_linha(linha, fonte)
                    if lead["nome"] != "Sem nome":
                        leads.append(lead)
        elif arquivo.suffix.lower() == ".json":
            try:
                dados = json.loads(arquivo.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                continue
            itens = dados if isinstance(dados, list) else [dados]
            for item in itens:
                if isinstance(item, dict):
                    lead = _mapear_linha(item, fonte)
                    if lead["nome"] != "Sem nome":
                        leads.append(lead)
    # dedup por telefone/email
    vistos, unicos = set(), []
    for lead in leads:
        chave = (lead.get("telefone") or "", (lead.get("email") or "").lower())
        if chave[0] and chave[0] in vistos:
            continue
        if chave[1] and chave[1] in vistos:
            continue
        vistos.add(chave[0])
        vistos.add(chave[1])
        unicos.append(lead)
    return unicos
