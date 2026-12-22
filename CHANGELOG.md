# Historique des versions

## 0.2.0 — 2026-12-22

### Ajouts

- `list_filters` : clés de filtres avancés d'une catégorie.
- Recherches suivies : `search_ads(watch_as="nom")` en crée une, `check_watch`
  rend les nouvelles annonces et les baisses de prix, `delete_watch` la supprime.
- Image Docker.
- Inscription au registre MCP officiel (`io.github.BPiroga/leboncoin-mcp`).
- Le serveur annonce sa version au client.

### Corrections

- Suivi : une annonce remontée par son vendeur ne masque plus les nouveautés des
  pages suivantes.
- Suivi créé depuis une URL : les annonces sont lues des plus récentes aux plus
  anciennes, quel que soit le tri de l'URL.
- Recherche par URL : les caractères spéciaux sont conservés (« C++ » devenait « C »).
- Export CSV : un titre ou une description qui ressemble à une formule n'est plus
  exécuté par le tableur.
- Un `LBC_MIN_INTERVAL` vide ou invalide n'empêche plus le serveur de démarrer.
- Fichier de suivi abîmé, dossier en lecture seule, service de localisation en
  panne : un message clair remplace la trace d'erreur.

### Changements

- `search_ads` n'est plus annoncé en lecture seule, puisqu'il peut écrire un export
  ou un suivi : certains clients demanderont une confirmation.
- lbc 1.2 au minimum.
- En cas de blocage, le serveur conseille d'attendre et d'espacer les requêtes,
  plus de changer d'empreinte ou de passer par un proxy.

## 0.1.0 — 2026-12-21

Première version sur PyPI : `search_ads`, `get_ad`, `get_seller`.
