# ♿ Accessibilité PMR des transports en commun en Île-de-France

Application permettant de visualiser sur une carte l'accessibilité aux personnes à mobilité réduite (PMR) des transports en commun en Île-de-France. L'objectif est de proposer une vue d'ensemble de l'accessibilité du réseau et d'offrir la possibilité d'afficher uniquement les lignes ayant des arrêts accessibles en toute autonomie.

## App

**[https://www.transports-accessibles-idf.fr/](https://www.transports-accessibles-idf.fr/)**

Site statique (MapLibre + PMTiles), mis à jour automatiquement chaque semaine.

## Branches

- **`main`** — production. Déployée automatiquement sur GitHub Pages via GitHub Actions (voir `.github/workflows/build-deploy.yml`) : téléchargement des données → traitement → tests → déploiement, chaque semaine et à chaque push.
- **`dev`** — développement en cours ; fusionnée dans `main` une fois les changements validés.
- **`streamlit-app`** — ancien prototype [Streamlit](https://accessibilite-transports-ile-de-france.streamlit.app/), archivé.

## Développement

Le développement se fait sur `dev`.

Créer l'environnement virtuel et installer les dépendances :

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip  # --group nécessite pip >= 25.1
pip install --group dev
```

Télécharger les données, les préparer, puis générer les "tuiles" et les pages du site :

```bash
python src/download_data.py
python src/prepare_data.py
python src/build_contacts.py
python src/build_tiles.py   # nécessite tippecanoe
python src/build_site.py
```

Puis lancer le site en local :

```bash
cd site && python -m RangeHTTPServer 8123
```

Et ouvrir http://localhost:8123 

## Sources des données

Données fournies par [Île-de-France Mobilités](https://data.iledefrance-mobilites.fr) en open data ([licences](https://data.iledefrance-mobilites.fr/pages/licences/)):

- Données géographiques :
  - [Tracés des lignes](https://data.iledefrance-mobilites.fr/explore/dataset/traces-des-lignes-de-transport-en-commun-idfm/information/) (ODbL)
  - [Arrêts des lignes](https://data.iledefrance-mobilites.fr/explore/dataset/arrets-lignes/information) (ODbL)
  - [Entrées des gares et stations de métro](https://data.iledefrance-mobilites.fr/explore/dataset/acces/information/) (Licence Ouverte)
- Description des lignes et des gares :
  - [Référentiel des lignes](https://data.iledefrance-mobilites.fr/explore/dataset/referentiel-des-lignes/information/) (ODbL)
  - [Rattachement des entrées à leur gare ou station](https://data.iledefrance-mobilites.fr/explore/dataset/relations-acces/information/) (Licence Ouverte)
  - [Rattachement des quais et arrêts à leur gare ou station](https://data.iledefrance-mobilites.fr/explore/dataset/relations/information/) (Licence Ouverte)
  - [Gares et stations du réseau ferré par ligne](https://data.iledefrance-mobilites.fr/explore/dataset/emplacement-des-gares-idf/information/) (Licence Ouverte)
  - [Liste des transporteurs](https://data.iledefrance-mobilites.fr/explore/dataset/liste-transporteurs/information/) (Licence Ouverte)
- Données d'accessibilité :
  - [Accessibilité des arrêts bus](https://data.iledefrance-mobilites.fr/explore/dataset/sdap-arrets-associes/information/) (ODbL)
  - [Accessibilité en gare](https://data.iledefrance-mobilites.fr/explore/dataset/accessibilite-en-gare/information/) (Licence Ouverte)

## Licence

Le code de ce dépôt est distribué sous licence [MIT](LICENSE).

Note : les données sources restent soumises à leurs licences respectives (ODbL et Licence Ouverte Etalab), indépendamment de la licence du code.

## 🤖 Assistance IA

Ce projet a été co-développé avec [Claude Code](https://claude.com/claude-code), l'assistant de programmation d'Anthropic. Le logo du site a été généré avec [ChatGPT Images](https://chatgpt.com/fr-FR/images/).
