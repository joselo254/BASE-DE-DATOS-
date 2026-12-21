"""Crea un usuario de la app. Uso:
    python crear_usuario.py <username> <RECEPCIONISTA|ADMINISTRADOR|DIRECCION>
    python crear_usuario.py <username> MEDICO <id_medico>
La contraseña se pide por consola y se guarda como hash."""
import getpass
import sys

from dotenv import load_dotenv
from werkzeug.security import generate_password_hash

import db

load_dotenv()

if len(sys.argv) not in (3, 4):
    sys.exit(__doc__)

username, rol = sys.argv[1], sys.argv[2].upper()
id_medico = int(sys.argv[3]) if len(sys.argv) == 4 else None
if rol == "MEDICO" and id_medico is None:
    sys.exit("Indica el id_medico")

password = getpass.getpass("Contraseña: ")
filas = db.execute(
    "INSERT INTO usuario (username, password_hash, id_rol, id_medico) "
    "SELECT %s, %s, id_rol, %s FROM rol WHERE nombre = %s",
    (username, generate_password_hash(password), id_medico, rol),
)
print("Usuario creado." if filas else f"Rol inválido: {rol}")