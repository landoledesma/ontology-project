from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol

import psycopg

from ecommerce_ontology_core.db import get_conn
from ecommerce_ontology_core.models import DEFAULT_STORE_ID, VALID_ROLES, normalize_cut
from ecommerce_ontology_core.settings import Settings, get_settings

_SAFE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")
_SAFE_GRAPH_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,60}$")
_AGTYPE_SUFFIX_RE = re.compile(r"::(vertex|edge|path|numeric|integer|float|boolean)\b")

_SYSTEM_NODE_PROPS: frozenset[str] = frozenset(
    {
        "node_id",
        "version_id",
        "label",
        "store_id",
        "cut_t",
        "valid_from",
        "valid_to",
        "known_at",
        "is_current",
        "content_hash",
        "allowed_roles",
        "extra_labels",
    }
)

_SYSTEM_EDGE_PROPS: frozenset[str] = frozenset(
    {
        "edge_id",
        "store_id",
        "cut_t",
        "valid_from",
        "valid_to",
        "known_at",
        "is_current",
        "content_hash",
        "edge_type",
        "predicate",
        "allowed_roles",
    }
)

# Functional edge types where a source node can have at most 1 current target at any point in time
_FUNCTIONAL_EDGE_TYPES: frozenset[str] = frozenset({"REVISION_ACTUAL"})


@dataclass
class GraphNode:
    node_id: str
    label: str
    properties: dict[str, Any] = field(default_factory=dict)
    allowed_roles: list[str] = field(default_factory=lambda: list(VALID_ROLES))
    extra_labels: list[str] = field(default_factory=list)


@dataclass
class GraphEdge:
    src_id: str
    dst_id: str
    edge_type: str
    predicate: str = ""
    properties: dict[str, Any] = field(default_factory=dict)
    allowed_roles: list[str] = field(default_factory=lambda: list(VALID_ROLES))


def age_graph_name_for_tenant(store_id: str = DEFAULT_STORE_ID) -> str:
    """Build the single physical Apache AGE graph name for an enterprise tenant/company."""
    slug = re.sub(r"[^a-z0-9]+", "_", store_id.strip().lower()).strip("_")
    name = f"tenant_{slug}"
    if not _SAFE_GRAPH_NAME_RE.match(name):
        raise ValueError(f"Invalid AGE tenant graph name derived from store_id {store_id!r}: {name!r}")
    return name


def age_graph_name_for_cut(cut_t: str = "", store_id: str = DEFAULT_STORE_ID) -> str:
    """Backwards-compatible alias resolving to the single SCD Type 2 tenant graph."""
    _ = cut_t
    return age_graph_name_for_tenant(store_id)


def _validate_ident(ident: str, kind: str = "identifier") -> str:
    if not _SAFE_IDENT_RE.match(ident):
        raise ValueError(f"Unsafe Cypher {kind}: {ident!r}")
    return ident


def _validate_graph_name(graph_name: str) -> str:
    if not _SAFE_GRAPH_NAME_RE.match(graph_name):
        raise ValueError(f"Unsafe AGE graph name: {graph_name!r}")
    return graph_name


def _normalize_prop_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, (list, tuple)):
        return [_normalize_prop_value(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _normalize_prop_value(v) for k, v in value.items()}
    return str(value)


def _compute_hash(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:24]


def _extract_known_at(props: dict[str, Any], default_ts: str) -> str:
    for key in ("known_at", "fechaConocimiento", "fechaExtraccion"):
        val = props.get(key)
        if val and isinstance(val, str):
            try:
                return normalize_cut(val)
            except Exception:
                pass
    return default_ts


def is_version_active(props: dict[str, Any], as_of: str | None) -> bool:
    """Evaluate SCD Type 2 visibility of a vertex or edge at timestamp as_of (or current state if as_of is None)."""
    if as_of is None:
        if "is_current" in props:
            return bool(props["is_current"])
        vt = props.get("valid_to")
        return vt is None or str(vt) == ""

    canonical_as_of = normalize_cut(as_of)
    vf = str(props.get("valid_from") or "")
    vt = props.get("valid_to")
    kn = str(props.get("known_at") or "")

    if vf and vf > canonical_as_of:
        return False
    if vt is not None and str(vt) != "" and str(vt) <= canonical_as_of:
        return False
    if kn and kn > canonical_as_of:
        return False
    return True


def cypher_literal(value: Any) -> str:
    """Serialize a Python value into a safe openCypher literal for Apache AGE."""
    val = _normalize_prop_value(value)
    if val is None:
        return "null"
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)):
        return repr(val)
    if isinstance(val, str):
        escaped = (
            val.replace("\\", "\\\\")
            .replace("'", "\\'")
            .replace("\r", "\\r")
            .replace("\n", "\\n")
            .replace("\t", "\\t")
        )
        return f"'{escaped}'"
    if isinstance(val, list):
        return "[" + ", ".join(cypher_literal(v) for v in val) + "]"
    if isinstance(val, dict):
        items = []
        for k, v in val.items():
            key = _validate_ident(str(k), "property key")
            items.append(f"{key}: {cypher_literal(v)}")
        return "{" + ", ".join(items) + "}"
    return cypher_literal(str(val))


def parse_agtype(raw: Any) -> Any:
    """Parse PostgreSQL Apache AGE agtype text payloads into clean Python structures."""
    if raw is None:
        return None
    if not isinstance(raw, str):
        return raw
    txt = raw.strip()
    if not txt:
        return None
    if txt.endswith("::vertex"):
        return json.loads(txt[: -len("::vertex")])
    if txt.endswith("::edge"):
        return json.loads(txt[: -len("::edge")])
    if txt.endswith("::path"):
        inner = _AGTYPE_SUFFIX_RE.sub("", txt[: -len("::path")])
        return json.loads(inner)
    if txt.endswith("::numeric"):
        num_txt = txt[: -len("::numeric")]
        return float(num_txt) if "." in num_txt else int(num_txt)
    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        cleaned = _AGTYPE_SUFFIX_RE.sub("", txt)
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            return txt


class GraphStorePort(Protocol):
    def ensure_session(self, conn: psycopg.Connection) -> None: ...

    def graph_exists(self, conn: psycopg.Connection, graph_name: str) -> bool: ...

    def apply_batch_scd2_in_tx(
        self,
        conn: psycopg.Connection,
        store_id: str,
        batch_as_of: str,
        nodes: list[GraphNode],
        edges: list[GraphEdge],
        *,
        graph_name: str | None = None,
        full_snapshot: bool = True,
    ) -> dict[str, Any]: ...

    def run_cypher(
        self,
        conn: psycopg.Connection,
        graph_name: str,
        cypher_query: str,
        return_cols: list[str],
    ) -> list[dict[str, Any]]: ...

    def search_nodes(
        self,
        *,
        role: str,
        query: str = "",
        label: str | None = None,
        limit: int = 20,
        as_of: str | None = None,
        cut_t: str | None = None,
        store_id: str = DEFAULT_STORE_ID,
    ) -> list[dict[str, Any]]: ...

    def traverse(
        self,
        *,
        role: str,
        node_id: str,
        edge_types: list[str] | None = None,
        max_hops: int = 2,
        limit: int = 50,
        as_of: str | None = None,
        cut_t: str | None = None,
        store_id: str = DEFAULT_STORE_ID,
    ) -> dict[str, Any]: ...

    def get_subgraph(
        self,
        *,
        role: str | None = None,
        as_of: str | None = None,
        cut_t: str | None = None,
        store_id: str = DEFAULT_STORE_ID,
        include_closed_at: str | None = None,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]: ...


class PostgresAgeGraphStore:
    """Enterprise single-graph-per-tenant property store backed by PostgreSQL 16 + Apache AGE (SCD Type 2)."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def ensure_session(self, conn: psycopg.Connection) -> None:
        with conn.cursor() as cur:
            cur.execute("LOAD 'age'")
            cur.execute('SET search_path = ag_catalog, "$user", public')

    def graph_exists(self, conn: psycopg.Connection, graph_name: str) -> bool:
        gname = _validate_graph_name(graph_name)
        self.ensure_session(conn)
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM ag_catalog.ag_graph WHERE name = %s", (gname,))
            return cur.fetchone() is not None

    def list_graphs(self, conn: psycopg.Connection) -> list[str]:
        self.ensure_session(conn)
        with conn.cursor() as cur:
            cur.execute("SELECT name FROM ag_catalog.ag_graph ORDER BY name")
            return [str(r["name"]) for r in cur.fetchall()]

    def drop_graph_if_exists(self, conn: psycopg.Connection, graph_name: str) -> None:
        gname = _validate_graph_name(graph_name)
        self.ensure_session(conn)
        if self.graph_exists(conn, gname):
            with conn.cursor() as cur:
                cur.execute("SELECT ag_catalog.drop_graph(%s, true)", (gname,))

    def drop_legacy_cut_graphs(self, conn: psycopg.Connection, prefix: str = "brumaveta_corte_") -> list[str]:
        """Remove legacy per-cut PoC graphs (brumaveta_corte_*) so only the single tenant graph remains."""
        dropped: list[str] = []
        for gname in self.list_graphs(conn):
            if gname.startswith(prefix):
                self.drop_graph_if_exists(conn, gname)
                dropped.append(gname)
        return dropped

    def create_graph(self, conn: psycopg.Connection, graph_name: str) -> None:
        gname = _validate_graph_name(graph_name)
        self.ensure_session(conn)
        with conn.cursor() as cur:
            cur.execute("SELECT ag_catalog.create_graph(%s)", (gname,))

    def ensure_graph(self, conn: psycopg.Connection, graph_name: str) -> None:
        gname = _validate_graph_name(graph_name)
        if not self.graph_exists(conn, gname):
            self.create_graph(conn, gname)

    def run_cypher(
        self,
        conn: psycopg.Connection,
        graph_name: str,
        cypher_query: str,
        return_cols: list[str],
    ) -> list[dict[str, Any]]:
        gname = _validate_graph_name(graph_name)
        if not return_cols:
            raise ValueError("return_cols must contain at least one column")
        col_defs = ", ".join(f"{_validate_ident(c, 'return column')} agtype" for c in return_cols)
        if "$$" in cypher_query:
            raise ValueError("Cypher query cannot contain dollar-quote delimiter '$$'")
        self.ensure_session(conn)
        sql = f"SELECT * FROM ag_catalog.cypher('{gname}', $$ {cypher_query} $$) AS ({col_defs})"
        with conn.cursor() as cur:
            cur.execute(sql)
            raw_rows = cur.fetchall()
        parsed_rows: list[dict[str, Any]] = []
        for row in raw_rows:
            parsed_rows.append({col: parse_agtype(row[col]) for col in return_cols})
        return parsed_rows

    def _rewind_at_or_after_in_tx(
        self,
        conn: psycopg.Connection,
        gname: str,
        batch_as_of: str,
    ) -> None:
        """Idempotently rewind versions with valid_from >= batch_as_of inside the open transaction (without DROP GRAPH)."""
        lit_ts = cypher_literal(batch_as_of)
        # 1. Delete edges created at or after batch_as_of
        self.run_cypher(
            conn,
            gname,
            f"MATCH ()-[r]->() WHERE r.valid_from >= {lit_ts} DELETE r RETURN 1",
            ["ok"],
        )
        # 2. Detach-delete vertices created at or after batch_as_of
        self.run_cypher(
            conn,
            gname,
            f"MATCH (n) WHERE n.valid_from >= {lit_ts} DETACH DELETE n RETURN 1",
            ["ok"],
        )
        # 3. Reopen vertices closed at or after batch_as_of
        self.run_cypher(
            conn,
            gname,
            f"MATCH (n) WHERE n.valid_to >= {lit_ts} REMOVE n.valid_to SET n.is_current = true RETURN 1",
            ["ok"],
        )
        # 4. Reopen edges closed at or after batch_as_of
        self.run_cypher(
            conn,
            gname,
            f"MATCH ()-[r]->() WHERE r.valid_to >= {lit_ts} REMOVE r.valid_to SET r.is_current = true RETURN 1",
            ["ok"],
        )

    def apply_batch_scd2_in_tx(
        self,
        conn: psycopg.Connection,
        store_id: str,
        batch_as_of: str,
        nodes: list[GraphNode],
        edges: list[GraphEdge],
        *,
        graph_name: str | None = None,
        full_snapshot: bool = True,
    ) -> dict[str, Any]:
        """Apply a transactional SCD Type 2 batch onto the single tenant graph (zero destructive DROP GRAPH).

        - Stable entities with identical content_hash are kept untouched (0 duplication).
        - Mutated entities close their prior version (valid_to=batch_as_of, is_current=false) and open a new version.
        - Retired entities (in full_snapshot mode) or displaced functional targets (in incremental mode) are closed.
        - Replaying a batch_as_of <= existing history rewinds >= batch_as_of atomically inside the same TX.
        """
        canonical_as_of = normalize_cut(batch_as_of)
        gname = _validate_graph_name(graph_name or age_graph_name_for_tenant(store_id))
        self.ensure_graph(conn, gname)

        # Check if graph already has versions at or after canonical_as_of (idempotent replay)
        existing_vf_rows = self.run_cypher(
            conn,
            gname,
            f"MATCH (n) WHERE n.valid_from >= {cypher_literal(canonical_as_of)} RETURN count(n)",
            ["cnt"],
        )
        if existing_vf_rows and int(existing_vf_rows[0].get("cnt") or 0) > 0:
            self._rewind_at_or_after_in_tx(conn, gname, canonical_as_of)

        # Load current active vertices (is_current == true)
        v_rows = self.run_cypher(
            conn,
            gname,
            "MATCH (n) WHERE n.is_current = true RETURN n",
            ["n"],
        )
        current_nodes: dict[str, dict[str, Any]] = {}
        for vr in v_rows:
            v = vr.get("n")
            if not isinstance(v, dict):
                continue
            props = dict(v.get("properties") or {})
            nid = str(props.get("node_id") or "")
            if not nid:
                continue
            current_nodes[nid] = {
                "node_id": nid,
                "version_id": str(props.get("version_id") or nid),
                "label": str(v.get("label") or props.get("label") or "Entidad"),
                "content_hash": str(props.get("content_hash") or ""),
                "properties": props,
            }

        # Load current active edges (is_current == true)
        e_rows = self.run_cypher(
            conn,
            gname,
            "MATCH (a)-[r]->(b) WHERE r.is_current = true RETURN a.version_id, a.node_id, b.version_id, b.node_id, r",
            ["src_vid", "src_nid", "dst_vid", "dst_nid", "r"],
        )
        # Map (src_vid, dst_vid, etype) -> edge metadata
        current_edges: dict[tuple[str, str, str], dict[str, Any]] = {}
        for er in e_rows:
            r_obj = er.get("r")
            if not isinstance(r_obj, dict):
                continue
            eprops = dict(r_obj.get("properties") or {})
            etype = str(r_obj.get("label") or eprops.get("edge_type") or "")
            src_vid = str(er.get("src_vid") or "")
            dst_vid = str(er.get("dst_vid") or "")
            src_nid = str(er.get("src_nid") or "")
            dst_nid = str(er.get("dst_nid") or "")
            eid = str(eprops.get("edge_id") or "")
            current_edges[(src_vid, dst_vid, etype)] = {
                "edge_id": eid,
                "src_vid": src_vid,
                "src_nid": src_nid,
                "dst_vid": dst_vid,
                "dst_nid": dst_nid,
                "edge_type": etype,
                "content_hash": str(eprops.get("content_hash") or ""),
            }

        # Deduplicate incoming nodes by node_id (last wins if duplicates exist in caller list)
        incoming_nodes: dict[str, GraphNode] = {n.node_id: n for n in nodes}

        nodes_to_close_vids: set[str] = set()
        nodes_to_create: dict[str, list[dict[str, Any]]] = {}
        active_vid_by_node_id: dict[str, str] = {nid: info["version_id"] for nid, info in current_nodes.items()}

        nodes_unchanged = 0
        nodes_inserted = 0
        nodes_versioned = 0
        nodes_closed = 0

        for nid, node in incoming_nodes.items():
            lbl = _validate_ident(node.label, "node label")
            biz_props = {
                str(k): _normalize_prop_value(v)
                for k, v in node.properties.items()
                if v is not None and str(k) not in _SYSTEM_NODE_PROPS
            }
            roles = sorted(set(node.allowed_roles or VALID_ROLES))
            extras = sorted(set(node.extra_labels or []))
            hash_basis = {
                "label": lbl,
                "extra_labels": extras,
                "allowed_roles": roles,
                "properties": {k: v for k, v in biz_props.items() if k != "fechaCorte"},
            }
            new_hash = _compute_hash(hash_basis)
            curr = current_nodes.get(nid)

            if curr is not None and curr["content_hash"] == new_hash and curr["label"] == lbl:
                nodes_unchanged += 1
                active_vid_by_node_id[nid] = curr["version_id"]
                continue

            if curr is not None:
                nodes_to_close_vids.add(curr["version_id"])
                nodes_versioned += 1
            else:
                nodes_inserted += 1

            new_vid = f"{nid}@{canonical_as_of}"
            known_at = _extract_known_at(biz_props, canonical_as_of)
            props = dict(biz_props)
            props["node_id"] = nid
            props["version_id"] = new_vid
            props["label"] = lbl
            props["store_id"] = store_id
            props["valid_from"] = canonical_as_of
            props["known_at"] = known_at
            props["is_current"] = True
            props["content_hash"] = new_hash
            props["allowed_roles"] = roles
            if extras:
                props["extra_labels"] = extras
            nodes_to_create.setdefault(lbl, []).append(props)
            active_vid_by_node_id[nid] = new_vid

        if full_snapshot:
            for nid, curr in current_nodes.items():
                if nid not in incoming_nodes:
                    nodes_to_close_vids.add(curr["version_id"])
                    active_vid_by_node_id.pop(nid, None)
                    nodes_closed += 1
        else:
            # In incremental delta mode, displace previous targets of functional edges (e.g. REVISION_ACTUAL)
            incoming_func: dict[tuple[str, str], set[str]] = {}
            for edge in edges:
                if edge.edge_type in _FUNCTIONAL_EDGE_TYPES:
                    incoming_func.setdefault((edge.src_id, edge.edge_type), set()).add(edge.dst_id)
            for (src_nid, etype), new_dsts in incoming_func.items():
                for e_info in current_edges.values():
                    if (
                        e_info["src_nid"] == src_nid
                        and e_info["edge_type"] == etype
                        and e_info["dst_nid"] not in new_dsts
                    ):
                        old_dst_nid = e_info["dst_nid"]
                        if old_dst_nid in current_nodes:
                            nodes_to_close_vids.add(current_nodes[old_dst_nid]["version_id"])
                            active_vid_by_node_id.pop(old_dst_nid, None)
                            nodes_closed += 1

        # 1. Close superseded/retired vertices and any current edges touching them
        if nodes_to_close_vids:
            vid_list = sorted(nodes_to_close_vids)
            lit_ts = cypher_literal(canonical_as_of)
            for idx in range(0, len(vid_list), 50):
                chunk = vid_list[idx : idx + 50]
                lit_chunk = cypher_literal(chunk)
                self.run_cypher(
                    conn,
                    gname,
                    (
                        f"MATCH (n) WHERE n.version_id IN {lit_chunk} AND n.is_current = true "
                        f"SET n.valid_to = {lit_ts}, n.is_current = false RETURN 1"
                    ),
                    ["ok"],
                )
                self.run_cypher(
                    conn,
                    gname,
                    (
                        f"MATCH (a)-[r]->(b) WHERE (a.version_id IN {lit_chunk} OR b.version_id IN {lit_chunk}) "
                        f"AND r.is_current = true "
                        f"SET r.valid_to = {lit_ts}, r.is_current = false RETURN 1"
                    ),
                    ["ok"],
                )

        # 2. Insert new/versioned vertices in batches by label
        batch_size = 40
        for lbl, items in nodes_to_create.items():
            for idx in range(0, len(items), batch_size):
                chunk = items[idx : idx + batch_size]
                clauses = ", ".join(f"(:{lbl} {cypher_literal(props)})" for props in chunk)
                self.run_cypher(conn, gname, f"CREATE {clauses} RETURN 1", ["ok"])

        # 3. Synchronize edges (SCD Type 2)
        desired_edges: dict[tuple[str, str, str], dict[str, Any]] = {}
        for edge in edges:
            etype = _validate_ident(edge.edge_type, "edge type")
            src_vid = active_vid_by_node_id.get(edge.src_id)
            dst_vid = active_vid_by_node_id.get(edge.dst_id)
            if not src_vid or not dst_vid:
                continue
            ebiz_props = {
                str(k): _normalize_prop_value(v)
                for k, v in edge.properties.items()
                if v is not None and str(k) not in _SYSTEM_EDGE_PROPS
            }
            eroles = sorted(set(edge.allowed_roles or VALID_ROLES))
            pred = edge.predicate or etype
            ehash = _compute_hash(
                {
                    "edge_type": etype,
                    "predicate": pred,
                    "allowed_roles": eroles,
                    "properties": ebiz_props,
                }
            )
            desired_edges[(src_vid, dst_vid, etype)] = {
                "src_vid": src_vid,
                "dst_vid": dst_vid,
                "edge_type": etype,
                "predicate": pred,
                "allowed_roles": eroles,
                "biz_props": ebiz_props,
                "content_hash": ehash,
                "known_at": _extract_known_at(ebiz_props, canonical_as_of),
            }

        edges_to_close_eids: set[str] = set()
        edges_to_create: list[dict[str, Any]] = []
        edges_unchanged = 0
        edges_closed = 0

        # Track edges already closed because an endpoint vertex closed
        already_closed_by_node: set[tuple[str, str, str]] = {
            k
            for k in current_edges
            if k[0] in nodes_to_close_vids or k[1] in nodes_to_close_vids
        }
        edges_closed += len(already_closed_by_node)

        for key, e_spec in desired_edges.items():
            curr_e = current_edges.get(key)
            if (
                curr_e is not None
                and key not in already_closed_by_node
                and curr_e["content_hash"] == e_spec["content_hash"]
            ):
                edges_unchanged += 1
                continue
            if curr_e is not None and key not in already_closed_by_node:
                if curr_e["edge_id"]:
                    edges_to_close_eids.add(curr_e["edge_id"])
                    edges_closed += 1
            edges_to_create.append(e_spec)

        if full_snapshot:
            for key, curr_e in current_edges.items():
                if key in already_closed_by_node or key in desired_edges:
                    continue
                if curr_e["edge_id"]:
                    edges_to_close_eids.add(curr_e["edge_id"])
                    edges_closed += 1

        if edges_to_close_eids:
            eid_list = sorted(edges_to_close_eids)
            lit_ts = cypher_literal(canonical_as_of)
            for idx in range(0, len(eid_list), 50):
                chunk = eid_list[idx : idx + 50]
                self.run_cypher(
                    conn,
                    gname,
                    (
                        f"MATCH ()-[r]->() WHERE r.edge_id IN {cypher_literal(chunk)} AND r.is_current = true "
                        f"SET r.valid_to = {lit_ts}, r.is_current = false RETURN 1"
                    ),
                    ["ok"],
                )

        # In incremental mode, re-attach edges from/to versioned nodes that weren't explicitly re-sent by caller
        if not full_snapshot and nodes_to_close_vids:
            reattach_keys: set[tuple[str, str, str]] = set(desired_edges.keys())
            for old_key, old_e in current_edges.items():
                if old_key not in already_closed_by_node:
                    continue
                new_src_vid = active_vid_by_node_id.get(old_e["src_nid"])
                new_dst_vid = active_vid_by_node_id.get(old_e["dst_nid"])
                if not new_src_vid or not new_dst_vid:
                    continue
                if old_e["edge_type"] in _FUNCTIONAL_EDGE_TYPES and any(
                    d["src_vid"] == new_src_vid and d["edge_type"] == old_e["edge_type"]
                    for d in desired_edges.values()
                ):
                    continue
                new_key = (new_src_vid, new_dst_vid, old_e["edge_type"])
                if new_key in reattach_keys:
                    continue
                reattach_keys.add(new_key)
                # Preserve original edge metadata onto the new vertex version
                # Fetch full properties from e_rows match
                for er in e_rows:
                    r_obj = er.get("r")
                    if not isinstance(r_obj, dict):
                        continue
                    rp = dict(r_obj.get("properties") or {})
                    if str(rp.get("edge_id") or "") == old_e["edge_id"]:
                        ebiz = {k: v for k, v in rp.items() if k not in _SYSTEM_EDGE_PROPS}
                        edges_to_create.append(
                            {
                                "src_vid": new_src_vid,
                                "dst_vid": new_dst_vid,
                                "edge_type": old_e["edge_type"],
                                "predicate": str(rp.get("predicate") or old_e["edge_type"]),
                                "allowed_roles": list(rp.get("allowed_roles") or VALID_ROLES),
                                "biz_props": ebiz,
                                "content_hash": old_e["content_hash"],
                                "known_at": canonical_as_of,
                            }
                        )
                        break

        for idx, e_spec in enumerate(edges_to_create):
            etype = e_spec["edge_type"]
            eprops = dict(e_spec["biz_props"])
            eprops["edge_id"] = f"{e_spec['src_vid']}|{etype}|{e_spec['dst_vid']}@{canonical_as_of}#{idx}"
            eprops["store_id"] = store_id
            eprops["valid_from"] = canonical_as_of
            eprops["known_at"] = e_spec["known_at"]
            eprops["is_current"] = True
            eprops["content_hash"] = e_spec["content_hash"]
            eprops["edge_type"] = etype
            eprops["predicate"] = e_spec["predicate"]
            eprops["allowed_roles"] = e_spec["allowed_roles"]
            cypher = (
                f"MATCH (a {{version_id: {cypher_literal(e_spec['src_vid'])}}}), "
                f"(b {{version_id: {cypher_literal(e_spec['dst_vid'])}}}) "
                f"CREATE (a)-[:{etype} {cypher_literal(eprops)}]->(b) "
                f"RETURN 1"
            )
            self.run_cypher(conn, gname, cypher, ["ok"])

        return {
            "graph_name": gname,
            "store_id": store_id,
            "batch_as_of": canonical_as_of,
            "nodes_inserted": nodes_inserted,
            "nodes_versioned": nodes_versioned,
            "nodes_closed": nodes_closed,
            "nodes_unchanged": nodes_unchanged,
            "edges_inserted": len(edges_to_create),
            "edges_closed": edges_closed,
            "edges_unchanged": edges_unchanged,
            "active_node_count": len(active_vid_by_node_id),
            "active_edge_count": edges_unchanged + len(edges_to_create),
        }

    def replace_cut_graph_in_tx(
        self,
        conn: psycopg.Connection,
        cut_t: str,
        nodes: list[GraphNode],
        edges: list[GraphEdge],
        graph_name: str | None = None,
        store_id: str = DEFAULT_STORE_ID,
    ) -> dict[str, Any]:
        """Helper for isolated scratch/negative test graphs; production ingestion uses apply_batch_scd2_in_tx."""
        canonical_cut = normalize_cut(cut_t)
        gname = _validate_graph_name(graph_name or age_graph_name_for_tenant(store_id))
        self.drop_graph_if_exists(conn, gname)
        return self.apply_batch_scd2_in_tx(
            conn,
            store_id=store_id,
            batch_as_of=canonical_cut,
            nodes=nodes,
            edges=edges,
            graph_name=gname,
            full_snapshot=True,
        )

    def _vertex_to_dict(self, vertex_obj: dict[str, Any]) -> dict[str, Any]:
        props = dict(vertex_obj.get("properties") or {})
        label = str(vertex_obj.get("label") or props.get("label") or "Entidad")
        node_id = str(props.get("node_id") or "")
        version_id = str(props.get("version_id") or node_id)
        allowed_roles = list(props.get("allowed_roles") or [])
        extra_labels = list(props.get("extra_labels") or [])
        store_id = str(props.get("store_id") or DEFAULT_STORE_ID)
        valid_from = str(props.get("valid_from") or "")
        valid_to = props.get("valid_to")
        known_at = str(props.get("known_at") or "")
        is_current = bool(props.get("is_current", True))
        biz_props = {k: v for k, v in props.items() if k not in _SYSTEM_NODE_PROPS}
        return {
            "node_id": node_id,
            "version_id": version_id,
            "label": label,
            "extra_labels": extra_labels,
            "store_id": store_id,
            "valid_from": valid_from,
            "valid_to": str(valid_to) if valid_to is not None else None,
            "known_at": known_at,
            "is_current": is_current,
            "allowed_roles": allowed_roles,
            "properties": biz_props,
        }

    def _resolve_as_of(self, as_of: str | None, cut_t: str | None) -> str | None:
        raw = as_of if as_of is not None else cut_t
        if raw is None or not str(raw).strip() or str(raw).strip().lower() in ("latest", "current", "now", "hoy"):
            return None
        return normalize_cut(str(raw))

    def search_nodes(
        self,
        *,
        role: str,
        query: str = "",
        label: str | None = None,
        limit: int = 20,
        as_of: str | None = None,
        cut_t: str | None = None,
        store_id: str = DEFAULT_STORE_ID,
    ) -> list[dict[str, Any]]:
        effective_as_of = self._resolve_as_of(as_of, cut_t)
        gname = age_graph_name_for_tenant(store_id)
        capped_limit = max(1, min(int(limit), 50))
        label_clause = f":{_validate_ident(label, 'node label')}" if label else ""

        with get_conn(self.settings) as conn:
            if not self.graph_exists(conn, gname):
                return []
            if effective_as_of is None:
                cypher = f"MATCH (n{label_clause}) WHERE n.is_current = true RETURN n"
            else:
                cypher = f"MATCH (n{label_clause}) RETURN n"
            rows = self.run_cypher(conn, gname, cypher, ["n"])

        q_tokens = [tok for tok in query.strip().lower().split() if len(tok) >= 2]
        exact_matches: list[tuple[str, dict[str, Any]]] = []
        partial_matches: list[tuple[int, str, dict[str, Any]]] = []
        for r in rows:
            v = r.get("n")
            if not isinstance(v, dict):
                continue
            raw_props = dict(v.get("properties") or {})
            if raw_props.get("store_id") and raw_props.get("store_id") != store_id:
                continue
            if not is_version_active(raw_props, effective_as_of):
                continue
            nd = self._vertex_to_dict(v)
            if role not in nd["allowed_roles"]:
                continue
            props = nd["properties"]
            recency_key = str(
                props.get("fechaConocimiento")
                or nd.get("known_at")
                or nd.get("valid_from")
                or props.get("llegadaPrevista")
                or ""
            )
            if not q_tokens:
                exact_matches.append((recency_key, nd))
                continue
            haystack = (
                nd["node_id"].lower()
                + " "
                + nd["label"].lower()
                + " "
                + json.dumps(props, ensure_ascii=False).lower()
            )
            hit_count = sum(1 for tok in q_tokens if tok in haystack)
            if hit_count == len(q_tokens):
                exact_matches.append((recency_key, nd))
            elif hit_count > 0:
                partial_matches.append((hit_count, recency_key, nd))

        if exact_matches:
            exact_matches.sort(key=lambda item: (item[0] != "", item[0]), reverse=True)
            return [item[1] for item in exact_matches[:capped_limit]]

        partial_matches.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [item[2] for item in partial_matches[:capped_limit]]

    def traverse(
        self,
        *,
        role: str,
        node_id: str,
        edge_types: list[str] | None = None,
        max_hops: int = 2,
        limit: int = 50,
        as_of: str | None = None,
        cut_t: str | None = None,
        store_id: str = DEFAULT_STORE_ID,
    ) -> dict[str, Any]:
        if not isinstance(max_hops, int) or max_hops < 1 or max_hops > 3:
            raise ValueError(f"max_hops debe estar entre 1 y 3 (recibido: {max_hops!r}).")
        effective_as_of = self._resolve_as_of(as_of, cut_t)
        gname = age_graph_name_for_tenant(store_id)
        capped_limit = max(1, min(int(limit), 100))

        allowed_edge_types: set[str] | None = None
        if edge_types:
            allowed_edge_types = {_validate_ident(e.strip(), "edge type") for e in edge_types if e and e.strip()}

        empty_resp = {
            "as_of": effective_as_of,
            "cut_t": effective_as_of,
            "graph_name": gname,
            "root_node_id": node_id,
            "max_hops": max_hops,
            "nodes": [],
            "edges": [],
            "evidence_ids": [],
        }

        with get_conn(self.settings) as conn:
            if not self.graph_exists(conn, gname):
                return empty_resp

            root_rows = self.run_cypher(
                conn,
                gname,
                f"MATCH (n {{node_id: {cypher_literal(node_id)}}}) RETURN n",
                ["n"],
            )
            active_roots = [
                self._vertex_to_dict(r["n"])
                for r in root_rows
                if isinstance(r.get("n"), dict)
                and is_version_active(dict(r["n"].get("properties") or {}), effective_as_of)
            ]
            if not active_roots:
                return empty_resp

            # Pick latest valid_from if somehow multiple
            active_roots.sort(key=lambda x: x.get("valid_from", ""), reverse=True)
            root_node = active_roots[0]
            if role not in root_node["allowed_roles"]:
                return {**empty_resp, "filtered_by_rbac": True}

            _HUB_LABELS = {"Variante", "Producto", "GrupoStock", "Ruta"}
            visited_by_vid: dict[str, dict[str, Any]] = {root_node["version_id"]: root_node}
            collected_edges: dict[tuple[str, str, str], dict[str, Any]] = {}
            frontier: set[str] = {root_node["version_id"]}

            for hop_idx in range(max_hops):
                if not frontier or len(visited_by_vid) >= capped_limit:
                    break
                if hop_idx > 0 and not allowed_edge_types:
                    expandable = [
                        vid
                        for vid in sorted(frontier)
                        if vid == root_node["version_id"] or visited_by_vid[vid]["label"] not in _HUB_LABELS
                    ]
                else:
                    expandable = sorted(frontier)
                if not expandable:
                    break

                rel_clause = ":" + "|".join(sorted(allowed_edge_types)) if allowed_edge_types else ""
                out_rows = self.run_cypher(
                    conn,
                    gname,
                    (
                        f"MATCH (a)-[r{rel_clause}]->(b) "
                        f"WHERE a.version_id IN {cypher_literal(expandable)} "
                        f"RETURN a, r, b"
                    ),
                    ["a", "r", "b"],
                )
                in_rows = self.run_cypher(
                    conn,
                    gname,
                    (
                        f"MATCH (a)-[r{rel_clause}]->(b) "
                        f"WHERE b.version_id IN {cypher_literal(expandable)} "
                        f"RETURN a, r, b"
                    ),
                    ["a", "r", "b"],
                )

                next_frontier: set[str] = set()
                for row in out_rows + in_rows:
                    va, re_obj, vb = row.get("a"), row.get("r"), row.get("b")
                    if not (isinstance(va, dict) and isinstance(re_obj, dict) and isinstance(vb, dict)):
                        continue
                    aprops = dict(va.get("properties") or {})
                    bprops = dict(vb.get("properties") or {})
                    eprops = dict(re_obj.get("properties") or {})
                    if not (
                        is_version_active(aprops, effective_as_of)
                        and is_version_active(bprops, effective_as_of)
                        and is_version_active(eprops, effective_as_of)
                    ):
                        continue
                    na = self._vertex_to_dict(va)
                    nb = self._vertex_to_dict(vb)
                    e_roles = list(eprops.get("allowed_roles") or [])
                    if role not in na["allowed_roles"] or role not in nb["allowed_roles"] or role not in e_roles:
                        continue
                    etype = str(re_obj.get("label") or eprops.get("edge_type") or "")
                    if allowed_edge_types and etype not in allowed_edge_types:
                        continue
                    for nd in (na, nb):
                        vid = nd["version_id"]
                        if vid not in visited_by_vid:
                            if len(visited_by_vid) < capped_limit:
                                visited_by_vid[vid] = nd
                                next_frontier.add(vid)
                    if na["version_id"] in visited_by_vid and nb["version_id"] in visited_by_vid:
                        ekey = (na["node_id"], nb["node_id"], etype)
                        if ekey not in collected_edges:
                            collected_edges[ekey] = {
                                "src_id": na["node_id"],
                                "dst_id": nb["node_id"],
                                "edge_type": etype,
                                "predicate": str(eprops.get("predicate") or etype),
                                "valid_from": str(eprops.get("valid_from") or ""),
                                "valid_to": str(eprops["valid_to"]) if eprops.get("valid_to") is not None else None,
                                "is_current": bool(eprops.get("is_current", True)),
                                "properties": {k: v for k, v in eprops.items() if k not in _SYSTEM_EDGE_PROPS},
                            }
                frontier = next_frontier

        nodes_out = sorted(visited_by_vid.values(), key=lambda x: (x["node_id"] != node_id, x["label"], x["node_id"]))
        edges_out = sorted(collected_edges.values(), key=lambda x: (x["src_id"], x["edge_type"], x["dst_id"]))
        evidence_ids = sorted(
            {
                n["node_id"]
                for n in nodes_out
                if n["label"] in ("Evidencia", "CorreoOperativo") or "Evidencia" in n.get("extra_labels", [])
            }
        )
        return {
            "as_of": effective_as_of,
            "cut_t": effective_as_of,
            "graph_name": gname,
            "root_node_id": node_id,
            "max_hops": max_hops,
            "nodes": nodes_out,
            "edges": edges_out,
            "evidence_ids": evidence_ids,
        }

    def get_subgraph(
        self,
        *,
        role: str | None = None,
        as_of: str | None = None,
        cut_t: str | None = None,
        store_id: str = DEFAULT_STORE_ID,
        include_closed_at: str | None = None,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Load active nodes and edges from the single tenant Apache AGE graph (at as_of or current state).

        If include_closed_at is provided (e.g. latest batch timestamp for Delta visual diff), also returns
        the SCD Type 2 versions closed exactly at include_closed_at so UIs can show closed vs opened versions.
        """
        effective_as_of = self._resolve_as_of(as_of, cut_t)
        closed_at_norm = normalize_cut(include_closed_at) if include_closed_at else None
        gname = age_graph_name_for_tenant(store_id)

        with get_conn(self.settings) as conn:
            if not self.graph_exists(conn, gname):
                return [], []
            v_rows = self.run_cypher(conn, gname, "MATCH (n) RETURN n", ["n"])
            e_rows = self.run_cypher(
                conn,
                gname,
                "MATCH (a)-[r]->(b) RETURN a.version_id, a.node_id, b.version_id, b.node_id, r",
                ["src_vid", "src_nid", "dst_vid", "dst_nid", "r"],
            )

        nodes: list[dict[str, Any]] = []
        keep_vids: set[str] = set()
        for vr in v_rows:
            v = vr.get("n")
            if not isinstance(v, dict):
                continue
            raw_props = dict(v.get("properties") or {})
            if raw_props.get("store_id") and raw_props.get("store_id") != store_id:
                continue
            active = is_version_active(raw_props, effective_as_of)
            closed_this_batch = bool(closed_at_norm and str(raw_props.get("valid_to") or "") == closed_at_norm)
            if not active and not closed_this_batch:
                continue
            nd = self._vertex_to_dict(v)
            if role is not None and role not in nd["allowed_roles"]:
                continue
            nd["scd2_closed_at_batch"] = closed_this_batch and not active
            nodes.append(nd)
            keep_vids.add(nd["version_id"])

        edges: list[dict[str, Any]] = []
        for er in e_rows:
            src_vid = str(er.get("src_vid") or "")
            dst_vid = str(er.get("dst_vid") or "")
            src_nid = str(er.get("src_nid") or "")
            dst_nid = str(er.get("dst_nid") or "")
            r_obj = er.get("r")
            if not isinstance(r_obj, dict) or src_vid not in keep_vids or dst_vid not in keep_vids:
                continue
            eprops = dict(r_obj.get("properties") or {})
            active = is_version_active(eprops, effective_as_of)
            closed_this_batch = bool(closed_at_norm and str(eprops.get("valid_to") or "") == closed_at_norm)
            if not active and not closed_this_batch:
                continue
            e_roles = list(eprops.get("allowed_roles") or [])
            if role is not None and role not in e_roles:
                continue
            etype = str(r_obj.get("label") or eprops.get("edge_type") or "")
            edges.append(
                {
                    "src_id": src_nid,
                    "dst_id": dst_nid,
                    "src_version_id": src_vid,
                    "dst_version_id": dst_vid,
                    "edge_type": etype,
                    "predicate": str(eprops.get("predicate") or etype),
                    "valid_from": str(eprops.get("valid_from") or ""),
                    "valid_to": str(eprops["valid_to"]) if eprops.get("valid_to") is not None else None,
                    "is_current": bool(eprops.get("is_current", True)),
                    "scd2_closed_at_batch": closed_this_batch and not active,
                    "allowed_roles": e_roles,
                    "properties": {k: v for k, v in eprops.items() if k not in _SYSTEM_EDGE_PROPS},
                }
            )
        return nodes, edges


def get_graph_store(settings: Settings | None = None) -> PostgresAgeGraphStore:
    return PostgresAgeGraphStore(settings or get_settings())
