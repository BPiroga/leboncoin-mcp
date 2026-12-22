"""Recherches suivies : retrouver les nouvelles annonces et les baisses de prix.

Porte depuis khara-tools/leboncoin-mcp (MIT), avec des adaptations.

Une recherche suivie garde ses criteres, les annonces deja vues (avec leur
prix) et la date de publication la plus recente rencontree. A chaque
verification, une annonce est nouvelle si elle n'a jamais ete vue et qu'elle
n'est pas plus ancienne que cette date : une annonce simplement "remontee" sur
le site garde sa date de premiere publication et n'est donc pas signalee.

L'etat tient dans un fichier JSON (LBC_STATE_DIR), reecrit de facon atomique.
"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from pathlib import Path
from typing import Any

import lbc

from .leboncoin import Criteria, LeboncoinError

# Au-dela, les plus anciennes annonces vues sont oubliees.
MAX_SEEN = 5000

_lock = threading.Lock()


def state_dir() -> Path:
    configured = os.environ.get("LBC_STATE_DIR", "").strip()
    if configured:
        return Path(configured).expanduser()
    data_home = os.environ.get("XDG_DATA_HOME", "").strip()
    base = Path(data_home) if data_home else Path.home() / ".local" / "share"
    return base / "leboncoin-mcp"


def _state_file() -> Path:
    return state_dir() / "watches.json"


@dataclass
class Watch:
    criteria: Criteria
    created: str
    last_check: str | None = None
    # Date de publication la plus recente rencontree (format du site, comparable
    # en texte : "2026-10-21 18:04:12").
    newest: str = ""
    # id -> dernier prix connu, dans l'ordre ou les annonces ont ete vues.
    seen: dict[str, float | None] = field(default_factory=dict)

    def remember(self, ads: list[lbc.Ad]) -> list[dict[str, Any]]:
        """Marque les annonces comme vues et rend les baisses de prix constatees."""
        drops = []
        for ad in ads:
            key = str(ad.id)
            old = self.seen.get(key)
            if old and ad.price and ad.price < old:
                drops.append({"ad": ad, "old_price": old})
            self.seen.pop(key, None)  # reinsertion en fin : vue le plus recemment
            self.seen[key] = ad.price
            if ad.first_publication_date and ad.first_publication_date > self.newest:
                self.newest = ad.first_publication_date
        while len(self.seen) > MAX_SEEN:
            del self.seen[next(iter(self.seen))]
        return drops

    def is_new(self, ad: lbc.Ad) -> bool:
        return str(ad.id) not in self.seen and (ad.first_publication_date or "") >= self.newest


def _criteria_from_dict(data: dict[str, Any]) -> Criteria:
    known = {f.name for f in fields(Criteria)}
    return Criteria(**{k: v for k, v in data.items() if k in known})


def load() -> dict[str, Watch]:
    path = _state_file()
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return {
            name: Watch(
                criteria=_criteria_from_dict(item["criteria"]),
                created=item.get("created", ""),
                last_check=item.get("last_check"),
                newest=item.get("newest", ""),
                seen=item.get("seen", {}),
            )
            for name, item in raw.get("watches", {}).items()
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise LeboncoinError(
            f"Fichier de suivi illisible ({path}) : {type(exc).__name__} {exc}. "
            "Le corriger, ou le supprimer pour repartir de zero."
        ) from None


def save(watches: dict[str, Watch]) -> None:
    path = _state_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": 1, "watches": {name: asdict(w) for name, w in watches.items()}}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _check_available(name: str, watches: dict[str, Watch]) -> str:
    name = name.strip()
    if not name:
        raise LeboncoinError("Nom de suivi vide.")
    if name in watches:
        raise LeboncoinError(
            f"Un suivi {name!r} existe deja. Choisir un autre nom, ou le supprimer "
            "d'abord avec delete_watch."
        )
    return name


def check_available(name: str) -> str:
    """Rend le nom nettoye s'il est libre. A verifier avant de lancer la
    recherche, pour ne pas depenser de requetes en vain."""
    return _check_available(name, load())


def create(name: str, criteria: Criteria, ads: list[lbc.Ad]) -> Watch:
    """Enregistre une recherche suivie ; ses annonces sont deja vues."""
    with _lock:
        watches = load()
        name = _check_available(name, watches)
        watch = Watch(criteria=criteria, created=now())
        watch.remember(ads)
        watches[name] = watch
        save(watches)
    return watch


def _unknown(name: str, watches: dict[str, Watch]) -> LeboncoinError:
    known = ", ".join(sorted(watches)) or "aucun"
    return LeboncoinError(f"Suivi inconnu : {name!r}. Suivis existants : {known}.")


def get(name: str) -> Watch:
    name = name.strip()
    watches = load()
    if name not in watches:
        raise _unknown(name, watches)
    return watches[name]


def update(name: str, watch: Watch) -> None:
    name = name.strip()
    with _lock:
        watches = load()
        if name not in watches:
            return  # supprime pendant la verification : ne pas le ressusciter
        watches[name] = watch
        save(watches)


def delete(name: str) -> list[str]:
    """Supprime un suivi et rend les noms de ceux qui restent."""
    name = name.strip()
    with _lock:
        watches = load()
        if name not in watches:
            raise _unknown(name, watches)
        del watches[name]
        save(watches)
    return sorted(watches)
