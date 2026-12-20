"""
Vérification des chiffres : chaque nombre d'une réponse doit se retrouver dans un résultat
d'outil (ou dans la question). Un petit modèle invente parfois des chiffres plausibles ; ce
contrôle les repère sans faire confiance au modèle.

Un nombre écrit est « retrouvé » si une valeur source, arrondie comme lui, lui est égale :
« 2,86 millions » <- 2 860 496 ; « près de 20 % » <- 19,5 ; « 700 000 » <- 694 968.
On ignore les années et les petits entiers sans unité (« 3 jours », « J+1 », « 10 pôles »).
"""
import re

_DATES = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}\s?/\s?\d{1,2}\s?/\s?\d{2,4}\b|"
                    r"(?<!\d)(?<!\d\s)(?:0[1-9]|[12]\d|3[01])\s(?:0[1-9]|1[0-2])\s(?:19|20)\d{2}(?!\s?\d)|\bJ\s?\+\s?\d\b")
_NOMBRE = re.compile(
    r"(?<![\w,.])"
    r"(?P<signe>[-+−])?\s?"
    r"(?P<entier>\d{1,3}(?:[   .]\d{3})+|\d+)"
    r"(?:[,.](?P<decimales>\d+))?"
    r"(?:\s?(?P<unite>%|millions?|milliards?|Md\b|M\b|k\b))?",
    re.IGNORECASE)
_ECHELLES = {"%": 1, "million": 1e6, "millions": 1e6, "m": 1e6, "milliard": 1e9, "milliards": 1e9, "md": 1e9, "k": 1e3}


def nombres_ecrits(texte):
    """[(texte trouvé, valeur, précision)] : la précision est la demi-unité du dernier chiffre écrit."""
    texte = _DATES.sub(" ", texte)
    trouves = []
    for m in _NOMBRE.finditer(texte):
        entier = re.sub(r"[   .]", "", m["entier"])
        decimales = m["decimales"] or ""
        unite = (m["unite"] or "").lower()
        if decimales and len(decimales) == 3 and not unite and "." in m.group(0) and "," not in m.group(0):
            entier, decimales = entier + decimales, ""  # « 2.860 » : séparateur de milliers à l'anglaise
        valeur = float(f"{entier}.{decimales}" if decimales else entier)
        echelle = _ECHELLES.get(unite, 1)
        if not decimales and not unite and (valeur <= 100 or 1900 <= valeur <= 2100):
            continue  # petits entiers et années : pas des résultats de calcul
        if decimales:
            precision = 0.5 * 10 ** -len(decimales) * echelle
        else:  # « 700 000 » est arrondi à la centaine de milliers, « 5 911 396 » à l'unité
            zeros = len(entier) - len(entier.rstrip("0")) if len(entier) >= 4 else 0
            precision = 0.5 * 10 ** min(zeros, len(entier) - 1) * echelle
        trouves.append((m.group(0).strip(), valeur * echelle, precision))
    return trouves


def valeurs_sources(objet, valeurs=None):
    """Toutes les valeurs numériques d'un résultat d'outil (dictionnaires et listes imbriqués)."""
    valeurs = set() if valeurs is None else valeurs
    if isinstance(objet, bool):
        return valeurs
    if isinstance(objet, (int, float)):
        valeurs.add(abs(float(objet)))
    elif isinstance(objet, dict):
        for v in objet.values():
            valeurs_sources(v, valeurs)
    elif isinstance(objet, (list, tuple)):
        for v in objet:
            valeurs_sources(v, valeurs)
    elif isinstance(objet, str):
        for _, v, _ in nombres_ecrits(objet):
            valeurs.add(abs(v))
    return valeurs


def chiffres_non_verifies(reponse, sources):
    """Les nombres de la réponse qu'aucune valeur source n'explique."""
    manquants = []
    for texte, valeur, precision in nombres_ecrits(reponse):
        valeur = abs(valeur)
        if not any(abs(s - valeur) <= precision + 1e-9 for s in sources):
            manquants.append(texte)
    return manquants
