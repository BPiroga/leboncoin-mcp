<!-- mcp-name: io.github.BPiroga/leboncoin-mcp -->

# leboncoin-mcp

[![PyPI](https://img.shields.io/pypi/v/leboncoin-mcp)](https://pypi.org/project/leboncoin-mcp/)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/)
[![MCP](https://img.shields.io/badge/MCP-server-5A4FCF)](https://modelcontextprotocol.io)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](https://github.com/BPiroga/leboncoin-mcp/blob/main/LICENSE)
[![Tests](https://github.com/BPiroga/leboncoin-mcp/actions/workflows/tests.yml/badge.svg)](https://github.com/BPiroga/leboncoin-mcp/actions/workflows/tests.yml)
[![Qualité sur Glama](https://glama.ai/mcp/servers/BPiroga/leboncoin-mcp/badges/score.svg)](https://glama.ai/mcp/servers/BPiroga/leboncoin-mcp)

*An MCP server that lets Claude search [Leboncoin](https://www.leboncoin.fr), the French
classifieds site: multi-criteria search, pagination, CSV/JSON export, ad details and seller
profiles. Documentation below is in French, the language of the site it searches.*

**Leboncoin vous montre 400 annonces. Claude vous dit laquelle prendre.**

> « Clio 4 diesel sous 100 000 km en Gironde : donne-moi le prix médian et les
> trois annonces nettement en dessous. »

Leboncoin ne sait pas répondre à ça. Avec ce serveur, Claude si.

**1. Il va chercher les annonces.** Critères en langage courant, pages
enchaînées, filtres traduits pour l'API.

![Claude appelle search_ads avec les critères, enchaîne trois pages et remonte les annonces](https://raw.githubusercontent.com/BPiroga/leboncoin-mcp/main/docs/demo-recherche.gif)

**2. Il en tire quelque chose.** Répartition des prix, médiane, et les annonces
nettement en dessous.

![Claude calcule la répartition des prix, place la médiane et remonte les trois meilleures affaires](https://raw.githubusercontent.com/BPiroga/leboncoin-mcp/main/docs/demo-analyse.gif)

*Animations d'illustration : chiffres et annonces inventés.*

Serveur [MCP](https://modelcontextprotocol.io) qui permet à Claude de chercher des annonces Leboncoin : recherche multi-critères, pages enchaînées, export CSV/JSON, détail d'une annonce et profil du vendeur.

Tout l'accès à Leboncoin repose sur [lbc](https://github.com/etienne-hd/lbc) d'etienne-hd, qui interroge l'API mobile du site. Ce serveur se contente d'exposer lbc à Claude, en y ajoutant ce qui manque pour un usage conversationnel : localisation par nom de ville, filtres tolérants, pagination, espacement des requêtes, export.

## Les outils

| Outil | Rôle |
|---|---|
| `search_ads` | Recherche par mots-clés, catégorie, ville + rayon, départements, régions, prix, type de vendeur, livraison, filtres avancés (surface, kilométrage, année…), ou directement à partir d'une URL de recherche leboncoin.fr. Récupère jusqu'à 50 pages d'un coup et peut tout écrire dans un fichier CSV ou JSON. |
| `get_ad` | Détail complet d'une annonce (description, photos, attributs, favoris) à partir de son identifiant ou de son URL. |
| `list_filters` | Clés de filtres avancés d'une catégorie (surface, kilométrage, année…), déduites d'un échantillon d'annonces : à interroger avant de remplir `filters`. |
| `check_watch` | Nouvelles annonces et baisses de prix d'une recherche suivie, créée avec `search_ads(watch_as="nom")`. Sans nom, liste les suivis. |
| `delete_watch` | Supprime une recherche suivie. |
| `get_seller` | Profil d'un vendeur : note, nombre d'avis, ancienneté, taux de réponse et, pour un professionnel, sa boutique (SIRET, adresse, site). |

Quelques demandes qu'on peut faire à Claude une fois le serveur branché :

- « Trouve des Nintendo Switch OLED à moins de 200 € autour de Lyon, particuliers seulement, les plus récentes d'abord. »
- « Exporte en CSV toutes les annonces de Clio 4 diesel de moins de 100 000 km en Gironde et donne-moi le prix médian. »
- « Voici une recherche que j'ai faite sur le site : https://www.leboncoin.fr/recherche?… Récupère les 5 premières pages et repère les meilleures affaires. »
- « Surveille les Switch OLED sous 200 € autour de Lyon, je te redemanderai demain. »
- « Quelles recherches est-ce que je suis ? Supprime celle des Switch. »
- « Le vendeur de cette annonce est-il fiable ? https://www.leboncoin.fr/ad/… »

## Installation

**Rien à cloner, rien à compiler, aucun chemin à retrouver.** Il faut seulement
[uv](https://docs.astral.sh/uv/) (`pip install uv`), qui se charge de Python et
des dépendances.

### Claude Desktop

Menu Paramètres → Développeur → Modifier la configuration, puis coller ce bloc
dans `claude_desktop_config.json` et redémarrer Claude :

```json
{
  "mcpServers": {
    "leboncoin": {
      "command": "uvx",
      "args": ["leboncoin-mcp@latest"]
    }
  }
}
```

Rien à adapter : ce bloc fonctionne tel quel sous Windows, macOS et Linux.
`@latest` reprend la dernière version publiée à chaque démarrage ; pour en figer
une, écrire par exemple `leboncoin-mcp@0.2.0`.

### Claude Code

Une seule commande :

```bash
claude mcp add leboncoin -- uvx leboncoin-mcp@latest
```

### Cursor

[![Ajouter à Cursor](https://cursor.com/deeplink/mcp-install-dark.svg)](https://cursor.com/install-mcp?name=leboncoin&config=eyJjb21tYW5kIjoidXZ4IiwiYXJncyI6WyJsZWJvbmNvaW4tbWNwQGxhdGVzdCJdfQ%3D%3D)

### Les autres clients

VS Code, Windsurf, Cline, Zed et les autres lisent le même format que Claude
Desktop : le bloc `mcpServers` ci-dessus convient, seul l'emplacement du fichier
de configuration change. Reportez-vous à la documentation de votre client.

> À noter : un serveur MCP ne s'installe pas en collant un message dans la
> conversation. Il faut passer par le fichier de configuration du client, ou par
> sa commande d'ajout. Les trois blocs ci-dessus sont les versions les plus
> courtes qui existent.

### Avec Docker

```bash
docker build -t leboncoin-mcp .
```

Puis, dans la configuration du client, en remplaçant les deux chemins par les
vôtres :

```json
{
  "mcpServers": {
    "leboncoin": {
      "command": "docker",
      "args": ["run", "-i", "--rm",
               "-v", "/chemin/vers/exports:/data",
               "-v", "leboncoin-state:/state",
               "leboncoin-mcp"]
    }
  }
}
```

Le serveur tourne sous un utilisateur non privilégié. `/data` reçoit les exports
CSV/JSON, `/state` les recherches suivies — un volume nommé, pour qu'elles
survivent au redémarrage du conteneur.

### Pour développer sur le serveur

Là seulement le clonage est utile. Il faut Python 3.10 ou plus récent. Le dépôt
s'appelle `leboncoin-mcp`, comme le paquet Python qu'il installe.

```bash
git clone https://github.com/BPiroga/leboncoin-mcp.git
cd leboncoin-mcp
python -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"    # .venv\Scripts\python sous Windows
.venv/bin/python -m pytest
```

Pointez alors votre client sur `.venv/bin/python -m leboncoin_mcp`.

## L'essayer avant de l'installer

Le serveur est référencé sur [Glama](https://glama.ai/mcp/servers/BPiroga/leboncoin-mcp),
qui en analyse la qualité et permet de l'essayer sans rien installer. Depuis cette fiche
vous pouvez :

- parcourir les outils exposés et consulter leur score de qualité ;
- tester le serveur en ligne avec l'[inspecteur MCP](https://glama.ai/mcp/inspector).

En ligne, les requêtes partent d'un centre de données, que Leboncoin bloque
souvent : un refus à cet endroit ne dit rien du fonctionnement chez vous.

## Réglages

Tous facultatifs, à passer en variables d'environnement (clé `"env"` dans la configuration de Claude Desktop).

| Variable | Défaut | Effet |
|---|---|---|
| `LBC_MIN_INTERVAL` | `2` | Secondes minimales entre deux requêtes à Leboncoin. |
| `LBC_PROXY` | aucun | Proxy à utiliser, forme `http://utilisateur:motdepasse@hote:port`. |
| `LBC_IMPERSONATE` | `chrome_android` | Navigateur dont lbc imite l'empreinte TLS (voir ci-dessous). |
| `LBC_STATE_DIR` | `~/.local/share/leboncoin-mcp` | Dossier des recherches suivies. |
| `LBC_EXPORT_DIR` | `Downloads/leboncoin` dans le dossier personnel | Dossier des exports CSV/JSON. |

## Gros volumes et blocages

Leboncoin est protégé par Datadome, qui trie d'abord les clients d'après leur empreinte TLS. lbc en choisit une au hasard parmi quatre navigateurs ; lors des essais (septembre 2026), seule `chrome_android` passait (8 fois sur 8), les trois autres étant refusées dès la première requête. Utilisé tel quel, lbc échoue donc environ trois fois sur quatre. Le serveur s'en tient donc à une seule empreinte fixe, `chrome_android`, sans rotation.

Le débit toléré, lui, n'est pas connu. Par prudence, le serveur espace ses requêtes d'au moins deux secondes, et s'il est bloqué au milieu d'une récupération de plusieurs pages, il rend ce qu'il a déjà obtenu au lieu de tout perdre.

Pour de gros volumes :

- demander un export (`export_format`) plutôt que d'afficher les annonces dans la conversation : 35 annonces par page, jusqu'à la limite de pagination du site (environ 3 500 annonces par recherche) ;
- en cas de refus, attendre quelques minutes au lieu de relancer, puis augmenter `LBC_MIN_INTERVAL`.

Ce serveur ne cherche pas à contourner un blocage : si Leboncoin refuse, il le dit et s'arrête.

## Particularités

- **Villes.** lbc attend des coordonnées GPS. Le serveur les obtient auprès de l'API publique [geo.api.gouv.fr](https://geo.api.gouv.fr) : on peut donner un nom de commune, un code postal, ou `Saint-Denis (974)` pour lever une homonymie.
- **Départements.** Les listes de lbc couvrent la métropole hors Corse ; pour la Corse et l'outre-mer, il faut passer par les régions.
- **Export CSV.** Séparateur point-virgule, UTF-8 avec BOM et virgule décimale : le fichier s'ouvre directement dans Excel en français, accents et nombres compris. Un texte qui commence comme une formule (`=`, `+`, `-`, `@`) est précédé d'une apostrophe, pour qu'Excel ne l'exécute pas.
- **Taille de page.** 35 annonces au maximum, la valeur par défaut de lbc. Demander plus n'apporte rien et fait perdre des annonces : lbc calcule l'offset de la page suivante avec `limit × (page − 1)`, donc un `limit` supérieur à la taille de page réelle saute en silence les annonces intermédiaires. Si le site renvoie moins que demandé sans être à la dernière page, le serveur le signale dans `notes`.
- **Recherches suivies.** Une vérification lit au plus 5 pages, des plus récentes aux plus anciennes, et prévient si des nouveautés ont pu lui échapper. Une annonce simplement remontée par son vendeur n'est pas signalée comme nouvelle. Un nom déjà pris est refusé : il faut d'abord supprimer l'ancien suivi.
- **Tri par prix.** `Sort.CHEAPEST` et `Sort.EXPENSIVE` étaient inversés dans lbc 1.1.6 ; c'est corrigé depuis. Le serveur choisit le tri d'après sa valeur réelle (`price`/`asc` ou `desc`) et non d'après le nom du membre, ce qui le rend juste avec les deux versions.
- **URL de recherche.** Le serveur décode l'URL et remet ses paramètres dans un ordre que lbc accepte, avant de la lui passer. Le paramètre `page` de l'URL est respecté.

## Développement

L'installation pour développer est décrite plus haut. Les tests n'interrogent ni
Leboncoin ni `geo.api.gouv.fr` : tout le réseau est simulé, et ils tournent en
intégration continue sur Python 3.10 à 3.13.

Pour un essai réel de bout en bout (quelques requêtes, espacées) :
`.venv/bin/python scripts/smoke_test.py`.

L'historique des versions est dans le [CHANGELOG](https://github.com/BPiroga/leboncoin-mcp/blob/main/CHANGELOG.md).

## Avertissement

Projet personnel, sans lien avec Leboncoin. Il interroge une API non documentée qui peut changer à tout moment ; l'usage doit rester raisonnable et conforme aux conditions d'utilisation du site.

## Licence

MIT. lbc est également sous licence MIT.

`list_filters`, les recherches suivies et le Dockerfile sont adaptés de
[khara-tools/leboncoin-mcp](https://github.com/khara-tools/leboncoin-mcp), sous licence MIT.
