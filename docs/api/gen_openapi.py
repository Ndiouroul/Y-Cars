"""Génère docs/api/openapi.yaml à partir de la table de routes réelle (/api/v1) et des docstrings."""
import json, os, re, sys
os.environ.setdefault("STORAGE_PATH", "/tmp/ym")
from ymotors import create_app
app = create_app(TESTING=True, AUTO_MIGRATE=False)
SERVICE = {"/gpu/contributions", "/metrics"}
SIGNED = {"/ygpu/callback", "/webhooks/payments/{provider}"}
DEVICE = {"/local/snapshot", "/local/sync"}
PUBLIC = {"/health", "/auth/register", "/auth/verify-email", "/auth/resend-verification", "/auth/login",
          "/auth/refresh", "/auth/forgot-password", "/auth/reset-password", "/search/{domain}",
          "/referentials/{kind}", "/profiles/{username}", "/users/{username}/reviews", "/subscriptions/plans",
          "/shops/{shop_id}/products"}
paths, seen = {}, {}
for rule in sorted(app.url_map.iter_rules(), key=lambda r: r.rule):
    if not rule.rule.startswith("/api/v1"):
        continue
    path = re.sub(r"<(?:[a-z]+:)?([a-z_]+)>", r"{\1}", rule.rule[len("/api/v1"):]) or "/"
    view = app.view_functions[rule.endpoint]
    doc = (view.__doc__ or "").strip().split("\n")[0] or rule.endpoint.split(".")[-1].replace("_", " ")
    tag = path.strip("/").split("/")[0] or "root"
    for m in sorted(rule.methods - {"HEAD", "OPTIONS"}):
        oid = f"{rule.endpoint.split('.')[-1]}_{m.lower()}"
        seen[oid] = seen.get(oid, 0) + 1
        op = {"tags": [tag], "summary": doc, "operationId": oid if seen[oid] == 1 else f"{oid}_{seen[oid]}",
              "responses": {"200": {"$ref": "#/components/responses/Envelope"},
                            "4XX": {"$ref": "#/components/responses/Error"}}}
        params = re.findall(r"{([a-z_]+)}", path)
        if params:
            op["parameters"] = [{"name": p, "in": "path", "required": True, "schema": {"type": "string"}} for p in params]
        if path in SERVICE:
            op["security"] = [{"serviceToken": []}]
        elif path in SIGNED:
            op["security"] = [{"hmacSignature": []}]
        elif path in DEVICE:
            op["security"] = [{"deviceToken": []}]
        elif path in PUBLIC or (m == "GET" and tag in ("shops", "vehicles", "parts") and path.count("/") <= 2):
            op["security"] = [{}, {"bearerAuth": []}]
        if m in ("POST", "PUT", "PATCH"):
            op["requestBody"] = {"required": False, "content": {
                "application/json": {"schema": {"type": "object", "additionalProperties": True}},
                **({"multipart/form-data": {"schema": {"type": "object"}}} if "images" in path else {})}}
            op["parameters"] = op.get("parameters", []) + [{"name": "Idempotency-Key", "in": "header", "required": False,
                                                            "schema": {"type": "string", "maxLength": 80}}]
        paths.setdefault(path, {})[m.lower()] = op
spec = {
  "openapi": "3.0.3",
  "info": {"title": "Y-Motors API", "version": "1.0.0",
           "description": "API REST /api/v1 générée depuis la table de routes. Mêmes services, permissions et "
                          "contrôles d'appartenance que l'interface web. Enveloppe unique {success, code, message, "
                          "data, error, request_id}. Régénérer : python docs/api/gen_openapi.py (depuis app/)."},
  "servers": [{"url": "/api/v1"}],
  "security": [{"bearerAuth": []}],
  "paths": paths,
  "components": {
    "securitySchemes": {
      "bearerAuth": {"type": "http", "scheme": "bearer", "description": "Jeton « ymt_… » obtenu par POST /auth/login (stocké haché, révocable)."},
      "deviceToken": {"type": "http", "scheme": "bearer", "description": "Jeton d'appareil local (gestion hors ligne), affiché une seule fois."},
      "serviceToken": {"type": "http", "scheme": "bearer", "description": "YMOTORS_SERVICE_TOKEN (Workshop Cloud / GPUServeur, Prometheus)."},
      "hmacSignature": {"type": "apiKey", "in": "header", "name": "X-Signature",
                        "description": "HMAC-SHA256 ; rappels Y-GPU : signature de « timestamp.corps » (X-Timestamp, fenêtre 300 s)."}},
    "schemas": {"Envelope": {"type": "object", "properties": {
        "success": {"type": "boolean"}, "code": {"type": "string"}, "message": {"type": "string"},
        "data": {}, "error": {"type": "object", "nullable": True}, "request_id": {"type": "string"}}}},
    "responses": {"Envelope": {"description": "Succès", "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Envelope"}}}},
                  "Error": {"description": "Erreur métier, authentification, droits, conflit ou limite de débit",
                            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Envelope"}}}}}}}
def y(o, ind=0):
    sp = "  " * ind
    if isinstance(o, dict):
        if not o: return "{}"
        return "\n".join(f"{sp}{json.dumps(k) if not re.fullmatch(r'[A-Za-z_$][\w\-/.$]*', k) else k}:" +
                         (" " + y(v) if not isinstance(v, (dict, list)) or not v else "\n" + y(v, ind + 1)) for k, v in o.items())
    if isinstance(o, list):
        if not o: return "[]"
        out = []
        for v in o:
            if isinstance(v, (dict, list)) and v:
                body = y(v, ind + 1).lstrip()
                out.append(f"{sp}- {body}")
            else:
                out.append(f"{sp}- {y(v)}")
        return "\n".join(out)
    return json.dumps(o, ensure_ascii=False)
sys.stdout.write("# Généré automatiquement — ne pas modifier à la main.\n" + y(spec) + "\n")
