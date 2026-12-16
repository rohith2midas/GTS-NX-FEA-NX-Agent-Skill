"""Create a Mohr-Coulomb soil material and a 3D solid property that uses it."""
import json
import sys

import nx

NAME = "Soil (MC)"
E = 30000.0        # elastic modulus, kN/m2
NU = 0.30          # Poisson's ratio
GAMMA = 18.0       # unit weight, kN/m3
GAMMA_SAT = 20.0   # saturated unit weight, kN/m3
COHESION = 10.0    # kN/m2
PHI = 30.0         # friction angle, deg
PSI = 0.0          # dilatancy angle, deg
COLOR = 222 | (184 << 8) | (135 << 16)


def show(label, value, limit=1200):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    print(f"{label}: {text[:limit]}", flush=True)


def find(rows, name):
    return next((int(k) for k, r in rows.items() if str(r.get("NAME", "")) == name), None)


def next_key(rows):
    return max([0] + [int(k) for k in rows]) + 1


matls = nx.db_get("MATL")
mk = find(matls, NAME)
if mk is None:
    mk = next_key(matls)
    r = nx.db_add(f"MATL/{mk}", {
        "NAME": NAME, "TYPE": 0, "MODELTYPE": 3, "STRUCTURE": False, "COLOR": COLOR,
        "DATA": {"ISO": {
            "GENERAL": {"PARAMETER": {"ELASTIC_MODULUS": E, "POISSON_RATIO": NU, "UNIT_WEIGHT_Y": GAMMA}},
            "POROUS": {"UNIT_WEIGHT": GAMMA_SAT},
            "NONLINEAR": {"MOHR": {"COHESION": COHESION, "FRICTIONAL_ANGLE": PHI,
                                   "bDILATANCY_ANGLE": True, "DILATANCY_ANGLE": PSI,
                                   "N_YIELD_SURFACE": 1}},
        }},
    })
    show("material add", r)
    matls = nx.db_get("MATL")
    if str(mk) not in matls:
        sys.exit("Material was not created.")
show(f"material {mk}", matls[str(mk)], 2500)

props = nx.db_get("PROP")
pk = find(props, NAME)
if pk is None:
    pk = next_key(props)
    r = nx.db_add(f"PROP/{pk}", {
        "PROPERTY_TYPE": 300, "NAME": NAME, "COLOR": COLOR,
        "DATA": {"PROPERTY_3D": {"SOLID": {"MATL": mk}}},
    })
    show("property add", r)
    props = nx.db_get("PROP")
    if str(pk) not in props:
        sys.exit("Property was not created.")
show(f"property {pk}", props[str(pk)], 2500)
