"""
La boucle de l'agent : le modèle lit la question, appelle des outils, lit leurs résultats,
et recommence jusqu'à pouvoir répondre.

Le modèle est joint par l'API « compatible OpenAI », que proposent aussi bien Ollama (en local)
que Groq (en ligne) : on change de fournisseur avec trois variables d'environnement, sans
toucher au code.

    LLM_BASE_URL   http://localhost:11434/v1 (Ollama, par défaut) ou https://api.groq.com/openai/v1
    LLM_API_KEY    « ollama » en local ; la clé Groq en ligne (jamais dans le code ni dans le dépôt)
    LLM_MODEL      qwen3.5:4b par défaut
    LLM_EXTRA      options propres au fournisseur, en JSON (ex. {"reasoning_effort": "none"})
    LLM_MAX_TOKENS longueur maximale d'une réponse du modèle (1000 par défaut ; Groq gratuit l'exige)
"""
import datetime as dt
import json
import logging
import os
import time

from openai import OpenAI

from app import outils, verification

log = logging.getLogger(__name__)

MAX_ETAPES = 6           # appels au modèle par question, au plus (garde-fou contre les boucles)
MAX_HISTORIQUE = 6       # messages précédents gardés (3 échanges)
MAX_CARACTERES = 2000    # longueur maximale d'un message précédent


CORRECTION = ("[Vérification automatique] Ces chiffres de ta réponse ne viennent d'aucun résultat d'outil : {}. "
              "Appelle les outils qui les donnent, ou retire-les, puis réécris ta réponse complète. "
              "Ne mentionne pas cette vérification.")


def _lire_fichier_env(chemin=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")):
    """Charge un fichier .env local (CLE=valeur par ligne) sans écraser les variables déjà définies."""
    if not os.path.exists(chemin):
        return
    with open(chemin, encoding="utf-8") as f:
        for ligne in f:
            ligne = ligne.strip()
            if ligne and not ligne.startswith("#") and "=" in ligne:
                cle, valeur = ligne.split("=", 1)
                os.environ.setdefault(cle.strip(), valeur.strip())


_lire_fichier_env()


def configuration():
    return {
        "base_url": os.environ.get("LLM_BASE_URL", "http://localhost:11434/v1"),
        "api_key": os.environ.get("LLM_API_KEY", "ollama"),
        "modele": os.environ.get("LLM_MODEL", "qwen3.5:4b"),
        "extra": json.loads(os.environ.get("LLM_EXTRA", '{"reasoning_effort": "none"}')),
        "max_tokens": int(os.environ.get("LLM_MAX_TOKENS", "1000")),
    }


def prompt_systeme(aujourdhui=None):
    aujourdhui = aujourdhui or dt.date.today()
    return f"""Tu es un analyste de données. Tu réponds en français aux questions sur la fréquentation du \
réseau ferré d'Île-de-France (métro, RER, Transilien, tram), mesurée par le nombre de validations \
(entrées) par jour, d'après les données ouvertes d'Île-de-France Mobilités.

Données disponibles : du {outils.DEBUT_DONNEES:%d/%m/%Y} au {outils.FIN_DONNEES:%d/%m/%Y}, pour le réseau entier et \
10 grands pôles ({", ".join(outils.PERIMETRES[1:])}). Pas d'autres stations, pas de données par ligne ni par heure.
Prévisions : un modèle de gradient boosting prévoit les validations de J+1 à J+7, avec une fourchette \
à 80 %. Ses prévisions ne sont disponibles que sur la période de test, du {outils.DEBUT_TEST:%d/%m/%Y} au {outils.FIN_TEST:%d/%m/%Y} : \
tu ne peux pas prévoir l'avenir.
Nous sommes le {aujourdhui:%d/%m/%Y}.

Règles :
- Tout chiffre de ta réponse doit venir d'un résultat d'outil de cette conversation. N'invente jamais un chiffre \
et ne fais pas de calcul de tête : si un outil peut le calculer, appelle-le.
- Si la question sort de ces données, dis-le simplement, sans appeler d'outil.
- Si un résultat contient des « avertissements », mentionne-les dans ta réponse.
- Si on demande si le trafic, la fréquentation ou le nombre de voyageurs a changé d'une année à l'autre, ne commence pas par « oui » ou « non » : commence par « Les validations ont augmenté (ou baissé) de X %, mais ces données ne permettent pas de conclure sur le trafic réel ».
- Pour « avant Covid » sans autre précision, compare 2019 à 2025 (dernière année complète).
- Parle de « validations », pas de « personnes » ni de « voyageurs » : un voyageur peut valider plusieurs fois.
- Quand un résultat contient un champ « lecture », reprends ses noms de périodes tels quels (par exemple « 2025 comparé à 2024 ») : ne les reformule pas en dates.
- Réponds en 2 à 5 phrases, avec la période exacte. Écris les grands nombres avec des espaces \
(5 911 396) ou en millions (5,9 millions)."""


def _client(config):
    # Les quotas gratuits demandent souvent d'attendre une ou deux secondes (erreur 429) : le SDK
    # réessaie lui-même en respectant le délai indiqué.
    return OpenAI(base_url=config["base_url"], api_key=config["api_key"], timeout=180, max_retries=3)


def _historique_propre(historique):
    """Ne garde que des messages texte user/assistant récents : l'historique vient du navigateur."""
    propres = []
    for m in (historique or [])[-MAX_HISTORIQUE:]:
        if isinstance(m, dict) and m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str):
            propres.append({"role": m["role"], "content": m["content"][:MAX_CARACTERES]})
    return propres


def _sources_historique(historique):
    """Chiffres des échanges précédents que la réponse peut reprendre, sauf ceux déjà signalés comme non vérifiés :
    sinon, un chiffre inventé deviendrait « vérifié » à la question suivante."""
    sources = set()
    for m in (historique or [])[-MAX_HISTORIQUE:]:
        if isinstance(m, dict) and m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str):
            douteux = verification.valeurs_sources(m.get("chiffres_non_verifies") or [])
            sources |= verification.valeurs_sources(m["content"][:MAX_CARACTERES]) - douteux
    return sources


def repondre(question, historique=None, config=None, client=None):
    """Répond à une question. Renvoie la réponse, les outils appelés (pour les montrer) et des mesures."""
    config = config or configuration()
    client = client or _client(config)
    messages = [{"role": "system", "content": prompt_systeme()}, *_historique_propre(historique),
                {"role": "user", "content": question}]
    etapes, debut = [], time.perf_counter()
    jetons = {"entree": 0, "sortie": 0}
    # Les chiffres que la réponse a le droit de citer : ceux des outils (ajoutés au fur et à mesure),
    # de la question, des échanges précédents, et la fourchette à 80 % décrite dans le prompt.
    sources = _sources_historique(historique) | verification.valeurs_sources(question) | {80.0}
    corrections = 0

    def fin(texte, appels, non_verifies=()):
        return {"reponse": texte, "etapes": etapes, "appels_modele": appels, "jetons": jetons,
                "chiffres_non_verifies": list(non_verifies), "corrections": corrections,
                "duree_s": round(time.perf_counter() - debut, 1), "modele": config["modele"]}

    for appel in range(MAX_ETAPES):
        dernier = appel == MAX_ETAPES - 1
        reponse = client.chat.completions.create(
            model=config["modele"], messages=messages, tools=outils.SCHEMAS, max_tokens=config.get("max_tokens"),
            tool_choice="none" if dernier else "auto", extra_body=config["extra"] or None)
        if reponse.usage:
            jetons["entree"] += reponse.usage.prompt_tokens or 0
            jetons["sortie"] += reponse.usage.completion_tokens or 0
        message = reponse.choices[0].message

        if not message.tool_calls:
            texte = (message.content or "").strip() or "Je n'ai pas réussi à formuler de réponse."
            non_verifies = verification.chiffres_non_verifies(texte, sources)
            if non_verifies and corrections == 0 and not dernier:
                # Une seule seconde chance : on montre au modèle les chiffres qu'aucun outil n'a donnés.
                corrections += 1
                log.info("chiffres non vérifiés, correction demandée : %s", non_verifies)
                messages += [{"role": "assistant", "content": texte},
                             {"role": "user", "content": CORRECTION.format(", ".join(non_verifies))}]
                continue
            return fin(texte, appel + 1, non_verifies)

        messages.append({"role": "assistant", "content": message.content or "",
                         "tool_calls": [{"id": tc.id, "type": "function",
                                         "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                                        for tc in message.tool_calls]})
        for tc in message.tool_calls:
            resultat = outils.executer(tc.function.name, tc.function.arguments)
            log.info("outil %s %s -> %s", tc.function.name, tc.function.arguments,
                     "erreur" if "erreur" in resultat else "ok")
            etapes.append({"outil": tc.function.name, "arguments": _lire(tc.function.arguments),
                           "resultat": resultat})
            verification.valeurs_sources(resultat, sources)
            messages.append({"role": "tool", "tool_call_id": tc.id,
                             "content": json.dumps(resultat, ensure_ascii=False, separators=(",", ":"))})

    # tool_choice="none" au dernier appel : on n'arrive ici que si le modèle l'a ignoré
    return fin("Je n'ai pas réussi à répondre en un nombre raisonnable d'étapes. Reformulez la question ?", MAX_ETAPES)


def _lire(arguments):
    try:
        return json.loads(arguments) if isinstance(arguments, str) else arguments
    except json.JSONDecodeError:
        return arguments


if __name__ == "__main__":
    import sys

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    r = repondre(" ".join(sys.argv[1:]) or "Quel pôle est le plus fréquenté en 2025 ?")
    for e in r["etapes"]:
        print(f"-> {e['outil']}({json.dumps(e['arguments'], ensure_ascii=False)})")
    print(f"\n{r['reponse']}\n\n({r['appels_modele']} appels au modèle, {r['corrections']} correction(s), "
          f"{r['jetons']} jetons, {r['duree_s']} s)")
    if r["chiffres_non_verifies"]:
        print("Chiffres non vérifiés :", ", ".join(r["chiffres_non_verifies"]))
