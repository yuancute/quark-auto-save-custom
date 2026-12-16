import json
import re
from pathlib import Path


def rename(pattern, replace, filename):
    return re.sub(pattern, replace, filename)


config = json.loads(Path(__file__).with_name("tv_regex_update.json").read_text(encoding="utf-8"))
pattern = config["pattern"]
replace = config["replace"]

cases = {
    "小猪佩奇第一季.Peppa.Pig.Season.1.E04.4K.WEB-DL.H265.AAC-OurTV.mp4": "S1E04.mp4",
    "Peppa.Pig.Season.4.E04.mp4": "S4E04.mp4",
    "Peppa.Pig.Season 10 E04.mkv": "S10E04.mkv",
    "Peppa.Pig.S01E04.mp4": "S01E04.mp4",
    "Peppa.Pig.S1E04.mp4": "S1E04.mp4",
    "第4集.mp4": "E4.mp4",
}

for filename, expected in cases.items():
    actual = rename(pattern, replace, filename)
    assert actual == expected, f"{filename}: expected {expected}, got {actual}"
