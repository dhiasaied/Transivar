"""Couleurs et styles. Vert, orange et rouge sont réservés aux états et aux couloirs."""

from pathlib import Path

FLECHE = (Path(__file__).parent / "ressources" / "fleche.svg").as_posix()

ENCRE = "#16232E"
ENCRE_DOUCE = "#566573"
FOND = "#F3F5F7"
SURFACE = "#FFFFFF"
TRAIT = "#D8DEE4"
BORD = "#9AA7B3"
BARRE = "#142B40"
BARRE_TEXTE = "#C4D0DB"
BARRE_ACTIVE = "#254766"
ACCENT = "#1D5C96"
ACCENT_FONCE = "#164873"
ACCENT_PALE = "#DCE8F3"

# Seconde série des graphiques : distincte de l'accent, y compris pour un daltonien.
SERIE_2 = "#C8741A"
VERT = "#1E7B4D"
ORANGE = "#B45F06"
ROUGE = "#B3261E"
NEUTRE = "#7A8793"

STYLE = f"""
* {{ font-family: "Segoe UI"; font-size: 10pt; color: {ENCRE}; }}
QMainWindow, QDialog, QMessageBox, #contenu, #connexion {{ background: {FOND}; }}
QLabel {{ background: transparent; }}
QToolTip {{ background: {ENCRE}; color: white; border: none; padding: 6px; }}

#barre {{ background: {BARRE}; }}
#menu {{ background: {BARRE}; border: none; }}
#marque {{ color: white; font-size: 15pt; font-weight: 600; }}
#barre QPushButton {{
    color: {BARRE_TEXTE}; background: transparent; border: 2px solid transparent;
    border-radius: 6px; padding: 8px 12px; text-align: left;
}}
#barre QPushButton:hover {{ color: white; }}
#barre QPushButton:checked {{ color: white; background: {BARRE_ACTIVE}; font-weight: 600; }}
#barre QPushButton:focus {{ border-color: {BARRE_TEXTE}; }}
#barre QLabel {{ color: {BARRE_TEXTE}; }}
#barre #marque, #barre #personne {{ color: white; }}

#titre {{ font-size: 18pt; font-weight: 600; }}
#marque_connexion {{ font-size: 26pt; font-weight: 600; color: {BARRE}; }}
#constat {{ font-size: 13pt; font-weight: 600; }}
#section {{ font-size: 12pt; font-weight: 600; }}
#discret {{ color: {ENCRE_DOUCE}; }}
#erreur {{ color: {ROUGE}; }}
#succes {{ color: {VERT}; }}
#alerte {{ color: {ORANGE}; }}
#bandeau {{ background: {ACCENT_PALE}; border-bottom: 1px solid {TRAIT}; }}
#panneau {{ background: {SURFACE}; border: 1px solid {TRAIT}; border-radius: 8px; }}
#trait {{ background: {TRAIT}; border: none; }}
#intitule {{ font-weight: 600; }}
#chiffre {{ font-size: 19pt; font-weight: 600; }}
#tuile {{
    background: {SURFACE}; border: 1px solid {TRAIT}; border-radius: 8px; padding: 0;
}}
#tuile:enabled:hover {{ border-color: {ACCENT}; }}
#tuile:focus {{ border: 2px solid {ACCENT}; padding: 0; }}
#apercu {{ background: #DDE3E8; border: 1px solid {TRAIT}; border-radius: 8px; }}
QPushButton#retenir, QPushButton#ecarter {{ padding: 6px 12px; }}
QPushButton#retenir:checked {{ background: {VERT}; border-color: {VERT}; color: white; }}
QPushButton#ecarter:checked {{ background: {NEUTRE}; border-color: {NEUTRE}; color: white; }}
#total {{ font-size: 15pt; font-weight: 600; }}

QLineEdit, QPlainTextEdit, QListWidget, QComboBox {{
    background: {SURFACE}; border: 1px solid {BORD}; border-radius: 6px; padding: 7px 9px;
    selection-background-color: {ACCENT}; selection-color: white;
}}
QLineEdit:focus, QPlainTextEdit:focus, QListWidget:focus, QComboBox:focus {{
    border: 2px solid {ACCENT}; padding: 6px 8px;
}}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ image: url("{FLECHE}"); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{
    background: {SURFACE}; border: 1px solid {BORD}; selection-background-color: {ACCENT_PALE};
    selection-color: {ENCRE};
}}
QCheckBox {{ spacing: 8px; padding: 3px; }}

QPushButton {{
    background: {SURFACE}; border: 1px solid {BORD}; border-radius: 6px; padding: 8px 16px;
}}
QPushButton:hover {{ border-color: {ACCENT}; color: {ACCENT}; }}
QPushButton:focus {{ border: 2px solid {ACCENT}; padding: 7px 15px; }}
QPushButton:disabled {{ color: {NEUTRE}; border-color: {TRAIT}; background: {FOND}; }}
QPushButton#principal {{ background: {ACCENT}; border-color: {ACCENT}; color: white; }}
QPushButton#principal:hover {{ background: {ACCENT_FONCE}; color: white; }}
QPushButton#principal:focus {{ border-color: {ENCRE}; }}
QPushButton#principal:disabled {{ background: {BORD}; border-color: {BORD}; }}
QPushButton#lien {{ background: transparent; border: none; color: {ACCENT}; padding: 6px 2px; }}
QPushButton#lien:focus {{ text-decoration: underline; }}

QTableWidget {{
    background: {SURFACE}; border: 1px solid {TRAIT}; border-radius: 8px; gridline-color: {TRAIT};
    selection-background-color: {ACCENT_PALE}; selection-color: {ENCRE};
    alternate-background-color: {SURFACE};
}}
QTableWidget:focus {{ border-color: {ACCENT}; }}
QTableWidget::item {{ padding: 4px 10px; border-bottom: 1px solid {TRAIT}; }}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{
    background: {SURFACE}; color: {ENCRE_DOUCE}; border: none;
    border-bottom: 1px solid {BORD}; padding: 8px 10px; font-weight: 600;
}}

QTabWidget::pane {{ border: none; border-top: 1px solid {TRAIT}; }}
QTabBar::tab {{
    background: transparent; color: {ENCRE_DOUCE}; padding: 9px 4px; margin-right: 22px;
    border-bottom: 3px solid transparent;
}}
QTabBar::tab:selected {{ color: {ENCRE}; font-weight: 600; border-bottom-color: {ACCENT}; }}
QTabBar::tab:focus {{ color: {ACCENT}; }}
QTabBar {{ qproperty-drawBase: 0; }}

QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 12px; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; }}
QScrollBar::handle {{ background: #B8C2CC; border-radius: 4px; margin: 2px; min-height: 30px; }}
QScrollBar::handle:hover {{ background: {NEUTRE}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
"""
