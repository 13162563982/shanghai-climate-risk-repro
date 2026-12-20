"""Reconstruct the display layers in Figures 1 and 6. See MAP_SOURCES.md."""
from pathlib import Path
import argparse, hashlib, json
SUBSET={
  "62558664B76759395272944": "Minhang",
  "62558664B30058220699094": "Baoshan",
  "62558664B47664669283193": "Chongming",
  "62558664B92208349849242": "Fengxian",
  "62558664B68011662992689": "Jinshan",
  "62558664B37530369632792": "Qingpu",
  "62558664B78645465192316": "Pudong",
  "62558664B37655815188257": "Putuo",
  "62558664B53892596451413": "Songjiang",
  "62558664B19255580098954": "Yangpu",
  "62558664B58068800824486": "Xuhui",
  "62558664B43292361433828": "Jiading",
  "62558664B15620574866891": "Huangpu",
  "62558664B69815106766578": "Hongkou",
  "62558664B73657719469436": "Changning",
  "62558664B60000117234666": "Jing'an"
}
def check(ok,what):
    if not ok:
        raise ValueError(what)
def rebuild(districts,river):
    raw=districts.read_bytes()
    check(hashlib.sha256(raw).hexdigest()=="9ba89add862d9fd54bc414f1ceaa30598b483a91b5905541b87d564319e04c40","Unexpected geoBoundaries snapshot. Use the specified simplified file.")
    features=[]
    for src in json.loads(raw)["features"]:
        sid=src["properties"]["shapeID"]
        if sid not in SUBSET:
            continue
        features.append({"type":"Feature","properties":{"district":SUBSET[sid],"shapeID":sid},"geometry":src["geometry"]})
    check(len(features)==16 and {x["properties"]["shapeID"] for x in features}==set(SUBSET),"Non-unique administrative match")
    obj=json.loads(river.read_bytes())
    rel,=[x for x in obj["elements"] if x.get("type")=="relation" and x["id"]==19289628]
    way,=[x for x in rel["members"] if x["type"]=="way" and x["ref"]==47088277]
    coords=[[n["lon"],n["lat"]] for n in reversed(way["geometry"])]
    check(len(coords)==171,"Unexpected member length")
    geometry={"type":"LineString","coordinates":coords}
    key=hashlib.sha256(json.dumps(geometry,sort_keys=True,separators=(",",":")).encode("utf-8")).hexdigest()
    check(key=="afd8c3ad4b2705d2e85005eab6c4458009ffe680b68b7a4150bb9f00ab444625","The supplied OSM snapshot has different coordinates.")
    return features,{"type":"Feature","properties":{"role":"centreline"},"geometry":geometry}
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("districts",type=Path)
    parser.add_argument("river",type=Path)
    parser.add_argument("outdir",type=Path)
    args=parser.parse_args()
    features,river=rebuild(args.districts,args.river)
    args.outdir.mkdir(exist_ok=True,parents=True)
    for name,rows in [("districts_display",features),("huangpu_centreline",[river])]:
        result={"type":"FeatureCollection","features":rows}
        blob=(json.dumps(result,ensure_ascii=False,separators=(",",":"))+"\n").encode("utf-8")
        (args.outdir/(name+".geojson")).write_bytes(blob)
        print(name,len(rows),hashlib.sha256(blob).hexdigest())
    print("Map data © OpenStreetMap contributors, ODbL 1.0, https://www.openstreetmap.org/copyright")
if __name__=="__main__":
    main()
