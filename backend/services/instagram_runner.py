"""Runner do extrator de Instagram via biblioteca igmapper (pip).

A `igmapper` (lucasoal/igmapper) é uma **biblioteca Python** — não possui CLI.
Este runner é invocado pelo backend (`services/extractors.py`) como módulo, no
mesmo interpretador:

    python -m services.instagram_runner --url <perfil> --limit N --outdir <dir>

Estratégia (a biblioteca não lista seguidores): importa o próprio perfil como
lead e, em seguida, os autores dos comentários dos posts recentes do feed —
a audiência que engaja — até o limite pedido.

Saída: `<outdir>/instagram_leads.json` no formato de `_mapear_linha`.
Falhas (biblioteca ausente, perfil privado/inexistente, bloqueio) são
impressas em stderr com código ≠ 0 — nunca silêncio, nunca sucesso falso.
"""

import argparse
import json
import sys
from pathlib import Path


def _username_da_url(url: str) -> str:
    alvo = (url or "").strip().rstrip("/")
    if "instagram.com" not in alvo:
        raise SystemExit("URL do Instagram inválida para extração.")
    username = alvo.split("instagram.com/")[-1].split("?")[0].strip("/")
    username = username.split("/")[0] if username else ""
    if not username or username in {"p", "explore", "accounts"}:
        raise SystemExit(f"Não foi possível extrair o usuário do perfil da URL: {url}")
    return username


def _lead_do_perfil(perfil, username: str) -> dict:
    return {
        "nome": perfil.full_name or username,
        "username": perfil.username or username,
        "full_name": perfil.full_name or username,
        "phone": perfil.business_phone_number or "",
        "business_email": perfil.business_email or "",
        "biography": (perfil.biography or "")[:200],
        "followers": perfil.follower_count,
        "external_url": perfil.external_url or "",
        "origem": "perfil",
    }


def _lead_do_comentarista(comentario) -> dict:
    return {
        "nome": comentario.full_name or comentario.username,
        "username": comentario.username,
        "full_name": comentario.full_name or "",
        "origem": "comentario",
    }


def extrair(url: str, limit: int, csrftoken: str) -> list[dict]:
    from igmapper import InstaClient  # import tardio: falha aqui = mensagem clara

    username = _username_da_url(url)
    cliente = InstaClient(csrftoken=csrftoken, ds_user_id=None, sessionid=None)

    leads: list[dict] = []
    vistos: set[str] = set()

    try:
        cru = cliente.get_profile_info(username)
        from igmapper.models import ProfileData

        perfil = ProfileData.parse_instagram_json(cru)
    except Exception as e:  # perfil privado, bloqueado, token recusado...
        raise RuntimeError(f"Falha ao consultar o perfil @{username} no Instagram: {e}") from e

    lead = _lead_do_perfil(perfil, username)
    leads.append(lead)
    vistos.add(perfil.username or username)

    # Audiência engajada: autores dos comentários dos posts recentes.
    max_id = ""
    while len(leads) < limit:
        try:
            feed = cliente.get_feed(username, max_id=max_id) or {}
        except Exception:
            break  # feed indisponível (perfil privado/bloqueio): segue com o perfil
        itens = feed.get("items", [])
        if not itens:
            break
        for item in itens:
            if len(leads) >= limit:
                break
            media_id = item.get("pk") or item.get("id")
            if not media_id:
                continue
            try:
                resp = cliente.get_comments(media_id=str(media_id), next_min_id=None)
                from igmapper.models import CommentsData

                dados = CommentsData.parse_response(resp)
                comentarios = list(dados.comments or [])
            except Exception:
                continue
            for comentario in comentarios:
                if len(leads) >= limit:
                    break
                if not comentario.username or comentario.username in vistos:
                    continue
                vistos.add(comentario.username)
                leads.append(_lead_do_comentarista(comentario))
        max_id = feed.get("next_max_id") or ""
        if not max_id or not feed.get("more_available", True):
            break
    return leads[:limit]


def _main() -> int:
    parser = argparse.ArgumentParser(description="Extrator de leads do Instagram via igmapper")
    parser.add_argument("--url", required=True)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--outdir", required=True)
    parser.add_argument("--csrftoken", default="")
    args = parser.parse_args()

    try:
        leads = extrair(args.url, args.limit, args.csrftoken)
    except ImportError:
        print(
            "igmapper não está instalado. Rode o comando install do LeadMaster no terminal: "
            "npx --yes @danhachuel/leadmaster install",
            file=sys.stderr,
        )
        return 2
    except Exception as e:
        print(str(e), file=sys.stderr)
        return 3

    destino = Path(args.outdir) / "instagram_leads.json"
    destino.write_text(json.dumps(leads, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"leads": len(leads)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())