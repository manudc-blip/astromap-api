from datetime import datetime
import logging

from astromap.core.theme import Theme
from astromap.core.domitude_conditionaliste import build_domitude_payload
from astromap.core.ret_hp import compute_planet_hierarchy, compute_ret_box_colors
from astromap.core.ret_families import compute_ret_ranking
from astromap.core.signs_hierarchy import rank_signs
from astromap.core.ret_svg import _extract_angular_set, _planet_signs

logger = logging.getLogger(__name__)


def build_ret_local_reference(data: dict) -> dict:
    """Phase 4C2 : référence de validation issue des fonctions RET en production.
    Aucun nouveau calcul Swiss Ephemeris, aucun SVG supplémentaire.
    """
    ranks, ordered, info = compute_planet_hierarchy(data, data)
    colors = compute_ret_box_colors(ordered, _extract_angular_set(data), data.get("aspects", []) or [])
    ret_order, details = compute_ret_ranking(ranks)
    planet_signs = _planet_signs(data, data)
    return {
        "version": 1,
        "ordered": ordered,
        "dominantes": [d["planete"] for d in info["dominantes"]],
        "sous_dom": info["sous_dom"],
        "nd": info["nd"],
        "colors": colors,
        "ret_order": ret_order,
        "family_scores": details["family_scores"],
        "sign_rank": rank_signs(data.get("planets", []) or [], ranks),
        "planet_signs": {p: planet_signs.get(p) for p in ordered},
    }



def compute_theme_payload(
    name: str,
    datetime_local: str,
    latitude: float,
    longitude: float,
    tz: str,
    settings: dict,
) -> dict:
    # 1) Calcul du thème avec la logique correcte de conversion locale -> UTC
    result = Theme.compute(
        name=name,
        datetime_local=datetime_local,
        latitude=latitude,
        longitude=longitude,
        tz=tz,
        settings=settings,
    )

    data = result.to_json()

    # 2) Récupérer la datetime UTC réellement utilisée par Theme.compute
    #    puis la passer au moteur de domitude
    dt_utc_raw = data.get("meta", {}).get("datetime_utc")
    if not dt_utc_raw:
        raise ValueError("datetime_utc missing from theme payload metadata")

    # isoformat avec offset, ex: 1986-04-15T12:21:00+00:00
    dt_utc = datetime.fromisoformat(dt_utc_raw)

    # Le moteur de domitude attend une datetime UTC exploitable directement.
    # On enlève le tzinfo pour rester cohérent avec le moteur Tkinter.
    dt_utc_naive = dt_utc.replace(tzinfo=None)

    domitude_data = build_domitude_payload(
        date_naissance=dt_utc_naive,
        latitude_deg=latitude,
        longitude_deg=longitude,
    )

    data.update(domitude_data)
    # Contrat additif : le fonctionnement historique reste disponible.
    # Une anomalie de la référence RET ne doit jamais bloquer les autres onglets.
    try:
        data["ret_local_reference"] = build_ret_local_reference(data)
    except Exception:
        logger.exception("Impossible de produire la référence RET locale")
    return data
