"""Crea un usuario de la app. Uso:
    python crear_usuario.py <username> <RECEPCIONISTA|ADMINISTRADOR|DIRECCION>
La contraseña se pide por consola y se guarda como hash."""
import getpass
import sys

from dotenv import load_dotenv
from werkzeug.security import generate_password_hash

import db

load_dotenv()

if len(sys.argv) != 3:
    sys.exit(__doc__)

username, rol = sys.argv[1], sys.argv[2].upper()
password = getpass.getpass("Contraseña: ")
filas = db.execute(
    "INSERT INTO usuario (username, password_hash, id_rol) "
    "SELECT %s, %s, id_rol FROM rol WHERE nombre = %s",
    (username, generate_password_hash(password), rol),
)
print("Usuario creado." if filas else f"Rol inválido: {rol}")
