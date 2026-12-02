"""Entradas con caracteres peligrosos: se rechazan con 422 y nunca con 500."""

import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app

c = TestClient(app)


def _cliente(nombre, **extra):
    datos = {
        "nombre": nombre,
        "correo": f"v-{uuid.uuid4().hex[:10]}@prueba.com",
        "contrasena": "Clave123!",
        "telefono": "9611111111",
        **extra,
    }
    return c.post("/auth/registro/cliente", json=datos)


def _distribuidor(**cambios):
    datos = {
        "nombre_marca": "Dulce Prueba",
        "nombre_encargado": "Ana López",
        "correo": f"vd-{uuid.uuid4().hex[:10]}@prueba.com",
        "contrasena": "Clave123!",
        "telefono": "9622222222",
        "direccion_local": "Calle 1",
        "terminos_condiciones": True,
        **cambios,
    }
    return c.post("/auth/registro/distribuidor", json=datos)


@pytest.mark.parametrize(
    "nombre",
    [
        "Café\x00Nulo",
        "<script>alert(1)</script>",
        "<img src=x onerror=alert(1)>",
        "Café‮etsap",
        "Café​Invisible",
        "Café\x1b[31m",
        "Café 😀",
        "Café{{7*7}}",
        "Café\\Barra",
        "Línea\nnueva",
    ],
)
def test_nombre_con_caracteres_peligrosos(nombre):
    assert _cliente(nombre).status_code == 422


@pytest.mark.parametrize(
    "nombre",
    ["Café Ñandú", "Pastelería D'Aurora & Co.", "Panadería #3 (Centro)", "María-José"],
)
def test_nombre_normal_se_acepta(nombre):
    assert _cliente(nombre).status_code == 201


def test_sql_en_texto_se_guarda_como_texto():
    r = _cliente("Robert'); DROP TABLE clientes;--")
    assert r.status_code == 201


def test_direccion_multilinea_y_limite():
    assert _distribuidor(direccion_local="Calle 1\nCol. Centro").status_code == 201
    assert _distribuidor(direccion_local="x" * 501).status_code == 422
    assert _distribuidor(direccion_local="Calle <b>1</b>").status_code == 422


def test_imagen_solo_https():
    assert _cliente("Café Http", imagen_url="http://example.com/a.png").status_code == 422
    assert _cliente("Café Js", imagen_url="javascript:alert(1)").status_code == 422
    assert _cliente("Café Https", imagen_url="https://example.com/a.png").status_code == 201


def test_contrasena_de_login_con_limite():
    r = c.post("/auth/login", json={"correo": "nadie@prueba.com", "contrasena": "a" * 129})
    assert r.status_code == 422


def test_contrasena_con_control_se_rechaza():
    datos = {
        "nombre": "Café Control",
        "correo": f"v-{uuid.uuid4().hex[:10]}@prueba.com",
        "contrasena": "Clave123!\x00",
        "telefono": "9611111111",
    }
    assert c.post("/auth/registro/cliente", json=datos).status_code == 422


def test_busqueda_con_nul_no_truena():
    correo = f"vb-{uuid.uuid4().hex[:10]}@prueba.com"
    assert _distribuidor(correo=correo).status_code == 201
    datos = {"correo": correo, "contrasena": "Clave123!", "rol": "distribuidor"}
    token = c.post("/auth/login", json=datos).json()["access_token"]
    yo = c.get("/me", headers={"Authorization": f"Bearer {token}"}).json()["id"]
    r = c.get(
        f"/distribuidores/{yo}/productos",
        params={"q": "a\x00b"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 422
