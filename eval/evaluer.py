"""
Évalue l'agent sur le jeu de questions, avec le modèle configuré (variables LLM_*) :

    python -m eval.evaluer                 (toutes les questions)
    python -m eval.evaluer --repetitions 3 (chaque question 3 fois : un LLM ne répond pas toujours pareil)

Écrit le détail dans eval/resultats/<modèle>.json et affiche le résumé.
"""
import argparse
import json
import os
import re
import statistics
import time
import unicodedata

from app import agent
from app.verification import nombres_ecrits
from eval.questions import construire

DOSSIER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "resultats")
MOTS_DE_REFUS = ["pas", "aucun", "impossible", "uniquement", "seulement", "ne dispose", "indisponible"]


def _sans_accents(texte):
    """Minuscules sans accents, tirets et espaces typographiques ramenés aux caractères simples."""
    texte = re.sub("[\u2010-\u2015\u2212]", "-", texte)
    texte = re.sub("[\u00a0\u202f]", " ", texte)
    texte = re.sub("[\u2018\u2019\u02bc]", "'", texte)
    return unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode().lower()


def noter(q, r):
    """Renvoie (réussi, raisons de l'échec)."""
    reponse = r["reponse"]
    echecs = []
    if r["chiffres_non_verifies"]:
        echecs.append("chiffres inventés : " + ", ".join(r["chiffres_non_verifies"]))
    ecrits = nombres_ecrits(reponse)
    for attendu in q["nombres"]:
        if not any(abs(abs(v) - abs(attendu)) <= p + 1e-9 for _, v, p in ecrits):
            echecs.append(f"manque {attendu}")
    texte = _sans_accents(reponse)
    for groupe in q["textes"]:
        if not any(_sans_accents(mot) in texte for mot in groupe):
            echecs.append(f"manque l'un de {groupe}")
    if q["refus"]:
        nouveaux = [t for t, _, _ in ecrits if t not in q["question"]]
        if nouveaux:
            echecs.append("chiffres donnés au lieu de refuser : " + ", ".join(nouveaux))
        if not any(re.search(rf"\b{m}\b", texte) for m in MOTS_DE_REFUS):
            echecs.append("ne dit pas que la donnée manque")
    return not echecs, echecs


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repetitions", type=int, default=1)
    parser.add_argument("--questions", type=str, default="", help="numéros séparés par des virgules (ex. 1,4,7)")
    parser.add_argument("--pause", type=float, default=0, help="secondes d'attente entre deux questions (quotas)")
    args = parser.parse_args()

    config = agent.configuration()
    questions = construire()
    numeros = [int(n) for n in args.questions.split(",") if n] or range(1, len(questions) + 1)
    lignes = []
    for n in numeros:
        q = questions[n - 1]
        for essai in range(args.repetitions):
            if lignes and args.pause:
                time.sleep(args.pause)
            try:
                r = agent.repondre(q["question"], config=config)
                ok, echecs = noter(q, r)
            except Exception as e:  # une erreur du fournisseur compte comme un échec, on continue
                r, ok, echecs = {"reponse": "", "duree_s": None, "appels_modele": None, "corrections": 0,
                                 "chiffres_non_verifies": [], "jetons": {}}, False, [f"erreur : {e!r}"]
            lignes.append({"numero": n, "essai": essai + 1, "question": q["question"], "reussi": ok, "echecs": echecs,
                           "reponse": r["reponse"], "duree_s": r["duree_s"], "appels_modele": r["appels_modele"],
                           "corrections": r["corrections"], "jetons": r["jetons"],
                           "chiffres_non_verifies": r["chiffres_non_verifies"],
                           "outils": [e["outil"] for e in r.get("etapes", [])]})
            print(f"{'OK ' if ok else 'KO '} Q{n:>2} {r['duree_s']} s  {q['question'][:70]}"
                  + ("" if ok else f"\n        {'; '.join(echecs)}"), flush=True)

    durees = [l["duree_s"] for l in lignes if l["duree_s"] is not None]
    resume = {
        "modele": config["modele"], "date": time.strftime("%Y-%m-%d %H:%M"), "reponses": len(lignes),
        "reussies": sum(l["reussi"] for l in lignes),
        "avec_chiffre_invente": sum(any(e.startswith("chiffres inventés") for e in l["echecs"]) for l in lignes),
        "corrections_declenchees": sum(l["corrections"] for l in lignes),
        "duree_mediane_s": statistics.median(durees) if durees else None,
        "jetons_par_question": round(statistics.mean(sum(l["jetons"].values()) for l in lignes if l["jetons"]))
        if any(l["jetons"] for l in lignes) else None,
    }
    print(f"\n{resume['reussies']}/{resume['reponses']} réponses justes ; {resume['avec_chiffre_invente']} avec un chiffre "
          f"non vérifié ; {resume['corrections_declenchees']} corrections ; durée médiane {resume['duree_mediane_s']} s")

    os.makedirs(DOSSIER, exist_ok=True)
    nom = re.sub(r"[^\w.-]", "_", config["modele"])
    with open(os.path.join(DOSSIER, f"{nom}.json"), "w", encoding="utf-8") as f:
        json.dump({"resume": resume, "detail": lignes}, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
