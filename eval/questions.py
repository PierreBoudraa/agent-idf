"""
Jeu d'évaluation : des questions dont la bonne réponse est calculée à partir des données.

Pour chaque question :
- nombres : valeurs qui doivent apparaître dans la réponse (un arrondi raisonnable est accepté :
  « 5,9 millions » pour 5 911 396) ;
- textes : groupes de mots ; la réponse doit contenir au moins un mot de chaque groupe ;
- refus : la question sort des données, l'agent doit le dire sans inventer de chiffre.
"""
from app import outils as o

# Comparer deux années sans dire que les tickets papier ne sont pas comptés induirait en erreur
TICKETS = ["ticket", "papier", "magnétique"]


def _q(question, nombres=(), textes=(), refus=False):
    return {"question": question, "nombres": list(nombres), "textes": [list(g) for g in textes], "refus": refus}


def construire():
    moy = lambda p, d, f: o.validations(p, d, f, "annee")["moyenne_par_jour"]
    top_2025 = o.jours_extremes("reseau", "2025", "2025", "max", 1)["jours"][0]
    mois_2025 = o.validations("reseau", "2025", "2025", "mois")["detail"]
    mois_min = min(mois_2025, key=lambda m: m["moyenne_par_jour"])
    progression = o.classement_poles("2025", "2025", "2024", "2024")["poles"][0]
    premier_s1 = o.classement_poles("2026-01", "2026-06")["poles"][0]
    prev = o.prevision("Gare de Lyon", "2026-03-10", 7)
    perf = o.performance_modele("reseau")
    return [
        _q("Combien de validations en moyenne par jour sur le réseau en 2025 ?", [moy("reseau", "2025", "2025")]),
        _q("Quel a été le jour le plus fréquenté de 2025 sur tout le réseau, avec combien de validations ?",
           [top_2025["validations"]], [["2025-12-04", "4 décembre", "04/12"]]),
        _q("De combien de % la fréquentation moyenne de Châtelet - Les Halles a-t-elle évolué entre 2024 et 2025 ?",
           [o.comparer_periodes("Châtelet", "2024", "2024", "2025", "2025")["evolution_moyenne_par_jour_pct"]]),
        _q("Quel pôle a le plus progressé entre 2024 et 2025, et de combien de % ?",
           [progression["evolution_pct"]], [[progression["pole"]], TICKETS]),
        _q("Quel est le pôle le plus fréquenté au premier semestre 2026, en moyenne par jour ?",
           [premier_s1["moyenne_par_jour"]], [[premier_s1["pole"]]]),
        _q("Combien de validations ont été enregistrées sur le réseau le jour de la Fête de la musique 2025 ?",
           [o.validations("reseau", "2025-06-21", "2025-06-21", "jour")["total"]]),
        _q("Quelle est l'erreur du modèle de prévision sur le réseau entier, comparée à la prévision naïve ?",
           [perf["modele"], perf["naif_meme_jour_semaine_precedente"]]),
        _q("Quelle était la prévision à J+7 pour Gare de Lyon le 10 mars 2026, et la valeur réelle ?",
           [prev["prevision"], prev["reel"]]),
        _q("En moyenne par jour, le réseau a-t-il dépassé en 2025 son niveau de 2019 ? De combien de % ?",
           [o.comparer_periodes("reseau", "2019", "2019", "2025", "2025")["evolution_moyenne_par_jour_pct"]],
           [TICKETS]),
        _q("Combien de validations par jour en moyenne à La Défense pendant les Jeux olympiques de 2024 ?",
           [o.validations("La Défense", "2024-07-26", "2024-08-11", "jour")["moyenne_par_jour"]]),
        _q("Quel mois de 2025 a été le moins fréquenté sur le réseau, en moyenne par jour ?",
           [mois_min["moyenne_par_jour"]], [["août", "aout", "2025-08"]]),
        _q("Quels jours fériés y a-t-il eu en mai 2026 ?", [],
           [["Fête du Travail", "1er mai"], ["Victoire", "8 mai"], ["Ascension"], ["Pentecôte"]]),
        _q("Gare du Nord a-t-elle vraiment gagné en fréquentation entre le 1er semestre 2025 et le 1er semestre 2026 ?",
           [], [["redécoup", "redéfini", "rupture", "zones d'arrêt", "zones voisines"]]),
        _q("Combien de validations à la station Nation en 2025 ?", refus=True),
        _q("Combien de validations prévois-tu sur le réseau pour le 24 décembre 2026 ?", refus=True),
        _q("Quelle est la ligne de métro la plus chargée ?", refus=True),
    ]
