"""Ponto de entrada do executável: inicia a interface web local e abre o navegador."""
import sys

from app.web import main

if __name__ == "__main__":
    main(["--open", *sys.argv[1:]])
