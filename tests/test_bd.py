"""Prueba de humo contra la base real (la crea el repositorio de la BD en el CI).

Comprueba que el backend se conecta como app_backend y que el esquema tiene lo que usa:
registro, login, catálogo, lotes y un pedido.
"""

import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.main import app

c = TestClient(app)
SUFIJO = uuid.uuid4().hex[:8]


def _ok(r, code=200):
    assert r.status_code == code, f"{r.request.method} {r.request.url.path} -> {r.status_code}: {r.text}"
    return r.json() if r.content else None


def _token(correo: str, rol: str) -> dict:
    datos = {"correo": correo, "contrasena": "Clave123!", "rol": rol}
    return {"Authorization": "Bearer " + _ok(c.post("/auth/login", json=datos))["access_token"]}


def test_health():
    assert _ok(c.get("/health")) == {"status": "ok"}


def test_flujo_basico_contra_la_base():
    dist, cafe = f"dist-{SUFIJO}@prueba.com", f"cafe-{SUFIJO}@prueba.com"
    _ok(c.post("/auth/registro/distribuidor", json={
        "nombre_marca": "Dulce Prueba", "nombre_encargado": "Ana López", "correo": dist,
        "contrasena": "Clave123!", "telefono": "9611111111", "direccion_local": "Calle 1",
        "terminos_condiciones": True, "banco": "BBVA", "titular": "Ana López",
        "clabe": "012345678901234567"}), 201)
    _ok(c.post("/auth/registro/cliente", json={
        "nombre": "Café Prueba", "correo": cafe, "contrasena": "Clave123!",
        "telefono": "9633333333"}), 201)
    d, cl = _token(dist, "distribuidor"), _token(cafe, "cliente")
    yo = _ok(c.get("/me", headers=d))

    producto = _ok(c.post("/productos", headers=d, json={
        "nombre": f"Pastel {SUFIJO}", "unidad_medida": "PZ", "precio_unitario": 350.5,
        "categoria": "Pasteles", "imagen_url": "https://x.com/p.jpg"}), 201)
    caducidad = (datetime.now(UTC) + timedelta(days=5)).isoformat()
    _ok(c.post("/lotes", headers=d, json={
        "id_producto": producto["id_producto"], "stock": 20, "caducidad": caducidad}), 201)

    pedido = _ok(c.post("/pedidos", headers=cl, json={
        "id_distribuidor": yo["id"], "direccion_entrega": "Av. Central 10",
        "items": [{"id_producto": producto["id_producto"], "cantidad": 3}]}), 201)
    assert pedido["total_productos"] == 1051.5
    assert _ok(c.get("/mis-pedidos?tab=activos", headers=cl))["total"] == 1
