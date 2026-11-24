from __future__ import annotations

import ast
import base64
from contextlib import ExitStack, contextmanager
import hashlib
import hmac
import importlib
import io
import json
import os
from pathlib import Path
import secrets
import shutil
import sys
import time
from typing import Any, Callable, Iterator
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape
import zipfile

import httpx
import pytest

# ---------------------------------------------------------------------------
# 1. Auto-bootstrap sys.path & safe local defaults (zero manual env vars)
# ---------------------------------------------------------------------------
BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = Path(__file__).resolve().parents[3]
for _p in (str(REPO_ROOT), str(BACKEND_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

E2E_BASE_URL = os.environ.get("E2E_BASE_URL", "").strip().rstrip("/")
IS_LIVE_MODE = bool(E2E_BASE_URL)

if not IS_LIVE_MODE:
    os.environ.setdefault("LLM_PROVIDER", "local_fallback")
    os.environ.setdefault("DEMO_MODE", "true")
    os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
    os.environ.setdefault("DEMO_DEFAULT_PASSWORD", secrets.token_urlsafe(12))
    os.environ.setdefault("JWT_SECRET_KEY", secrets.token_urlsafe(32))

DEMO_ACCOUNTS: dict[str, str] = {
    "office_staff": "operator_190013",
    "office_manager": "head_190013",
    "maintenance_service": "eng_service",
    "regional_manager": "reg_director_nw",
    "admin": "sys_admin",
}

FORBIDDEN_OPAQUE_BOX_IMPORTS = {"app", "backend", "sqlalchemy", "ml", "data"}


# ---------------------------------------------------------------------------
# 2. AST Opaque-Box Guard (enforced before test execution)
# ---------------------------------------------------------------------------
def _assert_opaque_box_imports() -> None:
    e2e_dir = Path(__file__).resolve().parent
    violations: list[str] = []
    for test_file in sorted(e2e_dir.glob("test_tier*.py")):
        tree = ast.parse(test_file.read_text(encoding="utf-8"), filename=str(test_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top in FORBIDDEN_OPAQUE_BOX_IMPORTS:
                        violations.append(f"{test_file.name}:{node.lineno} imports '{alias.name}'")
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                if top in FORBIDDEN_OPAQUE_BOX_IMPORTS:
                    violations.append(f"{test_file.name}:{node.lineno} imports from '{node.module}'")
    if violations:
        raise pytest.UsageError(
            "Opaque-box AST guard violation in E2E tests (forbidden internal imports):\n"
            + "\n".join(violations)
        )


def pytest_sessionstart(session: pytest.Session) -> None:  # noqa: ARG001
    _assert_opaque_box_imports()


# ---------------------------------------------------------------------------
# 3. Rate-Limiter & Cache Isolation Helpers (in-process mode only)
# ---------------------------------------------------------------------------
def _reset_rate_limiter() -> None:
    if IS_LIVE_MODE:
        return
    try:
        rl_mod = importlib.import_module("app.rate_limit")
    except ModuleNotFoundError:
        return

    for fn_name in ("reset_rate_limiter", "clear_rate_limits", "reset_all", "reset"):
        fn = getattr(rl_mod, fn_name, None)
        if callable(fn):
            fn()

    for attr_name in dir(rl_mod):
        if attr_name.startswith("__"):
            continue
        obj = getattr(rl_mod, attr_name)
        if isinstance(obj, dict):
            obj.clear()
        else:
            for meth_name in ("reset", "clear"):
                meth = getattr(obj, meth_name, None)
                if callable(meth) and not isinstance(obj, type):
                    try:
                        meth()
                    except TypeError:
                        pass


def _clear_llm_caches() -> None:
    if IS_LIVE_MODE:
        return
    try:
        llm_mod = importlib.import_module("app.services.llm_assistant")
    except ModuleNotFoundError:
        return
    cache = getattr(llm_mod, "_gigachat_token_cache", None)
    if isinstance(cache, dict):
        cache["cache_key"] = None
        cache["access_token"] = None
        cache["expires_at"] = 0.0


@pytest.fixture(autouse=True)
def _isolate_rate_limits_and_caches() -> Iterator[None]:
    _reset_rate_limiter()
    _clear_llm_caches()
    yield
    _reset_rate_limiter()
    _clear_llm_caches()


# ---------------------------------------------------------------------------
# 4. Dual-Mode DB & Client Lifecycle (Template SQLite Copy vs Live HTTP)
# ---------------------------------------------------------------------------
@contextmanager
def _rebind_inprocess_app(
    db_path: Path,
    demo_mode: bool | None = None,
    env_overrides: dict[str, str] | None = None,
) -> Iterator[Any]:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    import app.config as cfg_mod
    import app.database as db_mod
    import app.main as main_mod
    import app.seed_loader as seed_mod

    saved_env: dict[str, str | None] = {}
    keys_to_manage: dict[str, str] = {}
    if demo_mode is not None:
        keys_to_manage["DEMO_MODE"] = "true" if demo_mode else "false"
    if env_overrides:
        keys_to_manage.update(env_overrides)

    for k, v in keys_to_manage.items():
        saved_env[k] = os.environ.get(k)
        os.environ[k] = v

    cfg_mod.get_settings.cache_clear()
    _clear_llm_caches()

    orig_db_engine = db_mod.engine
    orig_db_session = db_mod.SessionLocal
    orig_main_session = main_mod.SessionLocal
    orig_seed_engine = seed_mod.engine
    orig_overrides = dict(main_mod.app.dependency_overrides)

    temp_engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    temp_session_local = sessionmaker(
        bind=temp_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )

    def _override_get_db():
        db = temp_session_local()
        try:
            yield db
        finally:
            db.close()

    db_mod.engine = temp_engine
    db_mod.SessionLocal = temp_session_local
    main_mod.SessionLocal = temp_session_local
    seed_mod.engine = temp_engine
    main_mod.app.dependency_overrides[db_mod.get_db] = _override_get_db

    try:
        with TestClient(main_mod.app) as tc:
            yield tc
    finally:
        main_mod.app.dependency_overrides = orig_overrides
        db_mod.engine = orig_db_engine
        db_mod.SessionLocal = orig_db_session
        main_mod.SessionLocal = orig_main_session
        seed_mod.engine = orig_seed_engine
        temp_engine.dispose()

        for k, old_val in saved_env.items():
            if old_val is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = old_val
        cfg_mod.get_settings.cache_clear()
        _clear_llm_caches()


@pytest.fixture(scope="session")
def _template_db(tmp_path_factory: pytest.TempPathFactory) -> Path | None:
    if IS_LIVE_MODE:
        return None
    seed_dir = tmp_path_factory.mktemp("e2e_template_db")
    template_path = seed_dir / "template.db"
    with _rebind_inprocess_app(template_path) as tc:
        resp = tc.get("/api/v1/health")
        assert resp.status_code == 200, f"Seed template boot failed: {resp.text}"
    return template_path


@pytest.fixture(scope="module")
def client(
    _template_db: Path | None,
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[Any]:
    if IS_LIVE_MODE:
        with httpx.Client(base_url=E2E_BASE_URL, timeout=30.0) as live_client:
            yield live_client
        return

    assert _template_db is not None
    mod_dir = tmp_path_factory.mktemp("e2e_mod_db")
    db_copy = mod_dir / "module.db"
    shutil.copy2(_template_db, db_copy)
    with _rebind_inprocess_app(db_copy) as tc:
        yield tc


@pytest.fixture(scope="function")
def isolated_client(
    _template_db: Path | None,
    tmp_path: Path,
) -> Iterator[Any]:
    if IS_LIVE_MODE:
        with httpx.Client(base_url=E2E_BASE_URL, timeout=30.0) as live_client:
            yield live_client
        return

    assert _template_db is not None
    db_copy = tmp_path / "isolated.db"
    shutil.copy2(_template_db, db_copy)
    with _rebind_inprocess_app(db_copy) as tc:
        yield tc


@pytest.fixture(scope="function")
def make_client(
    _template_db: Path | None,
    tmp_path: Path,
) -> Iterator[Callable[..., Any]]:
    counter = 0
    with ExitStack() as stack:
        def _factory(
            demo_mode: bool | None = None,
            env_overrides: dict[str, str] | None = None,
        ) -> Any:
            nonlocal counter
            counter += 1
            if IS_LIVE_MODE:
                return stack.enter_context(
                    httpx.Client(base_url=E2E_BASE_URL, timeout=30.0)
                )
            assert _template_db is not None
            db_copy = tmp_path / f"custom_{counter}.db"
            shutil.copy2(_template_db, db_copy)
            _reset_rate_limiter()
            return stack.enter_context(
                _rebind_inprocess_app(db_copy, demo_mode=demo_mode, env_overrides=env_overrides)
            )

        yield _factory


# ---------------------------------------------------------------------------
# 5. Opaque-Box HTTP, Auth, XLSX, JWT, and LLM Mock Helper Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def demo_password() -> str:
    return os.environ.get("DEMO_DEFAULT_PASSWORD", "")


@pytest.fixture(scope="session")
def login_as(demo_password: str) -> Callable[[Any, str], dict[str, str]]:
    def _login(http_client: Any, role: str) -> dict[str, str]:
        username = DEMO_ACCOUNTS[role]
        resp = http_client.post(
            "/api/v1/auth/login",
            json={"username": username, "password": demo_password},
        )
        assert resp.status_code == 200, (
            f"Login failed for role={role} ({username}): {resp.status_code} {resp.text}"
        )
        token = resp.json()["access_token"]
        return {"Authorization": f"Bearer {token}"}

    return _login


@pytest.fixture(scope="session")
def login_with_profile(demo_password: str) -> Callable[[Any, str], tuple[dict[str, str], dict[str, Any]]]:
    def _login(http_client: Any, role: str) -> tuple[dict[str, str], dict[str, Any]]:
        username = DEMO_ACCOUNTS[role]
        resp = http_client.post(
            "/api/v1/auth/login",
            json={"username": username, "password": demo_password},
        )
        assert resp.status_code == 200, (
            f"Login failed for role={role} ({username}): {resp.status_code} {resp.text}"
        )
        payload = resp.json()
        return {"Authorization": f"Bearer {payload['access_token']}"}, payload

    return _login


@pytest.fixture(scope="session")
def get_office_by_postal() -> Callable[..., dict[str, Any]]:
    def _get(
        http_client: Any,
        postal_code: str,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        resp = http_client.get(
            "/api/v1/offices",
            params={"search": postal_code},
            headers=headers or {},
        )
        assert resp.status_code == 200, f"GET /offices failed: {resp.status_code} {resp.text}"
        items = resp.json()
        match = next((o for o in items if o["postal_code"] == postal_code), None)
        assert match is not None, f"Seeded office {postal_code} not found"
        detail = http_client.get(f"/api/v1/offices/{match['id']}", headers=headers or {})
        assert detail.status_code == 200, f"GET /offices/{match['id']} failed: {detail.text}"
        return detail.json()

    return _get


@pytest.fixture(scope="session")
def mint_jwt() -> Callable[..., str]:
    def _mint(
        payload: dict[str, Any],
        alg: str = "HS256",
        secret: str | None = None,
        tamper_signature: bool = False,
    ) -> str:
        def _b64(data: bytes) -> str:
            return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")

        header_b64 = _b64(json.dumps({"alg": alg, "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
        payload_b64 = _b64(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")

        if alg.lower() == "none":
            return f"{header_b64}.{payload_b64}."

        key = (secret if secret is not None else os.environ.get("JWT_SECRET_KEY", "")).encode("utf-8")
        sig = hmac.new(key, signing_input, hashlib.sha256).digest()
        sig_b64 = _b64(sig)
        if tamper_signature:
            flipped = "A" if sig_b64[0] != "A" else "B"
            sig_b64 = flipped + sig_b64[1:]
        return f"{header_b64}.{payload_b64}.{sig_b64}"

    return _mint


@pytest.fixture(scope="session")
def build_minimal_xlsx_bytes() -> Callable[[list[list[Any]]], bytes]:
    """Generate a valid minimal OOXML .xlsx workbook using Python stdlib only."""
    def _col_letter(idx: int) -> str:
        res = ""
        n = idx + 1
        while n > 0:
            n, rem = divmod(n - 1, 26)
            res = chr(65 + rem) + res
        return res

    def _build(rows: list[list[Any]], sheet_name: str = "Sheet1") -> bytes:
        row_xml_parts: list[str] = []
        for r_idx, row in enumerate(rows, start=1):
            cells_xml: list[str] = []
            for c_idx, val in enumerate(row):
                if val is None:
                    continue
                ref = f"{_col_letter(c_idx)}{r_idx}"
                if isinstance(val, bool):
                    cells_xml.append(f'<c r="{ref}" t="b"><v>{1 if val else 0}</v></c>')
                elif isinstance(val, (int, float)):
                    cells_xml.append(f'<c r="{ref}"><v>{val}</v></c>')
                else:
                    txt = xml_escape(str(val))
                    cells_xml.append(f'<c r="{ref}" t="inlineStr"><is><t>{txt}</t></is></c>')
            row_xml_parts.append(f'<row r="{r_idx}">{"".join(cells_xml)}</row>')

        sheet_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f'<sheetData>{"".join(row_xml_parts)}</sheetData>'
            "</worksheet>"
        )
        workbook_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f'<sheets><sheet name="{xml_escape(sheet_name)}" sheetId="1" r:id="rId1"/></sheets>'
            "</workbook>"
        )
        content_types = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            "</Types>"
        )
        root_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="xl/workbook.xml"/>'
            "</Relationships>"
        )
        wb_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            'Target="worksheets/sheet1.xml"/>'
            "</Relationships>"
        )

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", content_types)
            zf.writestr("_rels/.rels", root_rels)
            zf.writestr("xl/workbook.xml", workbook_xml)
            zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
            zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
        return buf.getvalue()

    return _build


@pytest.fixture(scope="session")
def parse_xlsx_bytes() -> Callable[[bytes], dict[str, Any]]:
    """Parse OOXML .xlsx sheet names and cell values using Python stdlib only."""
    def _parse(raw_bytes: bytes) -> dict[str, Any]:
        with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
            wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
            ns = {"main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
            sheet_names = [
                el.attrib.get("name", "")
                for el in wb_root.findall(".//main:sheet", ns)
            ]
            shared_strings: list[str] = []
            if "xl/sharedStrings.xml" in zf.namelist():
                ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for si in ss_root.findall(".//main:si", ns):
                    shared_strings.append("".join(t.text or "" for t in si.findall(".//main:t", ns)))

            ws_root = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
            rows: list[list[str]] = []
            for row_el in ws_root.findall(".//main:row", ns):
                row_vals: list[str] = []
                for c_el in row_el.findall("main:c", ns):
                    ctype = c_el.attrib.get("t", "")
                    if ctype == "inlineStr":
                        txt = "".join(t.text or "" for t in c_el.findall(".//main:t", ns))
                        row_vals.append(txt)
                    else:
                        v_el = c_el.find("main:v", ns)
                        val_txt = v_el.text if (v_el is not None and v_el.text is not None) else ""
                        if ctype == "s" and val_txt.isdigit():
                            row_vals.append(shared_strings[int(val_txt)])
                        else:
                            row_vals.append(val_txt)
                rows.append(row_vals)
        return {"sheet_names": sheet_names, "rows": rows}

    return _parse


@pytest.fixture(scope="function")
def mock_external_llm_post(monkeypatch: pytest.MonkeyPatch) -> Callable[[Callable[..., Any]], list[dict[str, Any]]]:
    """Intercept outbound httpx.Client.post calls (ignoring FastAPI TestClient subclass calls)."""
    captured_calls: list[dict[str, Any]] = []
    orig_post = httpx.Client.post

    def _install(handler: Callable[..., Any]) -> list[dict[str, Any]]:
        def _wrapped_post(self: httpx.Client, url: Any, *args: Any, **kwargs: Any) -> Any:
            if type(self) is httpx.Client:
                call_rec = {"url": str(url), "args": args, "kwargs": kwargs}
                captured_calls.append(call_rec)
                return handler(str(url), *args, **kwargs)
            return orig_post(self, url, *args, **kwargs)

        monkeypatch.setattr(httpx.Client, "post", _wrapped_post)
        return captured_calls

    return _install


@pytest.fixture(scope="function")
def advance_rate_limit_window(monkeypatch: pytest.MonkeyPatch) -> Callable[[float], None]:
    """Advance rate-limiter monotonic/wall clock in-process without sleeping 60s."""
    def _advance(seconds: float = 65.0) -> None:
        if IS_LIVE_MODE:
            time.sleep(seconds)
            return
        try:
            rl_mod = importlib.import_module("app.rate_limit")
        except ModuleNotFoundError:
            return

        # Shift any stored timestamp containers backwards by `seconds`
        for attr_name in dir(rl_mod):
            if attr_name.startswith("__"):
                continue
            obj = getattr(rl_mod, attr_name)
            buckets = getattr(obj, "_buckets", None) or getattr(obj, "buckets", None) or getattr(obj, "_hits", None)
            if isinstance(buckets, dict):
                for key, dq in list(buckets.items()):
                    if hasattr(dq, "__iter__"):
                        shifted = [float(ts) - seconds for ts in dq if isinstance(ts, (int, float))]
                        dq.clear()
                        dq.extend(shifted)
            elif isinstance(obj, dict):
                for key, dq in list(obj.items()):
                    if hasattr(dq, "clear") and hasattr(dq, "extend"):
                        shifted = [float(ts) - seconds for ts in dq if isinstance(ts, (int, float))]
                        dq.clear()
                        dq.extend(shifted)

    return _advance
