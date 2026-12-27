"""Tradutor ao vivo: ouve um programa, o PC ou o microfone e legenda em português."""

import ctypes
import logging

from motor import PASTA  # primeiro: prepara a saída de texto quando não há console
from interface import Menu


def main():
    logging.basicConfig(
        filename=PASTA / "tradutor.log",
        level=logging.WARNING,
        format="%(asctime)s %(levelname)s %(message)s",
        encoding="utf-8",
    )
    try:
        # Mostra o ícone do programa, e não o do Python, na barra de tarefas.
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("TradutorAoVivo")
    except (AttributeError, OSError):
        pass
    Menu().mainloop()


if __name__ == "__main__":
    main()
