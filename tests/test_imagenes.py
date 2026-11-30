"""Subida de imágenes a S3. Se usa un S3 falso: el CI no tiene acceso a AWS."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app
from app.services import imagenes

c = TestClient(app)
SUFIJO = uuid.uuid4().hex[:8]

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
PDF = b"%PDF-1.4\n" + b"\x00" * 64


class S3Falso:
    def __init__(self):
        self.objetos = {}

    def put_object(self, Bucket, Key, Body, **extra):
        self.objetos[Key] = (Bucket, Body, extra)

    def delete_object(self, Bucket, Key):
        self.objetos.pop(Key, None)

    def generate_presigned_url(self, operacion, Params, ExpiresIn):
        return f"https://firmado.example/{Params['Key']}?vence={ExpiresIn}"


@pytest.fixture
def s3(monkeypatch):
    falso = S3Falso()
    monkeypatch.setattr(imagenes, "_s3", lambda: falso)
    monkeypatch.setattr(settings, "s3_imagenes_bucket", "sfy-imagenes-prueba")
    return falso


def _ok(r, code=200):
    assert r.status_code == code, f"{r.request.method} {r.request.url.path} -> {r.status_code}: {r.text}"
    return r.json() if r.content else None


def _cuentas():
    dist, cafe = f"id-{SUFIJO}@prueba.com", f"ic-{SUFIJO}@prueba.com"
    _ok(c.post("/auth/registro/distribuidor", json={
        "nombre_marca": "Dulce Imagen", "nombre_encargado": "Ana López", "correo": dist,
        "contrasena": "Clave123!", "telefono": "9611111111", "direccion_local": "Calle 1",
        "terminos_condiciones": True}), 201)
    _ok(c.post("/auth/registro/cliente", json={
        "nombre": "Café Imagen", "correo": cafe, "contrasena": "Clave123!",
        "telefono": "9633333333"}), 201)

    def token(correo, rol):
        datos = {"correo": correo, "contrasena": "Clave123!", "rol": rol}
        return {"Authorization": "Bearer " + _ok(c.post("/auth/login", json=datos))["access_token"]}

    return token(dist, "distribuidor"), token(cafe, "cliente")


def _subir(headers, tipo, datos, nombre="archivo.png"):
    return c.post("/imagenes", headers=headers, data={"tipo": tipo},
                  files={"archivo": (nombre, datos, "application/octet-stream")})


def test_subida_de_imagenes(s3):
    d, cl = _cuentas()

    # Producto: el archivo va a S3 y el producto guarda solo la URL
    url = _ok(_subir(d, "producto", PNG), 201)["url"]
    assert url.startswith("https://sfy-imagenes-prueba.s3.us-east-1.amazonaws.com/productos/")
    assert url.endswith(".png")
    key = url.split(".amazonaws.com/")[1]
    assert s3.objetos[key][2]["ContentType"] == "image/png"
    prod = _ok(c.post("/productos", headers=d, json={
        "nombre": f"Pay {SUFIJO}", "unidad_medida": "PZ", "precio_unitario": 100,
        "categoria": "Pasteles", "imagen_url": url}), 201)
    assert prod["imagen_url"] == url

    # Reglas: rol, formato real y tamaño
    assert _subir(cl, "producto", PNG).status_code == 403
    assert _subir(d, "producto", b"hola, no soy imagen", "falsa.png").status_code == 415
    assert _subir(d, "producto", PDF, "x.pdf").status_code == 415
    assert _subir(d, "comprobante", PDF[:0]).status_code == 415
    grande = PNG + b"\x00" * imagenes.max_bytes()
    assert _subir(d, "producto", grande).status_code == 413
    assert _subir(d, "otro", PNG).status_code == 422
    assert c.post("/imagenes", data={"tipo": "perfil"},
                  files={"archivo": ("a.png", PNG)}).status_code == 401

    # Perfil: sube y guarda la URL en un paso
    perfil = _ok(c.put("/me/imagen", headers=cl, files={"archivo": ("logo.jpg", JPG)}))
    assert perfil["imagen_url"].endswith(".jpg") and "/perfiles/" in perfil["imagen_url"]
    assert _ok(c.get("/me", headers=cl))["imagen_url"] == perfil["imagen_url"]

    # Comprobante: privado; en el pedido se devuelve con enlace firmado
    caducidad = (datetime.now(UTC) + timedelta(days=10)).isoformat()
    _ok(c.post("/lotes", headers=d, json={
        "id_producto": prod["id_producto"], "stock": 10, "caducidad": caducidad}), 201)
    yo = _ok(c.get("/me", headers=d))
    pedido = _ok(c.post("/pedidos", headers=cl, json={
        "id_distribuidor": yo["id"], "direccion_entrega": "Av. Central 10",
        "items": [{"id_producto": prod["id_producto"], "cantidad": 1}]}), 201)
    comp = _ok(_subir(cl, "comprobante", PDF, "pago.pdf"), 201)["url"]
    assert "/comprobantes/" in comp and comp.endswith(".pdf")
    assert "CacheControl" not in s3.objetos[comp.split(".amazonaws.com/")[1]][2]
    pedido = _ok(c.post(f"/pedidos/{pedido['id_pedido']}/anticipo/comprobante", headers=cl,
                        json={"comprobante_url": comp}))
    anticipo = next(p for p in pedido["pagos"] if p["tipo"] == "ANTICIPO")
    assert anticipo["comprobante_url"].startswith("https://firmado.example/comprobantes/")


def test_sin_bucket_configurado(monkeypatch):
    monkeypatch.setattr(settings, "s3_imagenes_bucket", "")
    with pytest.raises(imagenes.AlmacenamientoNoConfigurado):
        imagenes.subir("producto", PNG)


def test_urls_externas_no_se_firman(s3):
    externa = "https://otro-sitio.com/comprobantes/a.pdf"
    assert imagenes.url_para_mostrar(externa) == externa
    publica = imagenes._url("productos/a.png")
    assert imagenes.url_para_mostrar(publica) == publica
    assert imagenes.url_para_mostrar(None) is None


def _form_distribuidor(correo):
    return {
        "nombre_marca": "Dulce Form", "nombre_encargado": "Ana López", "correo": correo,
        "contrasena": "Clave123!", "telefono": "9611111111", "direccion_local": "Calle 1",
        "terminos_condiciones": "true",
    }


def test_registro_con_imagen_por_form_data(s3):
    # Distribuidor con logo: se sube a S3 y el perfil guarda la URL
    correo = f"rd-{SUFIJO}@prueba.com"
    r = c.post("/auth/registro/distribuidor", data=_form_distribuidor(correo),
               files={"imagen": ("logo.png", PNG, "image/png")})
    assert r.status_code == 201, r.text
    token = _ok(c.post("/auth/login", json={"correo": correo, "contrasena": "Clave123!"}))
    perfil = _ok(c.get("/me", headers={"Authorization": "Bearer " + token["access_token"]}))
    assert "/perfiles/" in perfil["imagen_url"] and perfil["imagen_url"].endswith(".png")
    assert perfil["imagen_url"].split(".amazonaws.com/")[1] in s3.objetos

    # Cliente por form-data sin imagen
    r = c.post("/auth/registro/cliente", data={
        "nombre": "Café Form", "correo": f"rc-{SUFIJO}@prueba.com",
        "contrasena": "Clave123!", "telefono": "9633333333"})
    assert r.status_code == 201, r.text

    # Cliente con foto (JPG)
    r = c.post("/auth/registro/cliente", data={
        "nombre": "Café Foto", "correo": f"rf-{SUFIJO}@prueba.com",
        "contrasena": "Clave123!", "telefono": "9633333333"},
        files={"imagen": ("foto.jpg", JPG, "image/jpeg")})
    assert r.status_code == 201, r.text

    # El logo aparece en la lista de distribuidores y en su catálogo
    cafe = _ok(c.post("/auth/login", json={"correo": f"rf-{SUFIJO}@prueba.com", "contrasena": "Clave123!"}))
    hc = {"Authorization": "Bearer " + cafe["access_token"]}
    lista = _ok(c.get("/distribuidores", headers=hc, params={"q": "Dulce Form"}))["distribuidores"]
    mio = next(x for x in lista if x["imagen_url"] == perfil["imagen_url"])
    catalogo = _ok(c.get(f"/distribuidores/{mio['id_distribuidor']}/productos", headers=hc))
    assert catalogo["distribuidor"]["imagen_url"] == perfil["imagen_url"]

    # Imagen inválida: no se crea la cuenta
    otro = f"rx-{SUFIJO}@prueba.com"
    r = c.post("/auth/registro/distribuidor", data=_form_distribuidor(otro),
               files={"imagen": ("logo.png", b"no es imagen", "image/png")})
    assert r.status_code == 415
    assert c.post("/auth/login", json={"correo": otro, "contrasena": "Clave123!"}).status_code == 401

    # Correo repetido: 409 y la imagen subida se borra de S3
    antes = len(s3.objetos)
    r = c.post("/auth/registro/distribuidor", data=_form_distribuidor(correo),
               files={"imagen": ("logo.png", PNG, "image/png")})
    assert r.status_code == 409
    assert len(s3.objetos) == antes

    # Campo faltante en form-data: 422 con el campo señalado
    datos = _form_distribuidor(f"rz-{SUFIJO}@prueba.com")
    del datos["telefono"]
    r = c.post("/auth/registro/distribuidor", data=datos)
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "telefono"]
