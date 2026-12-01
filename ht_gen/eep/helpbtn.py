"""Small round '?' button that opens a plain-English explainer —
same look and feel as the main-window helpers in ht_gen/app.py,
kept here so the eep tabs can use it without importing the app."""
from PySide6.QtWidgets import QMessageBox, QPushButton


def help_btn(parent, title, text):
    b = QPushButton("?")
    b.setFixedSize(20, 20)
    b.setStyleSheet(
        "QPushButton{border-radius:10px;border:1px solid #9ab;"
        "background:#eaf1f5;color:#264d66;font-weight:bold;padding:0}"
        "QPushButton:hover{background:#d7e6ef}")
    b.setToolTip(title)
    b.clicked.connect(lambda: QMessageBox.information(
        parent, title, text))
    return b
