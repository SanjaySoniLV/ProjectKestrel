"""Choose the non-bird wildlife labels and write ``wildlife_labels.csv``.

    python build_wildlife_labels.py --tol txt_emb_bioclip-2.json --taxa inaturalist-taxonomy.dwca.zip

The list is the one already in ``wildlife_labels.csv`` (rows with source ``speciesnet`` or
``coarse`` are always kept) plus every mammal, reptile and amphibian species that

* people photograph: at least MIN_OBS research-grade iNaturalist observations;
* has an English common name, which is what the prompt and the app show;
* BioCLIP 2 was trained on: its species, or the same species under an older genus or the same
  common name, is in the authors' TreeOfLife-200M label list. This leaves out recently split
  species, which the model cannot tell from their parent species.

Inputs: ``--tol`` is ``embeddings/txt_emb_bioclip-2.json`` from the Hugging Face dataset
imageomics/TreeOfLife-200M; ``--taxa`` is https://www.inaturalist.org/taxa/inaturalist-taxonomy.dwca.zip.
Observation counts come from the public iNaturalist API. Stdlib only. Run
``export_app_assets.py --wildlife`` afterwards to rebuild the app's assets.
"""
import argparse
import csv
import io
import json
import os
import re
import time
import urllib.parse
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
LABELS = os.path.join(HERE, "wildlife_labels.csv")
FIELDS = ["common_name", "scientific_name", "class", "order", "family", "source"]
API = "https://api.inaturalist.org/v1/"
TAXON_IDS = {"mammalia": 40151, "reptilia": 26036, "amphibia": 20978}
MIN_OBS = {"mammalia": 100, "reptilia": 300, "amphibia": 300}
# Species BioCLIP 2 cannot separate from a far more often photographed relative: with these in
# the list, coyotes and Nile crocodiles lose their names to them.
EXCLUDE = {"canis lycaon", "crocodylus suchus", "homo sapiens"}


def api(path, **params):
    url = f"{API}{path}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": "wildlife-label-builder/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def observed_species(taxon_id):
    """[(taxon id, scientific name, common name, observations)] for one class."""
    out, page = [], 1
    while True:
        d = api("observations/species_counts", taxon_id=taxon_id, quality_grade="research", per_page=500,
                page=page, locale="en")
        out += [(r["taxon"]["id"], r["taxon"]["name"], r["taxon"].get("preferred_common_name") or "", r["count"])
                for r in d["results"] if r["taxon"]["rank"] == "species" and not r["taxon"].get("extinct")]
        if page * 500 >= d["total_results"]:
            return out
        page += 1
        time.sleep(1)


def active_name(scientific_name):
    """iNaturalist's current name for an older scientific name, or the name itself."""
    time.sleep(1)
    for t in api("taxa", q=scientific_name, per_page=3, is_active="true")["results"]:
        if t["rank"] == "species" and (t.get("matched_term") or "").lower() == scientific_name:
            return t["name"].lower()
    return scientific_name


def name_key(name):
    s = name.lower().replace("grey", "gray").replace("harbour", "harbor")
    return re.sub(r"[^a-z]", "", s)


def epithet_stem(epithet):
    return re.sub(r"(us|a|um|is|e|i|ii)$", "", epithet)


class KnownToBioclip:
    def __init__(self, tol_path):
        self.names, self.commons, self.stems = set(), set(), set()
        with open(tol_path, encoding="utf-8") as f:
            for (_, phylum, _, _, family, genus, species), common in json.load(f):
                if phylum != "Chordata":
                    continue
                self.names.add(f"{genus} {species}".lower())
                self.stems.add((epithet_stem(species.lower()), family.lower()))
                if common:
                    self.commons.add(name_key(common))

    def __call__(self, scientific_name, common_name, family):
        return (scientific_name in self.names or name_key(common_name) in self.commons
                or (epithet_stem(scientific_name.split()[1]), family) in self.stems)


def taxonomy(taxa_zip, ids):
    out = {}
    with zipfile.ZipFile(taxa_zip) as z, z.open("taxa.csv") as f:
        for r in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8")):
            i = int(r["id"])
            if i in ids:
                out[i] = (r["order"].lower(), r["family"].lower())
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tol", required=True)
    ap.add_argument("--taxa", required=True)
    a = ap.parse_args()

    with open(LABELS, encoding="utf-8", newline="") as f:
        rows = [r for r in csv.DictReader(f) if r["source"] != "inaturalist"]
    found = {cls: observed_species(tid) for cls, tid in TAXON_IDS.items()}
    current = {sci.lower() for sp in found.values() for _, sci, _, _ in sp}
    have_sci = {r["scientific_name"] for r in rows}
    have_sci |= {active_name(s) for s in sorted(have_sci) if " " in s and s not in current}
    have_common = {name_key(r["common_name"]) for r in rows}
    known = KnownToBioclip(a.tol)
    tax = taxonomy(a.taxa, {i for sp in found.values() for i, *_ in sp})

    for cls, species in found.items():
        for i, sci, common, n in sorted(species, key=lambda s: (-s[3], s[1])):
            sci, common = sci.lower(), " ".join(common.replace("’", "'").replace("–", "-").split())
            order, family = tax.get(i, ("", ""))
            if (n < MIN_OBS[cls] or not common or sci in EXCLUDE or sci in have_sci
                    or name_key(common) in have_common or not known(sci, common, family)):
                continue
            have_sci.add(sci)
            have_common.add(name_key(common))
            rows.append(dict(zip(FIELDS, (common, sci, cls, order, family, "inaturalist"))))

    with open(LABELS, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} labels -> {LABELS}")


if __name__ == "__main__":
    main()
