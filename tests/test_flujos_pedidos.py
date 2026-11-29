"""Flujos completos de pedidos contra la base real.

La BD guarda el pedido repartido en tablas (pedidos + subtipos + bitácora) y el backend
trabaja con la vista v_pedidos. Estas pruebas recorren cada camino de la API para comprobar
que la vista lee y escribe bien en todos los casos.
"""

import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.main import app

c = TestClient(app)
SUFIJO = uuid.uuid4().hex[:8]
COMPROBANTE = {"comprobante_url": "https://x.com/comprobante.png"}


def _ok(r, code=200):
    assert r.status_code == code, f"{r.request.method} {r.request.url.path} -> {r.status_code}: {r.text}"
    return r.json() if r.content else None


def _token(correo: str, rol: str) -> dict:
    datos = {"correo": correo, "contrasena": "Clave123!", "rol": rol}
    return {"Authorization": "Bearer " + _ok(c.post("/auth/login", json=datos))["access_token"]}


def _preparar():
    dist, cafe = f"fd-{SUFIJO}@prueba.com", f"fc-{SUFIJO}@prueba.com"
    _ok(c.post("/auth/registro/distribuidor", json={
        "nombre_marca": "Dulce Flujos", "nombre_encargado": "Ana López", "correo": dist,
        "contrasena": "Clave123!", "telefono": "9611111111", "direccion_local": "Calle 1",
        "terminos_condiciones": True, "banco": "BBVA", "titular": "Ana López",
        "clabe": "012345678901234567"}), 201)
    _ok(c.post("/auth/registro/cliente", json={
        "nombre": "Café Flujos", "correo": cafe, "contrasena": "Clave123!",
        "telefono": "9633333333"}), 201)
    d, cl = _token(dist, "distribuidor"), _token(cafe, "cliente")
    yo = _ok(c.get("/me", headers=d))
    producto = _ok(c.post("/productos", headers=d, json={
        "nombre": f"Pay {SUFIJO}", "unidad_medida": "PZ", "precio_unitario": 100,
        "categoria": "Pasteles", "imagen_url": "https://x.com/p.jpg"}), 201)
    caducidad = (datetime.now(UTC) + timedelta(days=10)).isoformat()
    _ok(c.post("/lotes", headers=d, json={
        "id_producto": producto["id_producto"], "stock": 100, "caducidad": caducidad}), 201)
    items = [{"id_producto": producto["id_producto"], "cantidad": 2}]
    return d, cl, yo["id"], cafe, items


def test_flujos_de_pedidos():
    d, cl, id_dist, correo_cafe, items = _preparar()
    manana = (datetime.now(UTC) + timedelta(days=1)).isoformat()

    # 1. En línea: comprobante -> validar (fecha estimada) -> armado -> saldo -> entrega
    p = _ok(c.post("/pedidos", headers=cl, json={
        "id_distribuidor": id_dist, "direccion_entrega": "Av. Central 10", "items": items}), 201)
    pid = p["id_pedido"]
    assert p["estatus"] == "PENDIENTE" and p["direccion_entrega"] == "Av. Central 10"
    assert p["fecha_entrega_estimada"] is None
    p = _ok(c.post(f"/pedidos/{pid}/anticipo/comprobante", headers=cl, json=COMPROBANTE))
    assert p["estatus"] == "POR_VALIDAR"
    p = _ok(c.post(f"/pedidos/{pid}/anticipo/validar", headers=d,
                   json={"fecha_entrega_estimada": manana}))
    assert p["estatus"] == "EN_PROCESO" and p["fecha_entrega_estimada"] is not None
    p = _ok(c.post(f"/pedidos/{pid}/completar-armado", headers=d))
    assert p["estatus"] == "EN_ENVIO"
    _ok(c.post(f"/pedidos/{pid}/liquidacion", headers=d, json={"metodo": "EFECTIVO"}))
    p = _ok(c.post(f"/pedidos/{pid}/confirmar-entrega", headers=d))
    assert p["estatus"] == "ENTREGADO" and p["fecha_entrega_real"] is not None

    # 2. Cancelado por el cliente (sin motivo)
    p = _ok(c.post("/pedidos", headers=cl, json={
        "id_distribuidor": id_dist, "direccion_entrega": "Av. Central 10", "items": items}), 201)
    p = _ok(c.post(f"/pedidos/{p['id_pedido']}/cancelar", headers=cl, json={}))
    assert p["estatus"] == "CANCELADO" and p["cancelado_por"] == "CLIENTE"
    assert p["fecha_cancelacion"] is not None

    # 3. Cancelado por el distribuidor con anticipo cobrado, y reembolso
    p = _ok(c.post("/pedidos", headers=cl, json={
        "id_distribuidor": id_dist, "direccion_entrega": "Av. Central 10", "items": items}), 201)
    pid = p["id_pedido"]
    _ok(c.post(f"/pedidos/{pid}/anticipo/comprobante", headers=cl, json=COMPROBANTE))
    _ok(c.post(f"/pedidos/{pid}/anticipo/validar", headers=d,
               json={"fecha_entrega_estimada": manana}))
    p = _ok(c.post(f"/pedidos/{pid}/cancelar-proveedor", headers=d, json={"motivo": "Sin insumos"}))
    assert p["cancelado_por"] == "PROVEEDOR" and p["motivo_cancelacion"] == "Sin insumos"
    _ok(c.post(f"/pedidos/{pid}/reembolso", headers=d, json=COMPROBANTE))

    # 4. Orden manual a nombre de un cliente registrado
    p = _ok(c.post("/pedidos/manual", headers=d, json={
        "correo_cliente": correo_cafe, "direccion_entrega": "Calle Teléfono 3", "items": items}), 201)
    assert p["estatus"] == "PENDIENTE" and p["cliente"]["nombre"] == "Café Flujos"

    # 5. Venta de mostrador con cliente registrado y sin cuenta
    p = _ok(c.post("/pedidos/manual-cobro-unico", headers=d, json={
        "correo_cliente": correo_cafe, "metodo": "EFECTIVO", "items": items}), 201)
    assert p["estatus"] == "ENTREGADO" and p["fecha_entrega_real"] is not None
    p = _ok(c.post("/pedidos/manual-cobro-unico", headers=d, json={
        "metodo": "EFECTIVO", "items": items}), 201)
    assert p["estatus"] == "ENTREGADO" and p["direccion_entrega"]

    # 6. Consultas
    assert _ok(c.get("/mis-pedidos?tab=activos", headers=cl))["total"] >= 1
    assert _ok(c.get("/pedidos?q=Central", headers=d))["total"] >= 1
    assert _ok(c.get(f"/pedidos/{pid}", headers=cl))["estatus"] == "CANCELADO"
    _ok(c.get("/cobranza", headers=d))
