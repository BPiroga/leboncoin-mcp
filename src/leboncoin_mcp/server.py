"""Serveur MCP : les outils Leboncoin exposes a Claude."""

from __future__ import annotations

import dataclasses

from collections.abc import Callable
from typing import Annotated, Any, Literal, TypeVar

import anyio.to_thread
import lbc
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from . import watches
from .formatting import (
    ad_to_dict,
    discover_filters,
    price_stats,
    seller_to_dict,
    write_export,
)
from .leboncoin import Criteria, Leboncoin, LeboncoinError, prepare_search

T = TypeVar("T")

# Construits depuis lbc pour suivre ses mises a jour : Claude voit la liste
# exacte des valeurs admises dans le schema de l'outil.
CategoryName = Literal[tuple(category.name for category in lbc.Category)]  # type: ignore[valid-type]
RegionName = Literal[tuple(region.name for region in lbc.Region)]  # type: ignore[valid-type]

# Au-dela, la reponse ne tient plus confortablement dans le contexte de Claude.
MAX_INLINE_RESULTS = 300

# Taille de page de l'API Leboncoin, et valeur par defaut de lbc. Demander plus
# n'est pas neutre : lbc calcule l'offset de la page suivante avec
# offset = limit * (page - 1). Si l'API plafonne la page en dessous de `limit`,
# les annonces entre les deux sont sautees en silence a chaque page. Mieux vaut
# donc ne jamais depasser la taille de page reelle ; un ecart constate a
# l'execution est signale dans `notes` (voir plus bas).
MAX_PAGE_SIZE = 35

# check_watch ne remonte pas indefiniment : au-dela, c'est une recherche
# a refaire, pas une veille.
WATCH_MAX_PAGES = 5

INSTRUCTIONS = """\
Recherche d'annonces Leboncoin (France), via la bibliotheque Python lbc.

- search_ads cherche des annonces ; get_ad donne le detail d'une annonce ;
  get_seller le profil et la note d'un vendeur.
- list_filters donne les cles de filtres avances d'une categorie (surface,
  kilometrage, annee...) : les interroger avant de remplir `filters`.
- search_ads(watch_as="nom") memorise une recherche ; check_watch("nom") rend
  ensuite les annonces parues depuis et les baisses de prix.
- Pour un filtre que search_ads n'expose pas directement, le plus sur est de
  demander a l'utilisateur l'URL d'une recherche faite sur leboncoin.fr et de
  la passer dans `url` : elle est reproduite a l'identique.
- Les requetes sont espacees (2 s par defaut) : Leboncoin bloque temporairement
  l'adresse IP (Datadome) apres une rafale. Eviter les appels inutiles, et pour
  un gros volume utiliser `pages` avec `export_format` plutot que d'enchainer
  les appels.
"""

mcp = MCPServer(name="leboncoin", instructions=INSTRUCTIONS)
gateway = Leboncoin()

READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=True)
# Meme appel, meme resultat : rien n'est ecrit, le cache ne change que la vitesse.
READ_ONLY_IDEMPOTENT = ToolAnnotations(readOnlyHint=True, idempotentHint=True, openWorldHint=True)
# check_watch marque les annonces rendues comme vues : deux appels successifs
# ne rendent pas la meme chose. Il ecrit, sans rien detruire.
WRITES_LOCAL_STATE = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True
)

# Les filtres d'une categorie ne bougent pas d'une requete a l'autre.
_filters_cache: dict[tuple[str, str], dict[str, Any]] = {}


async def _run(function: Callable[..., T], *args: Any) -> T:
    """Execute un appel lbc (bloquant) hors de la boucle d'evenements."""
    try:
        return await anyio.to_thread.run_sync(function, *args)
    except LeboncoinError as exc:
        raise ToolError(str(exc)) from None


@mcp.tool(title="Rechercher des annonces Leboncoin", annotations=READ_ONLY)
async def search_ads(
    ctx: Context,
    query: Annotated[
        str | None,
        Field(description="Mots-cles. 'velo OR trottinette' pour l'un ou l'autre."),
    ] = None,
    category: Annotated[
        CategoryName,
        Field(description="Categorie ; les sous-categories sont prefixees par leur parent."),
    ] = "TOUTES_CATEGORIES",
    city: Annotated[
        str | None,
        Field(
            description="Commune francaise autour de laquelle chercher : nom ('Lyon'), "
            "code postal ('69003') ou 'Saint-Denis (974)' pour lever une homonymie."
        ),
    ] = None,
    radius_km: Annotated[float, Field(ge=1, le=200, description="Rayon autour de city.")] = 10,
    departments: Annotated[
        list[str] | None,
        Field(description="Numeros ('69', '5') ou noms ('Gironde') de departements."),
    ] = None,
    regions: Annotated[list[RegionName] | None, Field(description="Regions.")] = None,
    price_min: Annotated[int | None, Field(ge=0, description="Prix minimum en euros.")] = None,
    price_max: Annotated[int | None, Field(ge=0, description="Prix maximum en euros.")] = None,
    sort: Annotated[
        Literal["relevance", "newest", "oldest", "price_asc", "price_desc"],
        Field(
            description="Ordre des resultats : pertinence, plus recentes, plus anciennes, "
            "prix croissant ou decroissant."
        ),
    ] = "relevance",
    seller_type: Annotated[
        Literal["all", "private", "pro"],
        Field(description="Particuliers, professionnels ou les deux."),
    ] = "all",
    shippable_only: Annotated[bool, Field(description="Seulement avec livraison.")] = False,
    title_only: Annotated[bool, Field(description="Chercher les mots-cles dans le titre seul.")] = False,
    ad_type: Annotated[
        Literal["offer", "demand"],
        Field(description="offer : annonces de vente/offre ; demand : demandes."),
    ] = "offer",
    filters: Annotated[
        dict[str, dict[str, int | None] | list[str | int | None]] | None,
        Field(
            description="Filtres avances, par cle d'API Leboncoin. Intervalle : [min, max] ou "
            "{'min': x, 'max': y}, une borne pouvant etre null. Enumeration : liste de codes "
            "texte. Exemples : {'square': [40, 80], 'rooms': [3, null], "
            "'real_estate_type': ['1', '2']} (1 maison, 2 appartement), "
            "{'mileage': [null, 100000], 'regdate': [2016, null]}. Les cles des attributs "
            "renvoyes avec chaque annonce sont des cles de filtre valides."
        ),
    ] = None,
    url: Annotated[
        str | None,
        Field(
            description="URL d'une recherche faite sur leboncoin.fr. Si fournie, elle remplace "
            "tous les autres criteres (seuls limit, page, pages et export_format comptent)."
        ),
    ] = None,
    limit: Annotated[
        int,
        Field(
            ge=1,
            le=MAX_PAGE_SIZE,
            description=f"Annonces par page ({MAX_PAGE_SIZE} au maximum).",
        ),
    ] = MAX_PAGE_SIZE,
    page: Annotated[int, Field(ge=1, description="Premiere page a recuperer.")] = 1,
    pages: Annotated[
        int,
        Field(ge=1, le=50, description="Nombre de pages consecutives a recuperer."),
    ] = 1,
    export_format: Annotated[
        Literal["csv", "json"] | None,
        Field(
            description="Ecrit toutes les annonces trouvees dans un fichier (description "
            "complete comprise) et ne renvoie qu'un resume et un echantillon. Indispensable "
            f"au-dela de {MAX_INLINE_RESULTS} annonces."
        ),
    ] = None,
    watch_as: Annotated[
        str | None,
        Field(
            description="Suivre cette recherche sous ce nom : check_watch rendra ensuite "
            "les annonces parues depuis et les baisses de prix."
        ),
    ] = None,
) -> dict[str, Any]:
    """Recherche des annonces sur Leboncoin.

    Renvoie les totaux du site, des statistiques de prix sur les annonces
    recuperees et, pour chacune : id, titre, prix, date, lieu, categorie, URL
    et attributs utiles (etat, kilometrage, surface...). next_page indique la
    page a demander pour continuer. Pour le detail d'une annonce (description,
    photos, vendeur), utiliser get_ad ; pour les cles de `filters`, appeler
    d'abord list_filters.

    Ecritures locales, seulement sur demande : export_format ecrit un fichier,
    watch_as enregistre (ou remplace) une recherche suivie.
    """
    if export_format is None and limit * pages > MAX_INLINE_RESULTS:
        raise ToolError(
            f"{limit * pages} annonces demandees : au-dela de {MAX_INLINE_RESULTS}, "
            "utiliser export_format='csv' ou 'json'."
        )

    criteria = Criteria(
        query=query,
        url=url,
        category=category,
        city=city,
        radius_km=radius_km,
        departments=departments or [],
        regions=regions or [],
        price_min=price_min,
        price_max=price_max,
        sort=sort,
        seller_type=seller_type,
        shippable_only=shippable_only,
        title_only=title_only,
        ad_type=ad_type,
        filters=filters or {},
    )
    prepared = await _run(prepare_search, criteria)
    start = page if page > 1 else prepared.first_page
    notes = list(prepared.notes)

    ads: list[lbc.Ad] = []
    seen: set[int] = set()
    first_result: lbc.Search | None = None
    next_page: int | None = start
    for current in range(start, start + pages):
        try:
            result = await _run(gateway.search_page, prepared, limit, current)
        except ToolError as exc:
            if not ads:
                raise
            notes.append(f"Arret a la page {current} : {exc}")
            break
        first_result = first_result or result
        # Confirme (ou infirme) la taille de page reelle des le premier appel.
        if len(result.ads) < limit and not (result.max_pages and current >= result.max_pages):
            note = (
                f"Leboncoin a renvoye {len(result.ads)} annonces pour limit={limit} : "
                f"la taille de page reelle est plus petite que {limit}."
            )
            if note not in notes:
                notes.append(note)
        # Les annonces glissent d'une page a l'autre quand de nouvelles arrivent.
        for ad in result.ads:
            if ad.id not in seen:
                seen.add(ad.id)
                ads.append(ad)
        next_page = current + 1
        if pages > 1:
            await ctx.report_progress(current - start + 1, pages, f"{len(ads)} annonces")
        if not result.ads or (result.max_pages and current >= result.max_pages):
            next_page = None
            break

    assert first_result is not None
    response: dict[str, Any] = {
        "total": first_result.total,
        "total_private": first_result.total_private,
        "total_pro": first_result.total_pro,
        "total_shippable": first_result.total_shippable,
        "returned": len(ads),
        "next_page": next_page,
        "price_stats": price_stats(ads),
    }
    if notes:
        response["notes"] = notes

    if watch_as:
        response["watch"] = await _start_watch(watch_as, criteria, ads, notes)
        response["notes"] = notes

    if export_format:
        label = query or (category if category != "TOUTES_CATEGORIES" else "recherche")
        path = await anyio.to_thread.run_sync(write_export, ads, export_format, label)
        response["export_file"] = str(path)
        response["sample"] = [ad_to_dict(ad) for ad in ads[:5]]
    else:
        response["ads"] = [ad_to_dict(ad) for ad in ads]
    return response


async def _fetch_pages(
    prepared: Any,
    limit: int,
    pages: int,
    keep_going: Callable[[list[lbc.Ad]], bool] | None = None,
) -> list[lbc.Ad]:
    """Enchaine des pages et rend les annonces, sans doublon.

    `keep_going` decide, au vu d'une page, s'il faut en demander une autre :
    pour une veille, des qu'une page contient une annonce deja connue, les
    suivantes le sont aussi.
    """
    ads: list[lbc.Ad] = []
    seen: set[int] = set()
    for current in range(1, pages + 1):
        result = await _run(gateway.search_page, prepared, limit, current)
        page_ads = [ad for ad in result.ads if ad.id not in seen]
        seen.update(ad.id for ad in page_ads)
        ads += page_ads
        last = not result.ads or (result.max_pages and current >= result.max_pages)
        if last or (keep_going is not None and not keep_going(result.ads)):
            break
    return ads


async def _start_watch(
    name: str, criteria: Criteria, ads: list[lbc.Ad], notes: list[str]
) -> dict[str, Any]:
    """Cree un suivi dont les annonces actuelles sont deja vues.

    Si la recherche n'etait pas triee par date, une page des plus recentes est
    ajoutee a la base : sinon des annonces deja en ligne passeraient pour
    nouvelles a la premiere verification.
    """
    baseline = list(ads)
    if not criteria.url and criteria.sort != "newest":
        newest = dataclasses.replace(criteria, sort="newest")
        try:
            prepared = await _run(prepare_search, newest)
            baseline += await _fetch_pages(prepared, MAX_PAGE_SIZE, 1)
        except ToolError as exc:
            notes.append(f"Suivi cree sans les annonces les plus recentes : {exc}")
    watch = await _run(watches.create, name, criteria, baseline)
    return {"name": name.strip(), "known_ads": len(watch.seen)}


@mcp.tool(title="Filtres avances d'une categorie", annotations=READ_ONLY_IDEMPOTENT)
async def list_filters(
    category: Annotated[CategoryName, Field(description="Categorie, comme pour search_ads.")],
    query: Annotated[
        str | None, Field(description="Mots-cles pour un echantillon plus representatif.")
    ] = None,
) -> dict[str, Any]:
    """Cles de filtres avances utilisables dans `filters` de search_ads pour
    une categorie (kilometrage, annee, surface, carburant...).

    A appeler avant de remplir `filters`, plutot que de deviner les cles. Les
    cles sont deduites d'un echantillon d'annonces recentes (jusqu'a 3 pages,
    puis mises en cache pour la session). Chaque cle est de type range
    (intervalle [min, max], avec les bornes observees) ou enum (codes a
    passer, avec leur libelle). Une cle absente de l'echantillon peut exister
    quand meme : `query` rend l'echantillon plus representatif."""
    key = (category.strip().upper(), (query or "").strip().lower())
    if key not in _filters_cache:
        criteria = Criteria(query=query, category=category, sort="newest")
        prepared = await _run(prepare_search, criteria)
        ads = await _fetch_pages(prepared, MAX_PAGE_SIZE, 3)
        _filters_cache[key] = discover_filters(ads)
    return {"category": key[0], **_filters_cache[key]}


@mcp.tool(title="Verifier une recherche suivie", annotations=WRITES_LOCAL_STATE)
async def check_watch(
    name: Annotated[
        str | None,
        Field(description="Nom du suivi. Sans nom : liste des suivis existants."),
    ] = None,
) -> dict[str, Any]:
    """Nouvelles annonces et baisses de prix d'une recherche suivie depuis la
    derniere verification. Le suivi se cree avec search_ads(watch_as="nom").

    Relance la recherche triee par date (jusqu'a 5 pages, arret des qu'une
    page ne contient que des annonces deja vues) et rend : new (annonces
    jamais vues), price_drops (annonces dont le prix a baisse, avec
    old_price) et checked. Ecrit l'etat local : les annonces rendues sont
    ensuite considerees comme vues, un second appel ne les rendra plus.
    Sans nom, liste les suivis existants sans interroger Leboncoin."""
    if not name:
        known = await _run(watches.load)
        return {
            "watches": [
                {
                    "name": watch_name,
                    "query": w.criteria.query or w.criteria.url or w.criteria.category,
                    "created": w.created,
                    "last_check": w.last_check,
                    "known_ads": len(w.seen),
                }
                for watch_name, w in known.items()
            ]
        }

    watch = await _run(watches.get, name)
    criteria = watch.criteria
    if not criteria.url:
        criteria = dataclasses.replace(criteria, sort="newest")
    prepared = await _run(prepare_search, criteria)
    # Les pages vont des plus recentes aux plus anciennes : des qu'une page
    # contient une annonce deja connue, les suivantes le sont aussi.
    ads = await _fetch_pages(
        prepared,
        MAX_PAGE_SIZE,
        WATCH_MAX_PAGES,
        keep_going=lambda page_ads: all(watch.is_new(ad) for ad in page_ads),
    )
    new = [ad for ad in ads if watch.is_new(ad)]
    drops = watch.remember(ads)
    watch.last_check = watches.now()
    await _run(watches.update, name, watch)

    return {
        "name": name,
        "checked": len(ads),
        "new_count": len(new),
        "new": [ad_to_dict(ad) for ad in new],
        "price_drops": [
            {"old_price": drop["old_price"], **ad_to_dict(drop["ad"])} for drop in drops
        ],
    }


@mcp.tool(title="Detail d'une annonce Leboncoin", annotations=READ_ONLY_IDEMPOTENT)
async def get_ad(
    ad: Annotated[str, Field(description="Identifiant numerique ou URL de l'annonce.")],
) -> dict[str, Any]:
    """Detail complet d'une annonce : description, photos, tous les attributs,
    coordonnees, nombre de favoris et identifiant du vendeur (seller_id)."""
    return ad_to_dict(await _run(gateway.get_ad, ad), full=True)


@mcp.tool(title="Profil d'un vendeur Leboncoin", annotations=READ_ONLY_IDEMPOTENT)
async def get_seller(
    seller: Annotated[
        str,
        Field(description="seller_id renvoye par get_ad, ou identifiant/URL d'une annonce du vendeur."),
    ],
) -> dict[str, Any]:
    """Profil d'un vendeur : anciennete, note sur 5 et nombre d'avis, taux et
    delai de reponse, nombre d'annonces en ligne, et pour un professionnel sa
    boutique (SIRET, adresse, site web)."""
    user, ad = await _run(gateway.get_seller, seller)
    data = seller_to_dict(user)
    if ad is not None:
        data["from_ad"] = {"id": ad.id, "title": ad.subject}
    return data


def main() -> None:
    mcp.run()
