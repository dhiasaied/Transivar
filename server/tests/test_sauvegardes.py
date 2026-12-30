"""Sauvegarde et restauration réelles, sur un serveur PostgreSQL créé pour ces tests."""

import socket
import subprocess
import time
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, make_url, select, text
from sqlalchemy.orm import Session
from transivar_server.commandes import migrer
from transivar_server.config import Configuration, lire_configuration
from transivar_server.modules.agences.modeles import Agence
from transivar_server.modules.documents import stockage
from transivar_server.modules.sauvegardes import coffre, service
from transivar_server.modules.sauvegardes.coffre import CopieIllisible, Ecriture, Lecture
from transivar_server.modules.sauvegardes.copie import Copieur
from transivar_server.modules.sauvegardes.depot import (
    Depot,
    Manifeste,
    SauvegardeImpossible,
    lire_nom_journal,
    nom_journal,
)
from transivar_server.modules.sauvegardes.modeles import Sauvegarde
from transivar_server.modules.sauvegardes.postgres import programme
from transivar_server.modules.sauvegardes.restauration import base_provisoire, restaurer
from transivar_server.modules.sauvegardes.service import Protecteur
from transivar_server.noyau.audit import verifier_chaine
from transivar_server.noyau.base import creer_moteur
from transivar_server.noyau.modeles import maintenant
from transivar_shared.supervision import NatureSauvegarde, StatutSauvegarde

RACINE = Path(__file__).parents[2]


# Fichiers chiffrés


def ecrire(chemin, contenu, nom="essai"):
    with Ecriture(chemin, nom) as sortie:
        for debut in range(0, len(contenu), 300_000):
            sortie.write(contenu[debut : debut + 300_000])


def lire(chemin, nom="essai"):
    with chemin.open("rb") as fichier:
        return Lecture(fichier, nom).readall()


@pytest.mark.parametrize("taille", [0, 1, coffre.MORCEAU, coffre.MORCEAU + 1, 2_500_000])
def test_fichier_chiffre_puis_relu(configuration, tmp_path, taille):
    contenu = (b"dossier RAD-IMP " * (taille // 16 + 1))[:taille]
    ecrire(tmp_path / "f", contenu)
    assert lire(tmp_path / "f") == contenu
    assert b"RAD-IMP" not in (tmp_path / "f").read_bytes()


def test_fichier_coupe_modifie_ou_echange_refuse(configuration, tmp_path):
    fichier = tmp_path / "f"
    ecrire(fichier, b"a" * 2_500_000)
    entier = fichier.read_bytes()
    taille = coffre.MORCEAU + coffre.SCEAU
    entete, un, deux = entier[:24], entier[24 : 24 + taille], entier[24 + taille : 24 + 2 * taille]
    reste = entier[24 + 2 * taille :]
    for abime in (
        entete + un + deux,  # fin perdue, à la limite exacte d'un morceau
        entier[:-1],
        entete + deux + un + reste,
        entier[:100] + bytes([entier[100] ^ 1]) + entier[101:],
        b"autre chose",
    ):
        fichier.write_bytes(abime)
        with pytest.raises(CopieIllisible):
            lire(fichier)
    fichier.write_bytes(entier)
    with pytest.raises(CopieIllisible):
        lire(fichier, "autre nom")


def test_ecriture_interrompue_sans_trace(configuration, tmp_path):
    with pytest.raises(OSError, match="plein"), Ecriture(tmp_path / "f", "essai"):
        raise OSError("disque plein")
    assert list(tmp_path.iterdir()) == []


# Dossier des sauvegardes


def test_noms_des_journaux():
    assert nom_journal(1, 0x1FF) == "0000000100000001000000FF"
    assert lire_nom_journal("0000000100000001000000FF") == (1, 0x1FF)
    assert lire_nom_journal("0000000100000001000000FF.partial") is None
    assert lire_nom_journal("00000002.history") is None


@pytest.fixture
def depot(configuration, tmp_path):
    depot = Depot(tmp_path / "sauvegardes")
    depot.preparer()
    return depot


def ajouter_copie(depot, age, rang):
    fin = maintenant() - timedelta(days=age)
    manifeste = Manifeste(
        nom=f"copie{rang:03}",
        debut=fin,
        fin=fin,
        systeme="1",
        ligne=1,
        premier_journal=rang,
        taille=1,
    )
    with depot.nouvelle_copie(manifeste.nom) as provisoire:
        depot.valider_copie(provisoire, manifeste)


def test_menage_garde_ce_qui_sert(depot):
    for age, rang in [(60, 1), (50, 5), (40, 10), (2, 15), (1, 20)]:
        ajouter_copie(depot, age, rang)
    for rang in range(1, 22):
        (depot.journaux / f"{nom_journal(1, rang)}.chiffre").touch()
    assert depot.nettoyer(30) == 2
    # Trois copies restent même si l'une dépasse trente jours, avec tous leurs journaux.
    assert [c.nom for c in depot.manifestes()] == ["copie010", "copie015", "copie020"]
    assert depot.rangs_journaux(1) == set(range(10, 22))


def test_manifeste_modifie_refuse(depot):
    ajouter_copie(depot, 1, 1)
    fichier = depot.copies / "copie001" / "manifeste.json"
    fichier.write_text(fichier.read_text().replace("copie001", "copie002"))
    with pytest.raises(CopieIllisible):
        depot.manifestes()


# Serveur réel


def port_libre():
    with socket.socket() as prise:
        prise.bind(("127.0.0.1", 0))
        return prise.getsockname()[1]


def appeler(nom, *arguments):
    # Pas de tube : le serveur en hériterait et l'appel ne finirait jamais.
    subprocess.run(  # noqa: S603
        [programme(nom), *arguments],
        check=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


@pytest.fixture(scope="module")
def serveur(configuration, tmp_path_factory):
    """Base neuve, distincte de celle de développement : une copie prend tout le serveur."""
    dossier = tmp_path_factory.mktemp("pg")
    donnees, port = dossier / "donnees", port_libre()
    adresse = f"127.0.0.1:{port}/transivar"
    with pytest.MonkeyPatch.context() as env:
        for nom, valeur in {
            "BASE_URL": f"postgresql+psycopg://transivar_app:x@{adresse}",
            "BASE_MIGRATION_URL": f"postgresql+psycopg://transivar@{adresse}",
            "BASE_SAUVEGARDE_URL": f"postgresql+psycopg://transivar_sauvegarde:x@{adresse}",
            "DOCUMENTS_DOSSIER": str(dossier / "documents"),
            "SAUVEGARDES_TRAVAIL": str(dossier / "travail"),
            "SAUVEGARDES_DOSSIER": str(dossier / "sauvegardes"),
        }.items():
            env.setenv(f"TRANSIVAR_{nom}", valeur)
        lire_configuration.cache_clear()
        appeler("initdb", "-D", str(donnees), "-U", "transivar", "--auth=trust", "-E", "UTF8")
        options = f"-p {port} -c listen_addresses=127.0.0.1 -c shared_buffers=16MB -c fsync=off"
        journal = str(dossier / "pg.log")
        appeler("pg_ctl", "start", "-w", "-D", str(donnees), "-l", journal, "-o", options)
        try:
            connexion = ("-h", "127.0.0.1", "-p", str(port), "-U", "transivar")
            appeler("createdb", *connexion, "transivar")
            roles = str(RACINE / "deploy" / "creer_roles.sql")
            variables = ("mot_de_passe_app=x", "mot_de_passe_sauvegarde=x", "base=transivar")
            for _ in range(2):  # le script peut être relancé
                appeler(
                    "psql",
                    *(*connexion, "-d", "transivar", "-v", "ON_ERROR_STOP=1"),
                    *(a for v in variables for a in ("-v", v)),
                    *("-f", roles),
                )
            migrer()
            yield donnees
        finally:
            appeler("pg_ctl", "stop", "-w", "-m", "immediate", "-D", str(donnees))
            lire_configuration.cache_clear()
    lire_configuration.cache_clear()


@pytest.fixture
def protecteur(serveur, tmp_path, monkeypatch):
    monkeypatch.setenv("TRANSIVAR_SAUVEGARDES_DOSSIER", str(tmp_path / "sauvegardes"))
    lire_configuration.cache_clear()
    protecteur = Protecteur(Configuration())
    yield protecteur
    protecteur.fermer()
    lire_configuration.cache_clear()


@pytest.fixture
def base(serveur):
    moteur = creer_moteur(Configuration())
    yield moteur
    moteur.dispose()


def ajouter_agence(moteur):
    """Une agence et sa ligne d'audit ; renvoie le code et un instant juste après."""
    code = f"T{uuid4().hex[:6].upper()}"
    with Session(moteur) as session:
        session.add(Agence(code=code, nom=code, ville="Radès"))
        session.commit()
    time.sleep(0.05)
    return code, maintenant()


def codes(moteur):
    with Session(moteur) as session:
        return set(session.scalars(select(Agence.code)))


def adresse():
    return make_url(Configuration().base_url.get_secret_value())


def test_restauration_complete_puis_a_un_instant(protecteur, base, tmp_path):
    avant, _ = ajouter_agence(base)
    document = uuid4()
    stockage.enregistrer(document, b"%PDF-1.7 facture")
    protecteur.copieur.proteger()
    copie = protecteur.copieur.copier()
    apres, instant = ajouter_agence(base)
    ensuite, _ = ajouter_agence(base)
    couvert = protecteur.copieur.proteger()
    assert couvert > instant
    perdue, _ = ajouter_agence(base)
    depot = protecteur.copieur.depot

    # Rien n'est lisible dans le dossier des sauvegardes.
    assert all(avant.encode() not in f.read_bytes() for f in depot.racine.rglob("*") if f.is_file())

    # Tout, jusqu'au dernier archivage ; la suite ne se retrouve pas.
    assert restaurer(depot, tmp_path / "tout").nom == copie.nom
    with base_provisoire(tmp_path / "tout" / "postgres", adresse()) as moteur:
        assert {avant, apres, ensuite} <= codes(moteur)
        assert perdue not in codes(moteur)
        with Session(moteur) as session:
            assert verifier_chaine(session)[1] is None
        # La base restaurée accepte de nouvelles écritures.
        assert ajouter_agence(moteur)[0] in codes(moteur)
    assert stockage.relire(document, tmp_path / "tout" / "documents") == b"%PDF-1.7 facture"

    # À un instant précis, avant la deuxième agence.
    restaurer(depot, tmp_path / "instant", instant=instant)
    with base_provisoire(tmp_path / "instant" / "postgres", adresse()) as moteur:
        assert {avant, apres} <= codes(moteur)
        assert ensuite not in codes(moteur)

    # Sans les journaux : seulement la copie.
    restaurer(depot, tmp_path / "copie", copie_seule=True)
    with base_provisoire(tmp_path / "copie" / "postgres", adresse()) as moteur:
        assert avant in codes(moteur)
        assert apres not in codes(moteur)

    with pytest.raises(SauvegardeImpossible, match="pas couvert"):
        restaurer(depot, tmp_path / "futur", instant=maintenant())
    with pytest.raises(SauvegardeImpossible, match="pas vide"):
        restaurer(depot, tmp_path / "tout")


def test_journal_manquant_signale(protecteur, base, tmp_path):
    protecteur.copieur.proteger()
    protecteur.copieur.copier()
    for _ in range(3):
        ajouter_agence(base)
        protecteur.copieur.proteger()
    depot = protecteur.copieur.depot
    rang = sorted(depot.rangs_journaux(1))[-2]
    (depot.journaux / f"{nom_journal(1, rang)}.chiffre").unlink()
    with pytest.raises(SauvegardeImpossible, match="manque"):
        restaurer(depot, tmp_path / "r")


def test_service_copie_verifie_et_rend_compte(protecteur, base):
    protecteur.passer()
    protecteur.passer()
    with Session(base, expire_on_commit=False) as session:
        suivis = {s.nature: s for s in session.scalars(select(Sauvegarde))}
        etat = service.lire_service(session)
        assert etat.probleme is None
        assert maintenant() - etat.protege_jusqua < timedelta(minutes=1)
        assert etat.place_totale > etat.place_libre > 0
        etat.copie_demandee_le = maintenant()
        session.commit()
    assert suivis[NatureSauvegarde.COPIE].statut is StatutSauvegarde.REUSSIE
    essai = suivis[NatureSauvegarde.VERIFICATION]
    assert essai.statut is StatutSauvegarde.REUSSIE, essai.message
    assert "lignes d'audit retrouvés" in essai.message
    assert list(protecteur.copieur.travail.glob("essai-*")) == []
    # Une demande faite dans l'application est servie au passage suivant, une seule fois.
    protecteur.passer()
    protecteur.passer()
    assert len(protecteur.copieur.depot.manifestes()) == 2


def test_copie_abimee_detectee_par_l_essai(protecteur, base):
    copie = protecteur.copieur.copier()
    fichier = protecteur.copieur.depot.copies / copie.nom / "base.chiffre"
    octets = bytearray(fichier.read_bytes())
    octets[len(octets) // 2] ^= 1
    fichier.write_bytes(octets)
    assert protecteur.verifier() is False
    with Session(base) as session:
        suivi = service.derniere(session, NatureSauvegarde.VERIFICATION)
        assert "abîmé" in suivi.message


def test_dossier_d_une_autre_base_refuse(protecteur):
    ajouter_copie(protecteur.copieur.depot, 1, 1)
    with pytest.raises(SauvegardeImpossible, match="autre base"):
        protecteur.copieur.copier()


def test_copie_interrompue_close_au_demarrage(protecteur, base):
    reste = protecteur.copieur.depot.copies / "x.tmp"
    reste.mkdir()
    with Session(base) as session:
        session.add(Sauvegarde(nature=NatureSauvegarde.COPIE, nom=""))
        session.commit()
    protecteur.clore_interrompues()
    assert not reste.exists()
    with Session(base) as session:
        en_cours = select(Sauvegarde).where(Sauvegarde.statut == StatutSauvegarde.EN_COURS)
        assert session.scalars(en_cours).all() == []


def test_heure_de_la_copie(protecteur, monkeypatch):
    copieur = protecteur.copieur
    assert copieur.copie_attendue(0)
    copie = copieur.copier()
    assert not copieur.copie_attendue(0)
    assert copieur.copie_attendue(0, copie.debut + timedelta(seconds=1))
    veille = copie.model_copy(update={"debut": copie.debut - timedelta(days=1)})
    monkeypatch.setattr(copieur.depot, "manifestes", lambda: [veille])
    assert copieur.copie_attendue(0)
    apres_restauration = copie.model_copy(update={"ligne": 2})
    monkeypatch.setattr(copieur.depot, "manifestes", lambda: [apres_restauration])
    assert copieur.copie_attendue(0)


def test_compte_de_sauvegarde_ne_lit_rien(serveur):
    moteur = create_engine(Configuration().base_sauvegarde_url.get_secret_value())
    with moteur.connect() as connexion, pytest.raises(Exception, match="permission denied"):
        connexion.execute(text("SELECT * FROM utilisateur"))
    moteur.dispose()


def test_programme_absent_explique(protecteur, monkeypatch, tmp_path):
    monkeypatch.setenv("TRANSIVAR_PG_BIN", str(tmp_path))
    lire_configuration.cache_clear()
    with pytest.raises(SauvegardeImpossible, match="TRANSIVAR_PG_BIN"):
        protecteur.copieur.copier()
    assert protecteur.copieur.depot.manifestes() == []


def test_sans_compte_de_sauvegarde(configuration):
    sans = configuration.model_copy(update={"base_sauvegarde_url": None})
    with pytest.raises(SauvegardeImpossible, match="BASE_SAUVEGARDE_URL"):
        Copieur(sans)
