"""Lightweight transaction network layer (NetworkX).

Graph model:    User --debit--> Counterparty --located_in--> Location
                User <--credit-- Counterparty

The current data model has merchants/payees and locations but no account identifiers, so the
analysis is intentionally modest and only reports what the data can support:

* top counterparties by money moved (weighted degree)
* repeated transfers to the same payee
* round-trips (money out *and* back from the same counterparty) - a basic cycle check
* new counterparties receiving unusually large transfers
* location hubs: a place where several never-before-seen counterparties appear together

With real account identifiers, add them as nodes and the same ``analyse`` functions extend to
multi-hop cycles (``nx.simple_cycles``) and money-mule style fan-in/fan-out checks.
"""
from __future__ import annotations

from datetime import timedelta
from typing import Any, Dict, Iterable, List

import networkx as nx
import numpy as np

USER = "user"


def build_graph(rows: Iterable[Any]) -> nx.DiGraph:
    g = nx.DiGraph()
    g.add_node(USER, kind="user")
    for r in rows:
        m = r.merchant
        if m not in g:
            g.add_node(m, kind="counterparty", category=r.category, first_seen=r.ts, txns=0)
        g.nodes[m]["txns"] += 1
        g.nodes[m]["first_seen"] = min(g.nodes[m]["first_seen"], r.ts)
        a, b = (USER, m) if r.direction == "debit" else (m, USER)
        if g.has_edge(a, b):
            e = g[a][b]
            e["count"] += 1
            e["total"] += r.amount
            e["last"] = max(e["last"], r.ts)
            e["amounts"].append(r.amount)
        else:
            g.add_edge(a, b, count=1, total=r.amount, first=r.ts, last=r.ts, amounts=[r.amount], direction=r.direction)
        if r.location:
            loc = f"loc:{r.location}"
            if loc not in g:
                g.add_node(loc, kind="location", name=r.location)
            g.add_edge(m, loc, relation="located_in")
    return g


def analyse(rows: List[Any]) -> Dict[str, Any]:
    rows = list(rows)
    if not rows:
        return {"ready": False}
    g = build_graph(rows)
    cps = [n for n, d in g.nodes(data=True) if d.get("kind") == "counterparty"]
    end = max(r.ts for r in rows)

    def strength(n: str) -> float:
        return float(sum(e.get("total", 0) for _, _, e in g.in_edges(n, data=True)) + sum(e.get("total", 0) for _, _, e in g.out_edges(n, data=True)))

    top = sorted(cps, key=strength, reverse=True)[:8]
    top_counterparties = [{
        "name": n, "category": g.nodes[n]["category"], "transactions": g.nodes[n]["txns"], "volume": round(strength(n), 2),
        "first_seen": g.nodes[n]["first_seen"].date().isoformat(),
    } for n in top]

    repeated = []
    for n in cps:
        if g.has_edge(USER, n) and g.nodes[n]["category"] == "Transfers":
            e = g[USER][n]
            if e["count"] >= 3:
                amts = np.array(e["amounts"])
                repeated.append({"name": n, "count": e["count"], "total": round(e["total"], 2),
                                 "same_amount": bool(np.ptp(amts) <= 0.02 * amts.mean())})
    repeated.sort(key=lambda x: -x["total"])

    round_trips = []
    for n in cps:
        if g.has_edge(USER, n) and g.has_edge(n, USER):
            out_, back = g[USER][n]["total"], g[n][USER]["total"]
            if back >= 0.3 * out_ and out_ > 0:
                round_trips.append({"name": n, "sent": round(out_, 2), "received": round(back, 2), "cycle": [USER, n, USER]})

    transfer_amts = [e["total"] / e["count"] for u, v, e in g.edges(data=True)
                     if u == USER and g.nodes[v].get("category") == "Transfers"]
    unusual = []
    if len(transfer_amts) >= 5:
        p90 = float(np.percentile(transfer_amts, 90))
        for n in cps:
            if g.has_edge(USER, n) and g.nodes[n]["category"] == "Transfers":
                e = g[USER][n]
                if (end - g.nodes[n]["first_seen"]) <= timedelta(days=30) and max(e["amounts"]) > 2 * p90:
                    unusual.append({"name": n, "largest": round(max(e["amounts"]), 2), "typical_transfer_p90": round(p90, 2)})

    hubs = []
    for n, d in g.nodes(data=True):
        if d.get("kind") != "location":
            continue
        members = [u for u, _ in g.in_edges(n)]
        fresh = [m for m in members if (end - g.nodes[m]["first_seen"]) <= timedelta(days=30)]
        if len(fresh) >= 3:
            hubs.append({"location": d["name"], "new_counterparties": sorted(fresh), "total_counterparties": len(members)})

    return {
        "ready": True,
        "nodes": g.number_of_nodes(), "edges": g.number_of_edges(), "counterparties": len(cps),
        "top_counterparties": top_counterparties, "repeated_transfers": repeated[:8], "round_trips": round_trips[:8],
        "unusual_relationships": unusual[:8], "location_hubs": hubs[:5],
        "note": "Built from merchants/payees and locations only; account identifiers are not available in the current data model.",
    }
