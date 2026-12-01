"""Generate sample_exports/demo.zims — a synthetic studbook for demos
and the UI dogfood script. Deterministic (no RNG): a fixed pedigree of
founders and three generations across four institutions, a few deaths,
one MULT candidate-parent record. Contains no real animals.
"""
import os

OUT = os.path.join(os.path.dirname(__file__), os.pardir,
                   "sample_exports", "demo.zims")

# (id, sire, dam, sex, living?, dead?, birth, death, location, name)
LOCS = ["RIVERSIDE", "OAKFIELD", "HILLCREST", "WESTMOOR"]
ROWS = []


def add(i, s, d, sex, born, loc, name, dead=False, death=""):
    ROWS.append(dict(id=str(i), sire=str(s), dam=str(d), sex=sex, born=born,
                     loc=loc, name=name, dead=dead, death=death))


def main():
    # 12 founders — unrelated wild-caught, all dead
    for i in range(1, 13):
        add(1000 + i, "WILD", "WILD", "1" if i % 2 else "0",
            f"198{min(i,9)}0{i%9+1:02d}15", LOCS[i % 4],
            f"Founder-{i}", dead=True, death=f"200{i%10}0{(i%9)+1:02d}10")

    # generation 1 — 18 offspring (1985–1995), some dead
    pairs = [(1001, 1002), (1003, 1004), (1005, 1006), (1007, 1008),
             (1009, 1010), (1011, 1012), (1001, 1004), (1003, 1006),
             (1005, 1008)]
    for i in range(18):
        s, d = pairs[i % 9]
        add(2000 + i, s, d, "1" if i % 3 else "0",
            f"19{85 + i % 10}{i%12+1:02d}10", LOCS[(i + 1) % 4],
            f"Gen1-{i}", dead=i % 6 == 5,
            death=f"201{i%10}0{(i%9)+1:02d}20" if i % 6 == 5 else "")

    # generation 2 — 20 living offspring (1995–2010)
    g1 = [r for r in ROWS if int(r["id"]) >= 2000 and not r["dead"]]
    g1m = [r["id"] for r in g1 if r["sex"] == "1"]
    g1f = [r["id"] for r in g1 if r["sex"] == "0"]
    for i in range(20):
        s = g1m[i % len(g1m)] if g1m else "WILD"
        d = g1f[(i * 2 + 1) % len(g1f)] if g1f else "WILD"
        add(3000 + i, s, d, "1" if i % 2 else "0",
            f"19{95 + i % 15}{i%12+1:02d}05", LOCS[i % 4], f"Gen2-{i}")

    # generation 3 — 16 living juveniles (2015–2024)
    g2m = [r["id"] for r in ROWS
           if r["id"].startswith("3") and r["sex"] == "1"]
    g2f = [r["id"] for r in ROWS
           if r["id"].startswith("3") and r["sex"] == "0"]
    for i in range(16):
        add(4000 + i, g2m[i % len(g2m)], g2f[(i * 3 + 2) % len(g2f)],
            "1" if i % 2 else "0",
            f"20{15 + i % 10}{i%12+1:02d}15", LOCS[(i + 2) % 4],
            f"Gen3-{i}")

    # one MULT candidate-parent record — sire uncertain between two
    ROWS.append(dict(id="MULT1", sire="MULT(3001,3003)", dam="3006",
                     sex="0", born="20230101", loc="OAKFIELD",
                     name="Multi-1", dead=False, death=""))

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf8", newline="") as fh:
        fh.write("*Common Name: Demonstration species\n"
                 "*Scientific Name: Exemplaris demonstrata\n"
                 "*Data Source: synthetic demo data\n"
                 "*Studbook Name: Demo studbook\n"
                 "*Exported On: 2024-01-01\n"
                 "*Compiled By: generated fixture\n"
                 "*Scope: demo\n"
                 f"Number of animals: {len(ROWS)}\n"
                 "StudbookID;SireID;DamID;Sex;GenSelected;Dead;"
                 "BirthDate;DeathDate;Location;LocalID;Name\n")
        for r in ROWS:
            fh.write(";".join([
                r["id"], r["sire"], r["dam"], r["sex"], "T",
                "T" if r["dead"] else "F", r["born"], r["death"],
                r["loc"], "L" + r["id"], r["name"]]) + "\n")
    print(f"wrote {OUT} — {len(ROWS)} animals")


if __name__ == "__main__":
    main()
