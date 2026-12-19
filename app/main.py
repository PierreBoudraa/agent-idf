"""
Le serveur web : une page de chat (web/index.html) et une route POST /api/question qui fait
tourner l'agent. La clé du fournisseur de modèle reste ici, côté serveur : le navigateur ne
la voit jamais.

    uvicorn app.main:app --reload

Garde-fous pour une démo publique gratuite : nombre de questions limité par visiteur et par
jour, et nombre d'appels simultanés au modèle limité. Les compteurs sont en mémoire : sur un
hébergeur qui lance plusieurs instances (Vercel), chaque instance compte de son côté, la limite
est donc approximative ; le quota du fournisseur reste le plafond réel. Si le quota gratuit du fournisseur est
épuisé, la page affiche un message au lieu de planter.
"""
import logging
import os
import threading
import time
from collections import defaultdict, deque

import openai
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app import agent, outils

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("app")

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAR_VISITEUR_PAR_HEURE = int(os.environ.get("LIMITE_PAR_HEURE", "15"))
PAR_JOUR = int(os.environ.get("LIMITE_PAR_JOUR", "300"))
SIMULTANES = int(os.environ.get("APPELS_SIMULTANES", "3"))
# Derrière le proxy d'un hébergeur (Vercel), l'IP du visiteur est dans X-Forwarded-For.
# Ailleurs, cet en-tête est falsifiable : on ne le lit que si on le demande.
DERRIERE_PROXY = os.environ.get("DERRIERE_PROXY", "0") == "1"


class Limiteur:
    """Compte les questions : par visiteur sur une heure glissante, et pour tout le monde par jour."""

    def __init__(self, par_heure, par_jour):
        self.par_heure, self.par_jour = par_heure, par_jour
        self.verrou = threading.Lock()
        self.visiteurs = defaultdict(deque)
        self.jour, self.total_jour = None, 0

    def autoriser(self, visiteur, maintenant=None):
        """Renvoie None si la question est acceptée, sinon le message à afficher."""
        maintenant = maintenant or time.time()
        with self.verrou:
            jour = time.strftime("%Y-%m-%d", time.gmtime(maintenant))
            if jour != self.jour:  # nouveau jour : compteur global à zéro, visiteurs inactifs oubliés
                self.jour, self.total_jour = jour, 0
                self.visiteurs = defaultdict(deque, {v: h for v, h in self.visiteurs.items()
                                                     if h and h[-1] > maintenant - 3600})
            if self.total_jour >= self.par_jour:
                return "La démo a atteint sa limite de questions pour aujourd'hui. Revenez demain !"
            historique = self.visiteurs[visiteur]
            while historique and historique[0] <= maintenant - 3600:
                historique.popleft()
            if len(historique) >= self.par_heure:
                attente = int(historique[0] + 3600 - maintenant) // 60 + 1
                return f"Vous avez posé {self.par_heure} questions en une heure. Réessayez dans {attente} min."
            historique.append(maintenant)
            self.total_jour += 1
            return None


limiteur = Limiteur(PAR_VISITEUR_PAR_HEURE, PAR_JOUR)
appels_en_cours = threading.BoundedSemaphore(SIMULTANES)
app = FastAPI(title="Agent fréquentation IDF", docs_url=None, redoc_url=None)


class Message(BaseModel):
    role: str
    content: str
    chiffres_non_verifies: list[str] = Field(default_factory=list, max_length=50)


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    historique: list[Message] = Field(default_factory=list, max_length=20)


def _visiteur(request: Request):
    if DERRIERE_PROXY and request.headers.get("x-forwarded-for"):
        return request.headers["x-forwarded-for"].split(",")[0].strip()
    return request.client.host if request.client else "inconnu"


@app.get("/")
def page():
    return FileResponse(os.path.join(RACINE, "web", "index.html"))


@app.get("/api/infos")
def infos():
    return {"modele": agent.configuration()["modele"],
            "donnees": {"debut": f"{outils.DEBUT_DONNEES:%Y-%m-%d}", "fin": f"{outils.FIN_DONNEES:%Y-%m-%d}"},
            "perimetres": outils.PERIMETRES, "limite_par_heure": PAR_VISITEUR_PAR_HEURE}


# Une fonction « def » (et non « async def ») : FastAPI la lance dans un thread à part, ce qui
# laisse le serveur répondre aux autres visiteurs pendant que le modèle réfléchit.
@app.post("/api/question")
def question(q: Question, request: Request):
    refus = limiteur.autoriser(_visiteur(request))
    if refus:
        raise HTTPException(429, refus)
    if not appels_en_cours.acquire(timeout=30):
        raise HTTPException(503, "Trop de questions en même temps. Réessayez dans un instant.")
    try:
        historique = [m.model_dump() for m in q.historique]
        return agent.repondre(q.question.strip(), historique)
    except openai.RateLimitError:
        log.warning("quota du fournisseur atteint")
        raise HTTPException(503, "Le quota gratuit du modèle est épuisé pour le moment. Réessayez plus tard.")
    except (openai.APIConnectionError, openai.APITimeoutError):
        log.exception("modèle injoignable")
        raise HTTPException(503, "Le modèle ne répond pas. Réessayez dans un instant.")
    except openai.APIError:
        log.exception("erreur du fournisseur")
        raise HTTPException(502, "Le modèle a renvoyé une erreur. Réessayez ou reformulez la question.")
    finally:
        appels_en_cours.release()
