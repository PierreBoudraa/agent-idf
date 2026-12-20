"""
Les outils que l'agent peut appeler. Chaque outil est une fonction Python ordinaire qui lit
les données de data/ et renvoie un dictionnaire (envoyé au modèle en JSON).

Le modèle ne calcule rien lui-même : tous les chiffres de ses réponses viennent d'ici.
Les erreurs (pôle inconnu, date hors des données...) sont renvoyées comme résultat, avec un
message qui dit comment corriger l'appel, pour que le modèle puisse réessayer.
"""
import difflib
import json
import logging
import os
import unicodedata

import pandas as pd

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
RESEAU = "Réseau entier"
log = logging.getLogger(__name__)
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MAX_LIGNES = 40  # au-delà, le détail est omis pour ne pas remplir le contexte du modèle


class ErreurOutil(Exception):
    """Erreur d'appel à montrer au modèle (il peut corriger ses arguments et réessayer)."""


# ---------------------------------------------------------------- données

def _charger():
    reseau = pd.read_csv(os.path.join(DATA_DIR, "reseau.csv"), parse_dates=["date"])
    reseau["perimetre"] = RESEAU
    poles = pd.read_csv(os.path.join(DATA_DIR, "poles.csv"), parse_dates=["date"]).rename(columns={"pole": "perimetre"})
    serie = pd.concat([reseau, poles], ignore_index=True).set_index(["perimetre", "date"])["validations"].sort_index()

    cal = pd.read_csv(os.path.join(DATA_DIR, "calendrier.csv"), parse_dates=["date"], keep_default_na=False)
    cal = cal.set_index("date")
    prev = pd.read_csv(os.path.join(DATA_DIR, "previsions.csv"), parse_dates=["date"])
    with open(os.path.join(DATA_DIR, "metriques.json"), encoding="utf-8") as f:
        metriques = json.load(f)
    perimetres = [RESEAU] + sorted(poles["perimetre"].unique())
    return serie, cal, prev, metriques, perimetres


SERIE, CAL, PREV, METRIQUES, PERIMETRES = _charger()
DEBUT_DONNEES = SERIE.index.get_level_values("date").min()
FIN_DONNEES = SERIE.index.get_level_values("date").max()
DEBUT_TEST, FIN_TEST = PREV["date"].min(), PREV["date"].max()


# ---------------------------------------------------------------- lecture des arguments

def _cle(texte):
    """« Châtelet-les Halles » -> « chateletleshalles » : pour comparer des noms écrits différemment."""
    t = unicodedata.normalize("NFKD", str(texte)).encode("ascii", "ignore").decode().lower()
    return "".join(c for c in t if c.isalnum())


ALIAS = {"reseau": RESEAU, "reseauentier": RESEAU, "total": RESEAU, "toutlereseau": RESEAU,
         "iledefrance": RESEAU, "idf": RESEAU, "chatelet": "Châtelet - Les Halles",
         "leshalles": "Châtelet - Les Halles", "defense": "La Défense", "saintmichel": "Saint-Michel Notre-Dame",
         "stlazare": "Saint-Lazare", "stmichel": "Saint-Michel Notre-Dame"}
ALIAS = {_cle(k): v for k, v in ALIAS.items()}


def perimetre_valide(nom):
    """Retrouve le périmètre officiel à partir d'un nom approximatif (accents, casse, tirets)."""
    if nom is None or str(nom).strip() == "":
        return RESEAU
    cle = _cle(nom)
    par_cle = {_cle(p): p for p in PERIMETRES}
    if cle in par_cle:
        return par_cle[cle]
    if cle in ALIAS:
        return ALIAS[cle]
    proches = [p for k, p in par_cle.items() if cle and (cle in k or k in cle)]
    if len(proches) == 1:
        return proches[0]
    proches = difflib.get_close_matches(cle, list(par_cle), n=1, cutoff=0.75)
    if proches:
        return par_cle[proches[0]]
    raise ErreurOutil(f"Périmètre inconnu : « {nom} ». Choix possibles : {', '.join(PERIMETRES)}. "
                      "Les autres stations ne sont pas disponibles.")


def date_valide(texte, fin=False):
    """Accepte AAAA-MM-JJ, AAAA-MM ou AAAA ; une date partielle de fin désigne le dernier jour."""
    s = str(texte).strip()
    try:
        if len(s) == 4 and s.isdigit():
            return pd.Timestamp(int(s), 12, 31) if fin else pd.Timestamp(int(s), 1, 1)
        if len(s) == 7 and s[4] == "-":
            debut = pd.Timestamp(s + "-01")
            return debut + pd.offsets.MonthEnd(0) if fin else debut
        return pd.Timestamp(s).normalize()
    except (ValueError, TypeError):
        raise ErreurOutil(f"Date illisible : « {texte} ». Format attendu : AAAA-MM-JJ (ou AAAA-MM, ou AAAA).")


def periode_valide(debut, fin):
    d, f = date_valide(debut), date_valide(fin if fin not in (None, "") else debut, fin=True)
    if f < d:
        raise ErreurOutil(f"La fin ({f:%Y-%m-%d}) est avant le début ({d:%Y-%m-%d}).")
    if f < DEBUT_DONNEES or d > FIN_DONNEES:
        raise ErreurOutil(f"Aucune donnée sur cette période : les données vont du {DEBUT_DONNEES:%Y-%m-%d} "
                          f"au {FIN_DONNEES:%Y-%m-%d}.")
    return max(d, DEBUT_DONNEES), min(f, FIN_DONNEES)


def _serie(perimetre, d, f):
    return SERIE.loc[perimetre].loc[d:f]


def _etiquette(date):
    """Ce qui distingue ce jour dans le calendrier : « férié (Noël) », « vacances (Vacances d'Été) »..."""
    if date not in CAL.index:
        return ""
    c = CAL.loc[date]
    tags = []
    if c["ferie"]:
        tags.append(f"férié ({c['nom_ferie']})")
    if c["pont"]:
        tags.append("pont")
    if c["vacances"]:
        tags.append(f"vacances ({c['nom_vacances']})")
    if c["evenement"]:
        tags.append(c["evenement"])
    return ", ".join(tags)


def _jour(date, valeur):
    ligne = {"date": f"{date:%Y-%m-%d}", "jour": JOURS[date.day_of_week], "validations": int(valeur)}
    etiquette = _etiquette(date)
    if etiquette:
        ligne["calendrier"] = etiquette
    return ligne


# Ruptures connues dans les séries : l'agent doit les signaler au lieu de les présenter comme
# de vraies évolutions.
RUPTURES = [
    ("Gare du Nord", pd.Timestamp("2026-01-01"),
     "Rupture de série : au 1er janvier 2026, IDFM a redécoupé les zones d'arrêt et Gare du Nord gagne environ "
     "90 000 validations par jour prises à des zones voisines. Une comparaison de part et d'autre de cette date "
     "ne mesure pas une vraie hausse de fréquentation."),
]
COVID = (pd.Timestamp("2020-03-01"), pd.Timestamp("2021-06-30"),
         "La période touche le Covid (mars 2020 - juin 2021 : confinements, couvre-feux, télétravail) : "
         "fréquentation exceptionnellement basse, à ne pas comparer telle quelle à une année normale.")
TITRES = ("Les validations ne comptent pas les tickets papier (magnétiques), remplacés peu à peu par des cartes : "
          "une partie de l'évolution d'une année à l'autre vient de ce changement. Ces données ne permettent donc pas "
          "de dire si le nombre de voyageurs ou le trafic a augmenté, ni s'il a retrouvé son niveau d'avant Covid : "
          "donner l'évolution des validations, et dire clairement qu'on ne peut pas conclure sur la fréquentation.")


def _avertissements(perimetres, periodes):
    """Avertissements utiles pour ces périmètres et ces périodes [(debut, fin), ...]."""
    debut, fin = min(d for d, _ in periodes), max(f for _, f in periodes)
    notes = [texte for pole, date, texte in RUPTURES
             if pole in perimetres and debut < date <= fin]
    if any(d <= COVID[1] and f >= COVID[0] for d, f in periodes):
        notes.append(COVID[2])
    if debut.year != fin.year and (fin - debut).days > 300:
        notes.append(TITRES)
    return notes


def _periode_coupee(debut, fin):
    """Avertit quand la période demandée dépasse les données : « 2026 » ne couvre que le 1er semestre, et le
    comparer à toute l'année 2025 mélangerait l'évolution et l'effet des saisons."""
    d, f = date_valide(debut), date_valide(fin if fin not in (None, "") else debut, fin=True)
    if d >= DEBUT_DONNEES and f <= FIN_DONNEES:
        return []
    return [f"Période incomplète : les données vont du {DEBUT_DONNEES:%d/%m/%Y} au {FIN_DONNEES:%d/%m/%Y}. Pour une "
            "comparaison juste, prendre les mêmes mois des deux années."]


def _avec_avertissements(resultat, perimetres, periodes, notes=()):
    notes = [*dict.fromkeys(notes), *_avertissements(perimetres, periodes)]
    if notes:
        resultat["avertissements"] = notes
    return resultat


def _pct(nouveau, ancien):
    return round(float(nouveau / ancien - 1) * 100, 1)


def _periode(d, f):
    return {"debut": f"{d:%Y-%m-%d}", "fin": f"{f:%Y-%m-%d}"}


MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
        "novembre", "décembre"]


def libelle(d, f):
    """Nom lisible d'une période : « 2025 », « 1er semestre 2026 », « mars 2026 », « du 26/07/2024 au 11/08/2024 ».
    Le modèle le recopie tel quel, ce qui lui évite de mal reformuler les dates."""
    fin_de_mois = f == f + pd.offsets.MonthEnd(0)
    if d.day == 1 and fin_de_mois and d.year == f.year:
        if d.month == 1 and f.month == 12:
            return str(d.year)
        if (d.month, f.month) in ((1, 6), (7, 12)):
            return f"{'1er' if d.month == 1 else '2e'} semestre {d.year}"
        if d.month == f.month:
            return f"{MOIS[d.month - 1]} {d.year}"
        return f"de {MOIS[d.month - 1]} à {MOIS[f.month - 1]} {d.year}"
    if d == f:
        return f"le {d:%d/%m/%Y}"
    return f"du {d:%d/%m/%Y} au {f:%d/%m/%Y}"


def comparaison(a, b):
    """« 2025 comparé à 2024 », « 2025 comparé à la période du 01/01/2015 au 31/12/2024 », « ... comparé au 21/06/2025 »."""
    if b.startswith("le "):
        b = "au " + b[3:]
        return f"{a} comparé {b}"
    if b.startswith(("du ", "de ")):
        b = "la période " + b
    return f"{a} comparé à {b}"


# ---------------------------------------------------------------- outils

def validations(perimetre=RESEAU, debut=None, fin=None, pas="jour"):
    perimetre = perimetre_valide(perimetre)
    if debut is None:
        raise ErreurOutil("Indique au moins « debut ».")
    d, f = periode_valide(debut, fin)
    s = _serie(perimetre, d, f)
    nb_jours_calendaires = (f - d).days + 1
    resultat = {"perimetre": perimetre, "periode": _periode(d, f), "jours_avec_donnees": int(len(s)),
                "total": int(s.sum()), "moyenne_par_jour": int(round(s.mean())) if len(s) else None}
    if len(s) < nb_jours_calendaires:
        resultat["jours_manquants"] = nb_jours_calendaires - len(s)

    codes = {"jour": None, "semaine": "W-SUN", "mois": "MS", "annee": "YS"}
    if pas not in codes:
        raise ErreurOutil(f"Pas inconnu : « {pas} ». Choix : jour, semaine, mois, annee.")
    if pas == "jour":
        lignes = [_jour(date, v) for date, v in s.items()]
    else:
        groupes = s.resample(codes[pas], label="left" if pas != "semaine" else "right")
        lignes = []
        for debut_groupe, g in groupes:
            if len(g) == 0:
                continue
            lignes.append({"debut": f"{g.index.min():%Y-%m-%d}", "fin": f"{g.index.max():%Y-%m-%d}",
                           "total": int(g.sum()), "moyenne_par_jour": int(round(g.mean())), "jours": int(len(g))})
    if len(lignes) > MAX_LIGNES:
        # Le total et la moyenne suffisent souvent : on les renvoie quand même, sans le détail.
        plus_grand = {"jour": "semaine ou mois", "semaine": "mois", "mois": "annee"}.get(pas, "annee")
        resultat["detail_omis"] = (f"{len(lignes)} lignes, c'est trop (maximum {MAX_LIGNES}) : pour un détail, "
                                   f"rappeler avec pas = {plus_grand} ou une période plus courte.")
    else:
        resultat["detail"] = lignes
    return _avec_avertissements(resultat, [perimetre], [(d, f)], _periode_coupee(debut, fin))


def jours_extremes(perimetre=RESEAU, debut=None, fin=None, sens="max", n=5, jours_ouvres_seulement=False):
    perimetre = perimetre_valide(perimetre)
    d, f = periode_valide(debut or DEBUT_DONNEES, fin or FIN_DONNEES)
    s = _serie(perimetre, d, f)
    if jours_ouvres_seulement:
        c = CAL.reindex(s.index)
        s = s[(s.index.day_of_week < 5) & ~c["ferie"].astype(bool) & ~c["pont"].astype(bool)]
    if sens not in ("max", "min"):
        raise ErreurOutil("sens doit valoir « max » (jours les plus fréquentés) ou « min ».")
    n = max(1, min(int(n), 10))
    choix = s.nlargest(n) if sens == "max" else s.nsmallest(n)
    resultat = {"perimetre": perimetre, "periode": _periode(d, f), "sens": sens,
                "jours_ouvres_seulement": bool(jours_ouvres_seulement),
                "moyenne_par_jour_sur_la_periode": int(round(s.mean())),
                "jours": [_jour(date, v) for date, v in choix.items()]}
    return _avec_avertissements(resultat, [perimetre], [(d, f)])


def comparer_periodes(perimetre=RESEAU, debut_a=None, fin_a=None, debut_b=None, fin_b=None):
    perimetre = perimetre_valide(perimetre)
    if debut_a is None or debut_b is None:
        raise ErreurOutil("Indique debut_a et debut_b (et fin_a, fin_b si les périodes durent plus d'un jour).")
    da, fa = periode_valide(debut_a, fin_a)
    db, fb = periode_valide(debut_b, fin_b)
    if da > db:  # toujours de la plus ancienne à la plus récente : le modèle inverse parfois A et B, donc le signe
        (da, fa), (db, fb) = (db, fb), (da, fa)
    a, b = _serie(perimetre, da, fa), _serie(perimetre, db, fb)
    resume = lambda s, d, f: {**_periode(d, f), "jours": int(len(s)), "total": int(s.sum()),
                              "moyenne_par_jour": int(round(s.mean()))}
    resultat = {"perimetre": perimetre, "periode_a": resume(a, da, fa), "periode_b": resume(b, db, fb),
                "evolution_moyenne_par_jour_pct": _pct(b.mean(), a.mean()),
                "sens": "hausse" if b.mean() > a.mean() else "baisse" if b.mean() < a.mean() else "stable",
                "lecture": f"évolution de la moyenne par jour : {comparaison(libelle(db, fb), libelle(da, fa))}"}
    return _avec_avertissements(resultat, [perimetre], [(da, fa), (db, fb)],
                                _periode_coupee(debut_a, fin_a) + _periode_coupee(debut_b, fin_b))


def classement_poles(debut=None, fin=None, debut_reference=None, fin_reference=None):
    if debut is None:
        raise ErreurOutil("Indique au moins « debut ».")
    d, f = periode_valide(debut, fin)
    lignes = []
    ref = periode_valide(debut_reference, fin_reference) if debut_reference else None
    if ref and ref[0] > d:  # même raison que dans comparer_periodes
        (d, f), ref = ref, (d, f)
    for p in PERIMETRES[1:]:
        s = _serie(p, d, f)
        ligne = {"pole": p, "moyenne_par_jour": int(round(s.mean()))}
        if ref:
            ligne["moyenne_par_jour_reference"] = int(round(_serie(p, *ref).mean()))
            ligne["evolution_pct"] = _pct(s.mean(), _serie(p, *ref).mean())
        lignes.append(ligne)
    cle = "evolution_pct" if ref else "moyenne_par_jour"
    lignes.sort(key=lambda x: -x[cle])
    resultat = {"periode": _periode(d, f), "tri": f"{cle} décroissant", "poles": lignes}
    if ref:
        resultat["periode_reference"] = _periode(*ref)
        resultat["lecture"] = (f"moyenne_par_jour : {libelle(d, f)} ; moyenne_par_jour_reference : {libelle(*ref)} ; "
                               f"evolution_pct : {comparaison(libelle(d, f), libelle(*ref))}")
    else:
        resultat["lecture"] = f"moyenne par jour, {libelle(d, f)}"
    notes = _periode_coupee(debut, fin) + (_periode_coupee(debut_reference, fin_reference) if ref else [])
    return _avec_avertissements(resultat, PERIMETRES[1:], [(d, f)] + ([ref] if ref else []), notes)


def infos_calendrier(debut=None, fin=None):
    if debut is None:
        raise ErreurOutil("Indique au moins « debut ».")
    d, f = date_valide(debut), date_valide(fin or debut, fin=True)
    if (f - d).days > 400:
        raise ErreurOutil("Période trop longue pour le calendrier (maximum un an).")
    c = CAL.loc[d:f]
    if c.empty:
        raise ErreurOutil(f"Calendrier disponible du {CAL.index.min():%Y-%m-%d} au {CAL.index.max():%Y-%m-%d}.")
    if (f - d).days == 0:
        jour = c.index[0]
        return {"date": f"{jour:%Y-%m-%d}", "jour": JOURS[jour.day_of_week], "calendrier": _etiquette(jour) or "jour normal",
                "vacances_connues": bool(c["vacances_connues"].iloc[0])}
    feries = [{"date": f"{x:%Y-%m-%d}", "jour": JOURS[x.day_of_week], "nom": c.loc[x, "nom_ferie"]}
              for x in c.index[c["ferie"]]]
    ponts = [f"{x:%Y-%m-%d}" for x in c.index[c["pont"]]]
    vac = c[c["vacances"]]
    blocs = (vac.index.to_series().diff() != pd.Timedelta(days=1)).cumsum()  # une période = jours consécutifs
    vacances = [{"nom": g["nom_vacances"].iloc[0], "debut": f"{g.index.min():%Y-%m-%d}",
                 "fin": f"{g.index.max():%Y-%m-%d}"} for _, g in vac.groupby(blocs)]
    evenements = [{"nom": nom, "debut": f"{g.index.min():%Y-%m-%d}", "fin": f"{g.index.max():%Y-%m-%d}"}
                  for nom, g in c[c["evenement"] != ""].groupby("evenement")]
    resultat = {"periode": _periode(d, f), "feries": feries, "ponts": ponts, "vacances_scolaires_zone_c": vacances,
                "evenements": evenements}
    if not c["vacances_connues"].all():
        resultat["note"] = "vacances scolaires inconnues avant septembre 2017"
    return resultat


def prevision(perimetre=RESEAU, date=None, horizon=1):
    perimetre = perimetre_valide(perimetre)
    if date is None:
        raise ErreurOutil("Indique la date (AAAA-MM-JJ).")
    jour = date_valide(date)
    horizon = int(horizon)
    if not 1 <= horizon <= 7:
        raise ErreurOutil("horizon va de 1 (prévision faite la veille) à 7 (faite une semaine avant).")
    if not DEBUT_TEST <= jour <= FIN_TEST:
        raise ErreurOutil(f"Prévisions disponibles seulement sur la période de test, du {DEBUT_TEST:%Y-%m-%d} au "
                          f"{FIN_TEST:%Y-%m-%d} (le modèle n'est pas relancé sur des données plus récentes).")
    p = PREV[(PREV.perimetre == perimetre) & (PREV.date == jour) & (PREV.horizon == horizon)]
    if p.empty:
        raise ErreurOutil(f"Pas de prévision à J+{horizon} pour le {jour:%Y-%m-%d} (début de la période de test).")
    r = p.iloc[0]
    resultat = {"perimetre": perimetre, "date": f"{jour:%Y-%m-%d}", "jour": JOURS[jour.day_of_week],
                "horizon": f"J+{horizon} (prévision faite le {jour - pd.Timedelta(days=horizon):%Y-%m-%d})",
                "prevision": int(r.prevision), "fourchette_80pct": [int(r.bas), int(r.haut)],
                "reel": int(r.reel), "ecart_prevision_vs_reel_pct": _pct(r.prevision, r.reel),
                "reel_dans_la_fourchette": bool(r.bas <= r.reel <= r.haut)}
    etiquette = _etiquette(jour)
    if etiquette:
        resultat["calendrier"] = etiquette
    return resultat


def performance_modele(perimetre=RESEAU):
    perimetre = perimetre_valide(perimetre)
    m = METRIQUES[perimetre]
    return {"perimetre": perimetre,
            "periode_de_test": _periode(DEBUT_TEST, FIN_TEST),
            "mesure": "WAPE en % (somme des écarts absolus / somme des validations réelles) ; plus bas = mieux",
            "modele": m["global"]["modele"], "naif_meme_jour_semaine_precedente": m["global"]["naif"],
            "naif_moyenne_4_semaines": m["global"]["naif4"],
            "couverture_fourchette_80pct": m["global"]["couverture"],
            "par_horizon": {f"J+{h}": v["modele"] for h, v in m["par_horizon"].items()},
            "par_type_de_jour": [{"type": t["type"], "jours": t["n"], "modele": t["modele"], "naif": t["naif"]}
                                 for t in m["par_type"]["tous"]]}


# ---------------------------------------------------------------- description pour le modèle

# La liste des pôles est dans le prompt système : la répéter ici coûterait des jetons à chaque appel.
_PERIMETRE = {"type": "string", "description": "« Réseau entier » ou le nom d'un des 10 pôles"}
_DATE = "Date AAAA-MM-JJ (AAAA-MM ou AAAA acceptés)"


def _outil(nom, description, proprietes, requis):
    return {"type": "function", "function": {"name": nom, "description": description, "parameters": {
        "type": "object", "properties": proprietes, "required": requis}}}


SCHEMAS = [
    _outil("validations",
           "Nombre de validations (entrées) sur une période : total, moyenne par jour et détail par jour, "
           "semaine, mois ou année. Pour une seule date, mettre debut = fin = cette date.",
           {"perimetre": _PERIMETRE, "debut": {"type": "string", "description": _DATE},
            "fin": {"type": "string", "description": _DATE + " ; incluse"},
            "pas": {"type": "string", "enum": ["jour", "semaine", "mois", "annee"],
                    "description": "Découpage du détail. Maximum 40 lignes : prendre mois ou annee sur une longue période."}},
           ["perimetre", "debut", "fin", "pas"]),
    _outil("jours_extremes",
           "Les jours les plus (sens = max) ou les moins (sens = min) fréquentés d'une période, avec ce qui "
           "les explique dans le calendrier (férié, vacances, événement).",
           {"perimetre": _PERIMETRE, "debut": {"type": "string", "description": _DATE},
            "fin": {"type": "string", "description": _DATE}, "sens": {"type": "string", "enum": ["max", "min"]},
            "n": {"type": "integer", "description": "Nombre de jours (1 à 10)"},
            "jours_ouvres_seulement": {"type": "boolean", "description": "true pour exclure week-ends, fériés et ponts"}},
           ["perimetre", "debut", "fin", "sens"]),
    _outil("comparer_periodes",
           "Compare la fréquentation moyenne par jour de deux périodes et donne l'évolution en %, de la plus "
           "ancienne (A) à la plus récente (B).",
           {"perimetre": _PERIMETRE, "debut_a": {"type": "string", "description": _DATE},
            "fin_a": {"type": "string", "description": _DATE}, "debut_b": {"type": "string", "description": _DATE},
            "fin_b": {"type": "string", "description": _DATE}},
           ["perimetre", "debut_a", "fin_a", "debut_b", "fin_b"]),
    _outil("classement_poles",
           "Classe les 10 grands pôles par fréquentation moyenne par jour sur une période ; avec une période de "
           "référence, les classe par évolution en % par rapport à elle.",
           {"debut": {"type": "string", "description": _DATE}, "fin": {"type": "string", "description": _DATE},
            "debut_reference": {"type": "string", "description": "Optionnel. " + _DATE},
            "fin_reference": {"type": "string", "description": "Optionnel. " + _DATE}},
           ["debut", "fin"]),
    _outil("infos_calendrier",
           "Jours fériés, ponts, vacances scolaires (zone C) et événements d'une date ou d'une période "
           "(un an maximum).",
           {"debut": {"type": "string", "description": _DATE}, "fin": {"type": "string", "description": _DATE}},
           ["debut"]),
    _outil("prevision",
           "Prévision du modèle pour un jour du 1er semestre 2026 (période de test), comparée à la valeur réelle, "
           "avec la fourchette à 80 %.",
           {"perimetre": _PERIMETRE, "date": {"type": "string", "description": "Date AAAA-MM-JJ entre 2026-01-02 et 2026-06-30"},
            "horizon": {"type": "integer", "description": "1 = prévision faite la veille, ..., 7 = une semaine avant"}},
           ["perimetre", "date"]),
    _outil("performance_modele",
           "Précision du modèle de prévision sur la période de test (1er semestre 2026), comparée aux prévisions "
           "naïves : globale, par horizon et par type de jour.",
           {"perimetre": _PERIMETRE}, ["perimetre"]),
]

FONCTIONS = {"validations": validations, "jours_extremes": jours_extremes, "comparer_periodes": comparer_periodes,
             "classement_poles": classement_poles, "infos_calendrier": infos_calendrier, "prevision": prevision,
             "performance_modele": performance_modele}
assert set(FONCTIONS) == {s["function"]["name"] for s in SCHEMAS}


def executer(nom, arguments):
    """Appelle l'outil demandé par le modèle. Ne lève jamais d'exception : une erreur devient un résultat."""
    if nom not in FONCTIONS:
        return {"erreur": f"Outil inconnu : {nom}. Outils disponibles : {', '.join(FONCTIONS)}."}
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments or "{}")
        except json.JSONDecodeError:
            return {"erreur": "Arguments illisibles : ils doivent être un objet JSON."}
    if not isinstance(arguments, dict):
        return {"erreur": "Arguments illisibles : ils doivent être un objet JSON."}
    try:
        return FONCTIONS[nom](**arguments)
    except ErreurOutil as e:
        return {"erreur": str(e)}
    except TypeError as e:
        return {"erreur": f"Arguments invalides pour {nom} : {e}"}
    except Exception:  # un bug ne doit pas faire tomber la conversation, mais il doit se voir dans les logs
        log.exception("outil %s, arguments %s", nom, arguments)
        return {"erreur": f"Erreur interne dans l'outil {nom}."}
