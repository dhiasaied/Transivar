"""Accès à PostgreSQL."""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

from transivar_server.config import Configuration


def creer_moteur(configuration: Configuration) -> Engine:
    return create_engine(
        configuration.base_url.get_secret_value(),
        pool_size=configuration.base_connexions,
        max_overflow=0,
        # Une rafale, à l'ouverture des bureaux par exemple, patiente au lieu d'échouer.
        pool_timeout=10,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 3, "application_name": "transivar-api"},
    )


def ouvrir_session(request: Request) -> Iterator[Session]:
    """Une transaction par requête : validée si tout réussit, annulée sinon.

    La portée « function » de ``Transaction`` valide avant l'envoi de la réponse :
    un échec tardif est ainsi bien signalé au poste.
    """
    with Session(request.app.state.moteur) as session:
        try:
            yield session
            session.commit()
        except BaseException:
            session.rollback()
            raise


Transaction = Annotated[Session, Depends(ouvrir_session, scope="function")]
