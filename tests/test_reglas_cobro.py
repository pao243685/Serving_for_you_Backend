"""Reglas de cobro: anticipo antes del final, efectivo solo al entregar y reembolso completo
de lo cobrado al cancelar. Corre contra la base real (la BD también aplica estas reglas)."""

import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.main import app

c = TestClient(app)
SUFIJO = uuid.uuid4().hex[:8]
COMPROBANTE = {"comprobante_url": "https://x.com/comprobante.png"}
TRANSFERENCIA = {"metodo": "TRANSFERENCIA", **COMPROBANTE}
EFECTIVO = {"metodo": "EFECTIVO"}


def _ok(r, code=200):
    assert r.status_code == code, f"{r.request.method} {r.request.url.path} -> {r.status_code}: {r.text}"
    return r.json() if r.content else None


def _token(correo: str, rol: str) -> dict:
    datos = {"correo": correo, "contrasena": "Clave123!", "rol": rol}
    return {"Authorization": "Bearer " + _ok(c.post("/auth/login", json=datos))["access_token"]}


def _preparar():
    dist, cafe = f"rd-{SUFIJO}@prueba.com", f"rc-{SUFIJO}@prueba.com"
    _ok(c.post("/auth/registro/distribuidor", json={
        "nombre_marca": "Dulce Cobros", "nombre_encargado": "Ana López", "correo": dist,
        "contrasena": "Clave123!", "telefono": "9611111111", "direccion_local": "Calle 1",
        "terminos_condiciones": True}), 201)
    _ok(c.post("/auth/registro/cliente", json={
        "nombre": "Café Cobros", "correo": cafe, "contrasena": "Clave123!",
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
    return d, cl, yo["id"], items


D, CL, ID_DIST, ITEMS = _preparar()


def _pedido(validado: bool = True) -> str:
    p = _ok(c.post("/pedidos", headers=CL, json={
        "id_distribuidor": ID_DIST, "direccion_entrega": "Av. Central 10", "items": ITEMS}), 201)
    pid = p["id_pedido"]
    if validado:
        manana = (datetime.now(UTC) + timedelta(days=1)).isoformat()
        _ok(c.post(f"/pedidos/{pid}/anticipo/comprobante", headers=CL, json=COMPROBANTE))
        _ok(c.post(f"/pedidos/{pid}/anticipo/validar", headers=D,
                   json={"fecha_entrega_estimada": manana}))
    return pid


def test_sin_anticipo_confirmado_no_se_liquida():
    pid = _pedido(validado=False)
    p = _ok(c.get(f"/pedidos/{pid}", headers=D))
    assert not p["acciones"]["registrar_liquidacion"]
    assert c.post(f"/pedidos/{pid}/liquidacion", headers=D, json=TRANSFERENCIA).status_code == 409


def test_efectivo_solo_en_ruta_o_entregado():
    pid = _pedido()
    p = _ok(c.get(f"/pedidos/{pid}", headers=D))
    assert p["estatus"] == "EN_PROCESO"
    assert p["acciones"]["registrar_liquidacion"] and not p["acciones"]["liquidar_en_efectivo"]
    r = c.post(f"/pedidos/{pid}/liquidacion", headers=D, json=EFECTIVO)
    assert r.status_code == 409 and "efectivo" in r.json()["detail"]

    p = _ok(c.post(f"/pedidos/{pid}/completar-armado", headers=D))
    assert p["acciones"]["liquidar_en_efectivo"]
    p = _ok(c.post(f"/pedidos/{pid}/liquidacion", headers=D, json=EFECTIVO))
    assert p["estado_cobro"] == "PAGADO" and p["estatus"] == "EN_ENVIO"


def test_prepago_por_transferencia_no_cambia_la_entrega():
    pid = _pedido()
    p = _ok(c.post(f"/pedidos/{pid}/liquidacion", headers=D, json=TRANSFERENCIA))
    assert p["estado_cobro"] == "PAGADO"
    assert p["estatus"] == "EN_PROCESO" and p["fecha_entrega_real"] is None
    assert p["acciones"]["completar_armado"] and p["acciones"]["confirmar_entrega"]


def test_cancelar_pagado_completo_reembolsa_todo():
    pid = _pedido()
    pagado = _ok(c.post(f"/pedidos/{pid}/liquidacion", headers=D, json=TRANSFERENCIA))
    total = pagado["monto_cobrado"]

    p = _ok(c.post(f"/pedidos/{pid}/cancelar-proveedor", headers=D, json={"motivo": "Sin insumos"}))
    assert p["estado_cobro"] == "REEMBOLSO_PENDIENTE" and p["reembolso_pendiente"]
    assert p["monto_por_reembolsar"] == total == p["total_productos"]
    assert p["acciones"]["registrar_reembolso"]
    tab = _ok(c.get("/cobranza?tab=reembolsos", headers=D))
    assert any(x["id_pedido"] == pid for x in tab["pedidos"])

    p = _ok(c.post(f"/pedidos/{pid}/reembolso", headers=D, json=COMPROBANTE))
    assert p["estado_cobro"] == "REEMBOLSADO" and not p["reembolso_pendiente"]
    assert p["monto_por_reembolsar"] == 0
    assert all(x["fecha_reembolso"] for x in p["pagos"] if x["estado"] == "CONFIRMADO")
    assert c.post(f"/pedidos/{pid}/reembolso", headers=D, json=COMPROBANTE).status_code == 409


def test_cancelar_solo_con_anticipo_reembolsa_el_anticipo():
    pid = _pedido()
    p = _ok(c.post(f"/pedidos/{pid}/cancelar-proveedor", headers=D, json={"motivo": "Sin insumos"}))
    anticipo = next(x for x in p["pagos"] if x["tipo"] == "ANTICIPO")
    final = next(x for x in p["pagos"] if x["tipo"] == "FINAL")
    assert final["estado"] == "ANULADO"
    assert p["monto_por_reembolsar"] == anticipo["monto"]
    assert c.post(f"/pedidos/{pid}/liquidacion", headers=D, json=TRANSFERENCIA).status_code == 409


def test_cancelar_sin_cobros_no_pide_reembolso():
    pid = _pedido(validado=False)
    p = _ok(c.post(f"/pedidos/{pid}/cancelar", headers=CL, json={}))
    assert p["estado_cobro"] == "SIN_COBROS" and not p["acciones"]["registrar_reembolso"]
    assert c.post(f"/pedidos/{pid}/reembolso", headers=D, json=COMPROBANTE).status_code == 409


def test_cliente_cancela_en_preparacion_pierde_el_anticipo():
    pid = _pedido()
    p = _ok(c.get(f"/pedidos/{pid}", headers=CL))
    assert p["estatus"] == "EN_PROCESO" and p["acciones"]["cancelar_retiene_anticipo"]
    anticipo = next(x for x in p["pagos"] if x["tipo"] == "ANTICIPO")["monto"]

    r = c.post(f"/pedidos/{pid}/cancelar", headers=CL, json={})
    assert r.status_code == 409 and "no se te reembolsará" in r.json()["detail"]
    assert _ok(c.get(f"/pedidos/{pid}", headers=CL))["estatus"] == "EN_PROCESO"

    p = _ok(c.post(f"/pedidos/{pid}/cancelar", headers=CL, json={"acepto_retencion": True}))
    assert p["estatus"] == "CANCELADO" and p["anticipo_retenido"]
    assert p["estado_cobro"] == "ANTICIPO_RETENIDO" and p["monto_retenido"] == anticipo
    assert not p["reembolso_pendiente"] and p["monto_por_reembolsar"] == 0
    assert not p["acciones"]["registrar_reembolso"]
    r = c.post(f"/pedidos/{pid}/reembolso", headers=D, json=COMPROBANTE)
    assert r.status_code == 409 and "retenido" in r.json()["detail"]
    tab = _ok(c.get("/cobranza?tab=reembolsos", headers=D))
    assert all(x["id_pedido"] != pid for x in tab["pedidos"])


def test_cliente_cancela_en_preparacion_con_todo_pagado_recupera_solo_el_final():
    pid = _pedido()
    p = _ok(c.post(f"/pedidos/{pid}/liquidacion", headers=D, json=TRANSFERENCIA))
    final = next(x for x in p["pagos"] if x["tipo"] == "FINAL")["monto"]
    p = _ok(c.post(f"/pedidos/{pid}/cancelar", headers=CL, json={"acepto_retencion": True}))
    assert p["estado_cobro"] == "REEMBOLSO_PENDIENTE" and p["monto_por_reembolsar"] == final
    p = _ok(c.post(f"/pedidos/{pid}/reembolso", headers=D, json=COMPROBANTE))
    assert p["estado_cobro"] == "ANTICIPO_RETENIDO"
    anticipo = next(x for x in p["pagos"] if x["tipo"] == "ANTICIPO")
    assert anticipo["fecha_reembolso"] is None


def test_distribuidor_cancela_en_preparacion_si_reembolsa():
    pid = _pedido()
    p = _ok(c.post(f"/pedidos/{pid}/cancelar-proveedor", headers=D, json={"motivo": "Sin insumos"}))
    assert not p["anticipo_retenido"] and p["estado_cobro"] == "REEMBOLSO_PENDIENTE"
    assert p["monto_retenido"] == 0


def test_cliente_cancela_antes_de_preparacion_sin_retencion():
    pid = _pedido(validado=False)
    p = _ok(c.get(f"/pedidos/{pid}", headers=CL))
    assert not p["acciones"]["cancelar_retiene_anticipo"]
    p = _ok(c.post(f"/pedidos/{pid}/cancelar", headers=CL, json={}))
    assert p["estatus"] == "CANCELADO" and not p["anticipo_retenido"]
