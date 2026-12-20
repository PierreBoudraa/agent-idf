# Agent IA : la fréquentation du métro et du RER en questions

On pose une question en français (« Quel pôle a le plus progressé entre 2024 et 2025 ? », « Le modèle avait-il bien prévu le 1er mai 2026 ? »). Un agent LLM choisit les outils Python à appeler sur les données d'Île-de-France Mobilités, lit leurs résultats et répond avec des chiffres vérifiables.

**Le modèle ne calcule rien lui-même : chaque chiffre de la réponse vient d'un outil, et un vérificateur automatique repère ceux qui n'en viennent pas.**

**[Essayer la démo](https://agent-idf.vercel.app)** (le premier chargement après une période sans visite prend une vingtaine de secondes).

Les données et le modèle de prévision viennent de mon projet précédent, [frequentation-idf](https://github.com/PierreBoudraa/frequentation-idf) (validations quotidiennes 2015 - juin 2026, prévision J+1 à J+7).

## Résultats

Jeu d'évaluation de 16 questions dont la réponse est calculée à partir des données : 13 questions chiffrées (moyennes, classements, prévisions, calendrier, rupture de série) et 3 questions hors données, où l'agent doit dire qu'il ne sait pas au lieu d'inventer.

| Modèle | Où | Réponses justes | Durée médiane | Jetons par question |
|---|---|---|---|---|
| qwen3.5:4b | en local (Ollama, GTX 1650) | 14 / 16 | 64 s | 5 450 |
| qwen3.8-27b | Groq, offre gratuite | 16 / 16 | 17 s | 5 130 |
| **gpt-oss-120b** | Groq, offre gratuite | **15 / 16** | **0,7 s** | **3 470** |

La démo utilise gpt-oss-120b, réévalué le 19 décembre 2026 après l'ajout de l'avertissement sur les tickets papier, que deux questions exigent maintenant. Les deux autres modèles ont été évalués le 8 décembre, sur la version précédente. La réponse comptée fausse pour gpt-oss-120b était juste : le vérificateur avait pris la date « 21 06 2025 » pour un nombre inventé. Il est corrigé depuis, mais le score mesuré est gardé.

- **Le petit modèle invente des chiffres.** Sur une question, qwen3.5:4b a produit une liste entière de valeurs par pôle sans avoir appelé l'outil correspondant. C'est ce qui a motivé le vérificateur (ci-dessous) : il a repéré ces chiffres, puis signalé à l'utilisateur ceux que le modèle n'a pas su corriger.
- **Les grands modèles sont justes sur presque tout le jeu**, y compris les refus (« station Nation », « prévision pour Noël 2026 », « ligne la plus chargée ») et la question piège sur Gare du Nord, dont la hausse de +84 % en 2026 vient d'un redécoupage des zones d'arrêt.
- **La démo utilise gpt-oss-120b** : presque aussi juste, une vingtaine de fois plus rapide et moins gourmand en jetons, ce qui compte avec un quota gratuit de 8 000 jetons par minute.

Limites : 16 questions, c'est peu, et je les ai écrites moi-même. Les réponses d'un LLM varient d'une exécution à l'autre (l'option `--repetitions` relance chaque question plusieurs fois). Le vérificateur contrôle les chiffres, pas les raisonnements : une phrase interprétative non fondée passe, de même qu'un « hausse » écrit à la place de « baisse », car le signe n'est pas comparé. Pour limiter ce risque, les outils comparent toujours de la période la plus ancienne à la plus récente et indiquent « hausse » ou « baisse ». Le détail des réponses est dans [eval/resultats/](eval/resultats/).

## Fonctionnement

```
question ──> modèle (Ollama en local / Groq en ligne)
                │  appelle des outils          ▲  résultats JSON
                ▼                              │
           outils Python (pandas) ─────────────┘
                │
réponse ──> vérificateur de chiffres ──> chiffre introuvable ? une seconde chance au modèle,
                                         puis avertissement visible si le chiffre reste
```

### Les outils ([app/outils.py](app/outils.py))

| Outil | Ce qu'il renvoie |
|---|---|
| `validations` | total, moyenne par jour et détail par jour, semaine, mois ou année |
| `jours_extremes` | jours les plus ou les moins fréquentés, avec férié, vacances ou événement |
| `comparer_periodes` | moyenne par jour de deux périodes et évolution en % |
| `classement_poles` | les 10 pôles classés par fréquentation ou par évolution |
| `infos_calendrier` | jours fériés, ponts, vacances scolaires (zone C), événements |
| `prevision` | prévision du modèle, fourchette à 80 % et valeur réelle (test : 1er semestre 2026) |
| `performance_modele` | erreur du modèle et des prévisions naïves, par horizon et par type de jour |

Choix qui rendent l'agent fiable avec un petit modèle :

- **Arguments tolérants** : « chatelet », « Châtelet-Les Halles » ou « les halles » désignent le même pôle ; « 2025 » ou « 2025-05 » valent pour une période entière.
- **Erreurs renvoyées comme résultats** : un pôle inconnu ou une date hors des données renvoie un message qui dit comment corriger l'appel, et le modèle réessaie au lieu de planter.
- **Avertissements intégrés aux données** : un outil qui compare des périodes de part et d'autre d'une rupture connue (Gare du Nord en 2026, Covid), ou deux années différentes, le signale dans son résultat, et le prompt demande au modèle de le répéter.
- **Résultats compacts** : au-delà de 40 lignes, le détail est omis mais le total et la moyenne restent. Un résultat trop long remplit le contexte du modèle et consomme le quota.

### Le vérificateur de chiffres ([app/verification.py](app/verification.py))

Il extrait chaque nombre de la réponse (« 5 911 396 », « 5,9 millions », « -19,5 % ») et cherche une valeur des résultats d'outils qui, arrondie de la même façon, lui est égale. « 2,86 millions » est accepté pour 2 860 496, mais « 2,46 M » ne l'est pas pour 2 470 887. Les années, les dates et les petits entiers (« 3 jours ») sont ignorés.

Si un chiffre est introuvable, le modèle reçoit la liste et une seconde chance. S'il insiste, la page affiche un avertissement sous la réponse. Un chiffre signalé reste non vérifié aux questions suivantes : il ne peut pas devenir une « source » parce qu'il figure dans l'historique.

### Le serveur ([app/main.py](app/main.py))

FastAPI : une page de chat (`web/index.html`) et `POST /api/question`. La clé du fournisseur reste côté serveur. Pour une démo publique gratuite :

- 15 questions par heure et par visiteur, 300 par jour au total, 3 appels simultanés au modèle (compteurs en mémoire : approximatifs quand l'hébergeur lance plusieurs instances, le quota de Groq restant le plafond réel) ;
- quand Groq demande d'attendre une ou deux secondes (erreur 429), le client réessaie ; si le quota est vraiment épuisé, la page l'explique au lieu de planter ;
- l'historique de conversation envoyé par le navigateur est filtré (rôles user/assistant seulement, longueur bornée).

Sous chaque réponse, la page montre les outils appelés, leurs arguments et leurs résultats bruts : on peut vérifier d'où vient chaque chiffre.

## Lancer le projet

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows ; source .venv/bin/activate ailleurs
pip install -r requirements-dev.txt
```

**En local, sans compte ni clé**, avec [Ollama](https://ollama.com) :

```bash
ollama pull qwen3.5:4b
uvicorn app.main:app --port 8765   # puis http://localhost:8765
```

**Avec Groq** (gratuit, sans carte bancaire) : copier `.env.example` en `.env`, y mettre la clé créée sur console.groq.com et `LLM_MODEL=openai/gpt-oss-120b`. Le fichier `.env` n'est jamais versionné.

En ligne de commande :

```bash
python -m app.agent "Quel pôle a le plus progressé entre 2024 et 2025 ?"
```

Tests et évaluation :

```bash
pytest                                      # 78 tests, sans réseau ni LLM (faux modèle)
python -m eval.evaluer --pause 20           # appelle le vrai modèle configuré
```

Les données de `data/` sont produites par `python scripts/export_donnees.py` à partir du projet frequentation-idf.

## Déploiement (Vercel, offre gratuite)

Vercel détecte l'application FastAPI dans `app/main.py` et installe `requirements.txt`. Dans les réglages du projet Vercel, définir les variables d'environnement : `LLM_BASE_URL=https://api.groq.com/openai/v1`, `LLM_API_KEY` (la clé Groq), `LLM_MODEL=openai/gpt-oss-120b`, `LLM_EXTRA={}` et `DERRIERE_PROXY=1` (pour lire l'IP du visiteur derrière le proxy de Vercel). Chaque push sur `main` redéploie.

## Structure

```
app/outils.py         les 7 outils et leur description pour le modèle
app/agent.py          la boucle : modèle <-> outils, vérification, nombre d'étapes borné
app/verification.py   le vérificateur de chiffres
app/main.py           le serveur FastAPI et les limites d'usage
web/index.html        la page de chat
eval/                 le jeu de questions, le correcteur et les résultats par modèle
tests/                tests des outils, du vérificateur, de la boucle et de l'API
data/                 validations quotidiennes, calendrier, prévisions et métriques du test
vercel.json           déploiement sur Vercel (app/main.py est le point d'entrée)
```

## Données

**Les validations ne comptent pas les tickets papier** ([documentation d'IDFM](https://data.iledefrance.fr/api/datasets/1.0/validations-reseau-surface-nombre-validations-par-jour-1er-trimestre/attachments/donnees_de_validation_pdf)). Leur remplacement par des cartes fait monter les validations sans hausse équivalente du nombre de voyageurs : +27 % entre 2019 et 2025 dans ces données, contre [+1,1 % par rapport à l'avant-Covid pour le métro selon les opérateurs](https://cdn.paris.fr/paris/2026/07/15/paris_ra2025-transports-en-commun-7-pages-06-07-copie-k95i.pdf). Les outils ajoutent donc un avertissement dès qu'ils comparent deux années, et l'évaluation vérifie que l'agent le mentionne.

Validations quotidiennes sur le réseau ferré : [Île-de-France Mobilités](https://data.iledefrance-mobilites.fr), licence ODbL. Vacances scolaires : ministère de l'Éducation nationale.
