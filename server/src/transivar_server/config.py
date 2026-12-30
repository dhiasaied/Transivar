"""Configuration du serveur, lue dans l'environnement ou le fichier .env."""

import base64
import binascii
from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Environnement(StrEnum):
    DEVELOPPEMENT = "developpement"
    TEST = "test"
    PRODUCTION = "production"


class Configuration(BaseSettings):
    # secrets_dir n'est défini que s'il existe : Pydantic avertit sinon à chaque démarrage.
    model_config = SettingsConfigDict(
        env_prefix="TRANSIVAR_",
        env_file=".env",
        extra="ignore",
        secrets_dir="/run/secrets" if Path("/run/secrets").is_dir() else None,
    )

    environnement: Environnement = Environnement.PRODUCTION
    # Compte applicatif, aux droits limités.
    base_url: SecretStr
    # Compte propriétaire, utilisé seulement par les migrations.
    base_migration_url: SecretStr | None = None
    # 32 octets en base64. Perdue, elle rend les données chiffrées irrécupérables.
    cle_maitresse: SecretStr
    # Pays dont les règles s'appliquent.
    pays: str = Field(default="TN", pattern="^[A-Z]{2}$")
    documents_dossier: Path = Path(".dev/documents")
    # Secondes entre deux recherches d'échéances à recalculer ; 0 pour ne pas le faire ici.
    echeances_intervalle: int = Field(default=60, ge=0, le=3600)
    # Secondes entre deux recherches de documents à lire ; 0 pour ne pas le faire ici.
    extraction_intervalle: int = Field(default=5, ge=0, le=3600)
    # Secondes entre deux enregistrements des mesures ; 0 pour ne pas mesurer.
    mesures_intervalle: int = Field(default=60, ge=0, le=3600)
    # Compte de réplication, utilisé seulement par le service de sauvegarde.
    base_sauvegarde_url: SecretStr | None = None
    # À placer sur un autre disque que la base, et si possible sur une autre machine.
    sauvegardes_dossier: Path = Path(".dev/sauvegardes")
    # Fichiers de passage, non chiffrés : jamais sur le disque des sauvegardes.
    sauvegardes_travail: Path = Path(".dev/sauvegardes_travail")
    # Heure locale de la copie complète, et jours pendant lesquels une copie est gardée.
    sauvegardes_heure: int = Field(default=2, ge=0, le=23)
    sauvegardes_jours: int = Field(default=30, ge=1, le=3650)
    # Secondes entre deux mises en sécurité : au pire, ce que l'on perd.
    sauvegardes_intervalle: int = Field(default=300, ge=10, le=3600)
    # Dossier des programmes PostgreSQL 18, s'ils ne sont pas dans le PATH.
    pg_bin: Path | None = None
    # Fichiers de langue de l'OCR. Sans eux, seuls les documents contenant du texte sont lus.
    tessdata_dossier: Path = Path(".dev/tessdata")
    # Service d'IA. Seul un administrateur l'active, dans l'application.
    ia_url: str = Field(default="https://api.anthropic.com", pattern="^https?://")
    # Jours pendant lesquels un poste peut servir sans connexion ; 0 pour l'interdire.
    hors_ligne_jours: int = Field(default=7, ge=0, le=60)
    # Commun aux comptes fictifs ; sans lui, la démonstration ne crée pas de compte.
    demo_mot_de_passe: SecretStr | None = None
    base_connexions: int = Field(default=10, ge=1, le=100)
    niveau_journal: str = "INFO"

    @field_validator("base_url", "base_migration_url", "base_sauvegarde_url")
    @classmethod
    def _verifier_pilote(cls, valeur: SecretStr | None) -> SecretStr | None:
        if valeur and not valeur.get_secret_value().startswith("postgresql+psycopg://"):
            raise ValueError("l'adresse doit commencer par postgresql+psycopg://")
        return valeur

    @field_validator("cle_maitresse")
    @classmethod
    def _verifier_cle(cls, valeur: SecretStr) -> SecretStr:
        try:
            taille = len(base64.b64decode(valeur.get_secret_value(), validate=True))
        except binascii.Error:
            taille = 0
        if taille != 32:
            raise ValueError("la clé doit contenir 32 octets encodés en base64")
        return valeur

    @property
    def cle_maitresse_octets(self) -> bytes:
        return base64.b64decode(self.cle_maitresse.get_secret_value())

    @property
    def documentation_visible(self) -> bool:
        return self.environnement is not Environnement.PRODUCTION


@lru_cache
def lire_configuration() -> Configuration:
    return Configuration()
