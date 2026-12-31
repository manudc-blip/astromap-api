from fastapi import APIRouter, Depends, HTTPException, Response
from functools import lru_cache
import json
import re
import logging

from app.security import get_access_mode, require_trial_einstein

from app.schemas import ThemeRequest
from app.routers.theme import get_cached_theme_payload
from app.services.transits_service import compute_transits_payload
from astromap.core.transits_svg import render_transits_svg


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/transits", tags=["transits"])

def _transits_cache_key(payload: "TransitsRequest") -> str:
    return json.dumps(
        {
            "name": payload.name or "",
            "natal_datetime_local": payload.datetime_local,
            "transit_datetime_local": payload.transit_datetime_local,
            "latitude": payload.latitude,
            "longitude": payload.longitude,
            "tz": payload.tz,
            "settings": payload.settings.model_dump(),
            "aspect_mode": payload.aspect_mode,
        },
        sort_keys=True,
        ensure_ascii=False,
    )

@lru_cache(maxsize=256)
def _compute_transits_payload_cached(cache_key: str):
    data = json.loads(cache_key)

    return compute_transits_payload(
        name=data["name"],
        natal_datetime_local=data["natal_datetime_local"],
        transit_datetime_local=data["transit_datetime_local"],
        latitude=data["latitude"],
        longitude=data["longitude"],
        tz=data["tz"],
        settings=data["settings"],
        aspect_mode=data["aspect_mode"],
    )


def get_cached_transits_payload(payload: "TransitsRequest"):
    return _compute_transits_payload_cached(_transits_cache_key(payload))


class TransitsRequest(ThemeRequest):
    transit_datetime_local: str
    aspect_mode: str = "TN"
    # Additif : les anciens clients continuent de recevoir leur SVG.
    local_render: bool = False

def _render_transits_svg(
    payload: TransitsRequest, data: dict,
    asset_base_url: str = "https://astromap-api-production.up.railway.app/glyphes",
) -> str:
    lang = "fr"
    settings_dict = payload.settings.model_dump()
    if str(settings_dict.get("language", "fr")).lower().startswith("en"):
        lang = "en"
    
    return render_transits_svg(
        data["natal"],
        data["transit"],
        width=1400,
        height=900,
        language=lang,
        aspect_mode=payload.aspect_mode,
        asset_base_url=asset_base_url,
    )


def _transit_svg_fingerprint(svg: str) -> str:
    """4C4 : empreinte de concordance, non un mécanisme de sécurité."""
    normalized = re.sub(r">\s+<", "><", svg)
    normalized = re.sub(r"\s+/>", "/>", normalized)
    h = 0xcbf29ce484222325
    for byte in normalized.encode("utf-8"):
        h = ((h ^ byte) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return f"{h:016x}"


def build_local_transits_response(payload: TransitsRequest, theme_data: dict, data: dict) -> dict:
    # Le moteur graphique historique reste temporairement la référence.
    # Pas de second calcul astronomique ni de SVG envoyé au navigateur.
    svg = _render_transits_svg(payload, data, asset_base_url="/glyphes-v1")
    lang = "en" if str(payload.settings.model_dump().get("language", "fr")).lower().startswith("en") else "fr"
    mode = "TT" if (payload.aspect_mode or "TN").upper() == "TT" else "TN"
    result = {
        "data": theme_data,
        "transit": data["transit"],
        "transit_local_reference": {
            "version": 1,
            "language": lang,
            "mode": mode,
            "fingerprint": _transit_svg_fingerprint(svg),
        },
    }
    # Le thème natal du moteur Transits n'a normalement que les champs du
    # thème de base. Si les données graphiques diffèrent du thème enrichi,
    # les conserver telles quelles sans modifier le panneau Détails.
    keys = ("axes", "houses", "planets", "aspects", "meta")
    render_natal = {key: data["natal"].get(key) for key in keys}
    if any(theme_data.get(key) != render_natal[key] for key in keys):
        result["render_natal"] = render_natal
    return result


@router.post("/interactive")
def compute_transits_interactive(
    payload: TransitsRequest,
    mode: str = Depends(get_access_mode),
):
    """Thème natal complet, détails des transits et SVG en un appel."""
    require_trial_einstein(payload, mode)
    try:
        # Le thème natal du moteur de transits ne contient pas les données
        # de domitude ajoutées par le service de thème. Conserver exactement
        # les données que le panneau Détails et l'export JSON utilisaient.
        theme_data = get_cached_theme_payload(payload)
        data = get_cached_transits_payload(payload)
        if payload.local_render:
            try:
                return build_local_transits_response(payload, theme_data, data)
            except Exception:
                logger.exception("Impossible de produire la référence locale des transits")
                # Ne jamais pénaliser l'utilisateur sur une erreur de validation.
        svg = _render_transits_svg(payload, data)
        return {
            "data": theme_data,
            "transit": data["transit"],
            "transits_svg": svg,
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Erreur interne lors du calcul interactif des transits: {exc}",
        ) from exc


@router.post("/svg")
def compute_transits_svg(
    payload: TransitsRequest,
    mode: str = Depends(get_access_mode),
) -> Response:
    try:
        require_trial_einstein(payload, mode)
        data = get_cached_transits_payload(payload)

        svg = _render_transits_svg(payload, data)

        return Response(content=svg, media_type="image/svg+xml")

    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Erreur interne lors de la génération SVG des transits: {exc}",
        ) from exc

@router.post("")
def compute_transits(
    payload: TransitsRequest,
    mode: str = Depends(get_access_mode),
):
    try:
        require_trial_einstein(payload, mode)
        data = get_cached_transits_payload(payload)
        return data

    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Erreur interne lors du calcul des transits: {exc}",
        ) from exc
