"""Repart d'une base de démonstration propre : retire toutes les factures et leur historique.

    uv run python -m outils.reinitialiser_demo                         # montre ce qui serait supprimé, ne touche à rien
    uv run python -m outils.reinitialiser_demo --confirmer             # supprime
    uv run python -m outils.reinitialiser_demo --confirmer --deposer factures   # supprime, puis relit un dossier

Supprimé : les factures, leur journal, leurs approbations, les tâches de lecture, les mails reçus,
les livraisons d'événements sortants, les fichiers rangés et les fichiers d'export.
Gardé : les comptes, l'équipe, le circuit publié et son brouillon, les réglages, les connecteurs
et leurs jetons, les clés d'API, les abonnements, les consignes de l'IA.

Rien n'est retiré d'Odoo : les factures déjà envoyées y restent (en brouillon).

Le dossier demo/ n'est pas redéposé par défaut : ses factures sont faites pour être déposées
pendant la démonstration, une par fonctionnalité. `--deposer factures` charge à la place les
factures d'exemple, pour que l'accueil ne soit pas vide. La lecture passe par le vrai LLM
(quelques centimes) et par Odoo s'il est branché. Aucun mail d'approbation n'est envoyé.

Sans `--confirmer`, la commande ne fait que compter. Elle travaille sur la base de DATABASE_URL :
son hôte et son nom sont affichés avant toute suppression.
"""

import argparse
import pathlib
import sys

from sqlalchemy import delete, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from moteur import config
from moteur.base import Approbation, Evenement, FactureEnBase, Livraison, MailRecu, Tache, creer_moteur, verifier_schema
from moteur.lecture_pdf import image_en_pdf
from moteur.odoo import depuis_configuration
from moteur.workflow import ranger_fichier, traiter

# Dans l'ordre de suppression : ce qui pointe vers une facture d'abord, les factures en dernier.
TABLES = [
    ("livraisons d'événements", Livraison),
    ("approbations", Approbation),
    ("événements du journal", Evenement),
    ("tâches de lecture", Tache),
    ("mails reçus", MailRecu),
    ("factures", FactureEnBase),
]


def dossier_exports() -> pathlib.Path:
    return pathlib.Path(config.lire("EXPORTS_DOSSIER", str(config.RACINE / "donnees" / "exports")))


def _fichiers(dossier: pathlib.Path) -> list[pathlib.Path]:
    return sorted(chemin for chemin in dossier.iterdir() if chemin.is_file()) if dossier.is_dir() else []


def compter(session: Session, fichiers: pathlib.Path, exports: pathlib.Path) -> dict[str, int]:
    """Ce que vider() supprimerait. Ne modifie rien."""
    comptes = {nom: session.scalar(select(func.count()).select_from(table)) for nom, table in TABLES}
    return {**comptes, "fichiers rangés": len(_fichiers(fichiers)), "fichiers d'export": len(_fichiers(exports))}


def vider(session: Session, fichiers: pathlib.Path, exports: pathlib.Path) -> dict[str, int]:
    """Supprime les factures et tout ce qui en dépend, puis leurs fichiers. Renvoie ce qui a été supprimé.

    Les fichiers ne sont effacés qu'après la validation de la transaction : si la base refuse,
    aucune facture ne se retrouve sans son PDF.
    """
    supprimes = compter(session, fichiers, exports)
    for _, table in TABLES:
        session.execute(delete(table))
    session.commit()
    for chemin in [*_fichiers(fichiers), *_fichiers(exports)]:
        chemin.unlink()
    return supprimes


def deposer(session: Session, dossier: pathlib.Path, fichiers: pathlib.Path, **lecture) -> list[tuple[str, str]]:
    """Lit chaque facture du dossier (PDF ou photo) comme un dépôt ordinaire. Renvoie (fichier, état).

    Le PDF est rangé avant la lecture, comme le fait l'API : l'onglet Document de la fiche le retrouve.
    `lecture` passe à traiter() : l'Odoo branché en service, des doublures dans les tests.
    """
    fichiers.mkdir(parents=True, exist_ok=True)
    resultats = []
    for chemin in sorted(dossier.iterdir()):
        if chemin.suffix.lower() not in (".pdf", ".jpg", ".jpeg", ".png"):
            continue
        contenu = chemin.read_bytes()
        if chemin.suffix.lower() != ".pdf":
            contenu = image_en_pdf(contenu) or contenu
        ranger_fichier(fichiers, contenu)
        facture = traiter(session, contenu, chemin.name, **lecture).facture
        session.commit()
        resultats.append((chemin.name, facture.etat))
    return resultats


def main(arguments: list[str] | None = None) -> int:
    lecteur = argparse.ArgumentParser(description="Vide les factures de la base de démonstration.")
    lecteur.add_argument("--confirmer", action="store_true", help="supprime vraiment (sinon : compte seulement)")
    lecteur.add_argument("--deposer", metavar="DOSSIER", help="après la suppression, relit les factures de ce dossier")
    options = lecteur.parse_args(arguments)
    if options.deposer and not pathlib.Path(options.deposer).is_dir():
        print(f"Dossier introuvable : {options.deposer}", file=sys.stderr)
        return 1

    moteur = creer_moteur()
    verifier_schema(moteur)
    adresse = make_url(config.lire("DATABASE_URL"))
    fichiers, exports = config.dossier_fichiers(), dossier_exports()
    print(f"Base : {adresse.database} sur {adresse.host}:{adresse.port}")
    print(f"Fichiers : {fichiers}\nExports  : {exports}\n")

    with Session(moteur) as session:
        avant = compter(session, fichiers, exports)
        for nom, nombre in avant.items():
            print(f"  {nombre:5}  {nom}")
        if not options.confirmer:
            print("\nRien n'a été supprimé. Relancez avec --confirmer pour supprimer.")
            return 0
        vider(session, fichiers, exports)
        print("\nSupprimé.")
        if options.deposer:
            print(f"\nLecture de {options.deposer} :")
            for nom, etat in deposer(session, pathlib.Path(options.deposer), fichiers, odoo=depuis_configuration()):
                print(f"  {nom:40} {etat}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
